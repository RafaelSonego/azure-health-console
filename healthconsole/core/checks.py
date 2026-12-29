"""Deeper sweeps that need one request per resource, so they run on demand with progress:
secret, key and certificate expiry across many vaults, and the AKS fleet."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .arm import ArmError
from .explore import aks, aks_checks, detectors, keyvault
from .model import CRITICAL, HEALTHY, INFO, UNKNOWN, WARNING
from .triage import rg_clause

MAX_PARALLEL = 16
_ORDER = {CRITICAL: 0, WARNING: 1, HEALTHY: 2, INFO: 3, UNKNOWN: 4}


def _resources(client, resource_type, subscriptions, group_keys):
    return client.query(
        f"Resources | where type =~ '{resource_type}'{rg_clause(group_keys)}"
        " | project id, name, resourceGroup, subscriptionId, properties | order by name asc",
        subscriptions=list(subscriptions) or None)


def _run(items, work, progress, label):
    total, done, results = len(items), [0], []

    def one(item):
        result = work(item)
        done[0] += 1
        progress(f"{label} {done[0]} of {total}")
        return result

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        results = list(pool.map(one, items))
    return results


def count_vaults(client, subscriptions, group_keys=None):
    rows = client.query(
        f"Resources | where type =~ 'microsoft.keyvault/vaults'{rg_clause(group_keys)} | summarize n=count()",
        subscriptions=list(subscriptions) or None)
    return int(rows[0]["n"]) if rows else 0


def summarise_errors(errors):
    """Many vaults usually fail for the same reason; one line per reason, with a count."""
    reasons = {}
    for entry in errors:
        name, _, reason = entry.partition(": ")
        reasons.setdefault(reason or entry, []).append(name)
    return [f"{len(names)} vault(s): {reason} ({', '.join(names[:3])}{'…' if len(names) > 3 else ''})"
            for reason, names in sorted(reasons.items(), key=lambda kv: -len(kv[1]))]


def _app_service_certificates(client, subscriptions, group_keys, warn_days, critical_days):
    """App Service certificates carry their expiry in Resource Graph, so one query covers them all."""
    rows = client.query(
        f"Resources | where type =~ 'microsoft.web/certificates'{rg_clause(group_keys)}"
        " | project id, name, resourceGroup, subscriptionId, expires = tostring(properties.expirationDate),"
        " keyVault = tostring(properties.keyVaultId)", subscriptions=list(subscriptions) or None)
    now = datetime.now(timezone.utc)
    found = []
    for row in rows:
        exp = None
        try:
            exp = int(datetime.fromisoformat(row["expires"].replace("Z", "+00:00")).timestamp()) if row["expires"] else None
        except ValueError:
            pass
        entry = {"name": row["name"], "properties": {"attributes": {"enabled": True, "exp": exp}}}
        item = keyvault._item(entry, warn_days, now, critical_days)
        if row["keyVault"]:
            item["note"] += f" (from Key Vault {row['keyVault'].rsplit('/', 1)[-1]})"
        found.append({"source": "App Service", "vault": "App Service certificate", "vault_id": row["id"],
                      "resource_group": row["resourceGroup"], "subscription_id": row["subscriptionId"].lower(),
                      "kind": "certificate", **item})
    return found


def urgency(row):
    """Red first (most recently expired, then what expires soonest), then yellow, soonest first."""
    days = row["days_left"]
    if row["status"] == CRITICAL:
        return (0, -days) if days is not None and days < 0 else (1, days if days is not None else 0)
    return (2 + _ORDER.get(row["status"], 5), days if days is not None else 10**6)


def keyvault_scan(client, subscriptions, warn_days, group_keys=None, progress=None, critical_days=7, max_vaults=None,
                  max_pages=None, lists=keyvault.LISTS, store=None, force=False, publish=None):
    """Every secret, key and certificate expiry in scope: Key Vaults (one listing each) plus App Service
    certificates (one Resource Graph query). `max_vaults`/`max_pages` bound the work: vaults over the limit are named in
    `skipped`, a list cut short is in `errors`. With `store` (keyvault_store.VaultStore) a vault read within its
    refresh time comes from it and the rest (all, with `force`) are read busiest first and kept; `publish` gets the
    list so far: the kept one at once, then as vaults finish."""
    report = progress or (lambda message: None)
    report("Listing Key Vaults")
    vaults = _resources(client, "microsoft.keyvault/vaults", subscriptions, group_keys)
    found_vaults, skipped = len(vaults), []
    if max_vaults is not None and len(vaults) > max_vaults:
        vaults, skipped = vaults[:max_vaults], vaults[max_vaults:]
    base = {"vaults": len(vaults), "vaults_found": found_vaults, "skipped": [v["name"] for v in skipped],
            "warn_days": warn_days, "critical_days": critical_days}

    def judged(vault, listed, errors):
        result = keyvault.judge(listed, errors, warn_days, critical_days)
        rows = [{"source": "Key Vault", "vault": vault["name"], "vault_id": vault["id"],
                 "resource_group": vault["resourceGroup"], "subscription_id": vault["subscriptionId"].lower(),
                 "kind": kind.rstrip("s"), **item} for kind in keyvault.KINDS for item in result.get(kind) or []]
        error = result["errors"][0].split("\n")[0] if result["errors"] else None
        return rows, (vault["name"], error) if error else None

    per, lock, last = {}, threading.Lock(), [0.0]
    for vault in vaults if store else []:
        entry = store.get(vault["id"])
        if entry:
            per[vault["id"]] = judged(vault, entry["listed"], entry["errors"])
    todo = [v for v in vaults if store is None or force or store.due(v["id"])]
    if store:
        todo.sort(key=lambda v: -store.size(v["id"]))
    kept_at = [store.get(v["id"])["at"] for v in vaults if store and v not in todo and store.get(v["id"])]

    def assemble():
        rows = [row for found, _ in per.values() for row in found]
        errors = [f"{name}: {error}" for _, failed in per.values() if failed for name, error in [failed]]
        return add_rows({**base, "rows": [], "counts": {}, "errors": errors}, rows)

    def scan(vault):
        listed, errors = keyvault.listings(client, vault["id"], max_pages, lists)
        if store and all(kind in listed for kind in lists):  # a list that failed is read again next time
            store.put(vault["id"], listed, errors)
        found = judged(vault, listed, errors)
        with lock:
            per[vault["id"]] = found
            if publish and time.monotonic() - last[0] > 1:
                last[0] = time.monotonic()
                publish(assemble())
        return found

    if publish and per:
        publish(assemble())
    try:
        _run(todo, scan, report, "Vault")
    finally:
        if store:
            store.save()
    result = assemble()
    try:
        result = add_rows(result, _app_service_certificates(client, subscriptions, group_keys, warn_days, critical_days))
    except ArmError as error:
        result["errors"].append(f"App Service certificates: {str(error).splitlines()[0]}")
    if store:
        result["kept"] = {"vaults": len(kept_at), "oldest": min(kept_at, default=None), "read": len(todo),
                          "refresh_hours": store.refresh_hours}
    return result


def add_rows(result, rows, errors=()):
    """`result` with more expiry rows (App registrations) merged in, sorted and counted again."""
    result["rows"] = sorted(result["rows"] + list(rows),
                            key=lambda r: (_ORDER.get(r["status"], 5), r["days_left"] if r["days_left"] is not None else 10**6))
    result["errors"] = list(result["errors"]) + list(errors)
    counts = {status: sum(1 for r in result["rows"] if r["status"] == status) for status in (CRITICAL, WARNING, HEALTHY, INFO)}
    counts["expired"] = sum(1 for r in result["rows"] if r["status"] == CRITICAL and r["days_left"] < 0)
    result["counts"] = counts
    return result


NO_READINESS = "pods not checked for readiness, only Azure's counts of failed and pending ones"


def _pods_from_kubernetes(client, cluster_id, row, leftover_hours, kube_settings):
    """Pods not ready now, by the rule the cluster's page counts by; False when the Kubernetes API can't be read, which
    leaves the cluster unknown: Azure's pod counts (the fallback) can't see a pod that runs but isn't ready."""
    k, why = aks._connect(client, cluster_id, kube_settings)
    if k is None:
        row["problems"].append((UNKNOWN, f"{NO_READINESS}: the Kubernetes API couldn't be reached from this computer "
                                         f"(a private cluster needs its network, such as a VPN): {str(why).splitlines()[0]}"))
        return False
    data, failed = aks.read_lists(k, ["pods", "pod_metrics", "hpas"])
    if "pods" in failed:
        row["problems"].append((UNKNOWN, f"{NO_READINESS}: {str(failed['pods']).splitlines()[0]}"))
        return False
    found = aks.pod_readiness(data["pods"], leftover_hours)
    if found:
        where = ", ".join(f"{r['namespace']} ({r['pods']})" for r in found[:3]) + (f" +{len(found) - 3} namespaces" if len(found) > 3 else "")
        count = sum(r["pods"] for r in found)
        row["problems"].append((CRITICAL, f"{count} pod{'' if count == 1 else 's'} not ready: {where}"))
    for name, what in (("pod_metrics", "pods' CPU and memory"), ("hpas", "what its HPAs scale on")):
        if name in failed:
            row["problems"].append((INFO, f"{what} not checked: {str(failed[name]).splitlines()[0]}"))
    _pods_in_trouble(aks.pod_trouble(data.get("hpas") or [], data["pods"], data.get("pod_metrics") or [],
                                     aks_checks.Thresholds.from_settings(kube_settings), failed=failed), row)
    return True


def _pods_in_trouble(findings, row):
    """Workloads with pods at a limit, or with one the HPA's average hides, named as the cluster's page names them."""
    for severity, status, what in (("HIGH", CRITICAL, "with pods at their CPU or memory limit"),
                                   ("MEDIUM", WARNING, "with a pod far busier than the rest, which the HPA won't act on")):
        names = list(dict.fromkeys(f"{f['namespace']}/{f['workload'].split('/', 1)[1]}" for f in findings if f["severity"] == severity))
        if names:
            more = f" +{len(names) - 3} more" if len(names) > 3 else ""
            row["problems"].append((status, f"{len(names)} workload{'' if len(names) == 1 else 's'} {what}: {', '.join(names[:3])}{more}"))


def _pods_from_metric(client, cluster_id, row, leftover_hours):
    """Pods by phase from the metric every AKS cluster emits: Pending, Unknown and newly Failed ones."""
    try:
        phases = aks.pod_phases(client, cluster_id)
        for phase in phases:
            if phase["phase"] in aks.PROBLEM_PHASES and phase["phase"] != "Failed":
                row["problems"].append((WARNING, f"{phase['pods']} {phase['phase'].lower()} in {phase['namespace']}"))
        for f in aks.failed_split(client, cluster_id, phases, leftover_hours):
            text = f"{f['pods']} failed in {f['namespace']}"
            row["problems"].append((WARNING, text if f["new"] == f["pods"] else f"{text}, {f['new']} in the last {leftover_hours} h")
                                   if f["new"] else (INFO, f"{text}, none in the last {leftover_hours} h: left over"))
    except ArmError as error:
        row["problems"].append((UNKNOWN, f"pods: {str(error).splitlines()[0]}"))


def _node_vm_events(client, cluster_id, row):
    """Azure's own events about the node VMs (a failing server, a move it has dated), as the cluster's page shows them."""
    host = aks.host_events(client, cluster_id)
    if not host.get("available", True):
        row["problems"].append((UNKNOWN, f"node VMs' events from Azure: {host.get('reason') or 'not read'}"))
        return
    here = {name: v for name, v in (host.get("nodes") or {}).items() if not v.get("gone")}
    for name, v in here.items():
        due = next((e["deadline"] for e in v["events"] if e.get("deadline") and not e.get("deadline_passed")), None)
        if due:
            when = datetime.fromisoformat(due.replace("Z", "+00:00")).strftime("%b %d, %Y %H:%M UTC")
            row["problems"].append((CRITICAL, f"Azure moves node {name} off a failing server by {when}"))
    past = sum(1 for v in here.values() if v.get("recovered"))
    other = sum(1 for v in here.values() if not any(e.get("deadline") and not e.get("deadline_passed") for e in v["events"])) - past
    if past:
        row["problems"].append((INFO, f"{past} node{'' if past == 1 else 's'} Azure had a problem with, healthy now"))
    if other:
        row["problems"].append((WARNING, f"{other} node{'' if other == 1 else 's'} Azure reported problems with, last {host.get('days', 30)} days"))


def aks_fleet(client, subscriptions, group_keys=None, with_detectors=False, progress=None, leftover_hours=24, kube_settings=None):
    """Every cluster: power, provisioning, version, pools at max, its pods (not ready, from the Kubernetes API, else by
    phase from Azure's metric), Azure's own events about its node VMs, optionally detectors."""
    report = progress or (lambda message: None)
    report("Listing AKS clusters")
    clusters = _resources(client, "microsoft.containerservice/managedclusters", subscriptions, group_keys)

    def check(cluster):
        props = cluster.get("properties") or {}
        row = {"id": cluster["id"], "name": cluster["name"], "resource_group": cluster["resourceGroup"],
               "version": props.get("currentKubernetesVersion"),
               "power": (props.get("powerState") or {}).get("code"),
               "provisioning": props.get("provisioningState"), "problems": []}
        if row["power"] != "Running":
            row["problems"].append((WARNING, f"power state {row['power']}"))
        if row["provisioning"] != "Succeeded":
            row["problems"].append((CRITICAL if row["provisioning"] == "Failed" else WARNING,
                                    f"provisioning {row['provisioning']}"))
        for pool in props.get("agentPoolProfiles") or []:
            if pool.get("enableAutoScaling") and pool.get("maxCount") and (pool.get("count") or 0) >= pool["maxCount"]:
                row["problems"].append((CRITICAL, f"pool {pool.get('name')} at max ({pool['maxCount']} nodes)"))
        if not _pods_from_kubernetes(client, cluster["id"], row, leftover_hours, kube_settings):
            _pods_from_metric(client, cluster["id"], row, leftover_hours)
        _node_vm_events(client, cluster["id"], row)
        if with_detectors:
            result = detectors.run(client, cluster["id"], words=("health", "risk"))
            for item in result.get("results", []):
                if item["status"] in (CRITICAL, WARNING):
                    row["problems"].append((WARNING, f"detector: {item['title']}"))
        statuses = [status for status, _ in row["problems"]]
        row["status"] = next((s for s in (CRITICAL, WARNING, UNKNOWN) if s in statuses), HEALTHY)
        row["problems"] = [text for _, text in sorted(row["problems"], key=lambda p: _ORDER[p[0]])]
        return row

    rows = _run(clusters, check, report, "Cluster")
    rows.sort(key=lambda r: (_ORDER.get(r["status"], 5), r["name"]))
    counts = {status: sum(1 for r in rows if r["status"] == status) for status in (CRITICAL, WARNING, UNKNOWN, HEALTHY)}
    return {"clusters": len(rows), "rows": rows, "counts": counts}
