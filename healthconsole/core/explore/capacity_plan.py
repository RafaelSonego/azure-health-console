"""An AKS cluster's Capacity planning tab, read only: the room on each node and what runs there, and the workloads the
Workloads tab already flags, each with a suggestion worked out from its own numbers. What a new or changed workload
would need is `capacity_fit`. Everything comes from one read, kept briefly so the form can ask again at once."""
import json
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from .. import prices, readiness
from ..arm import ArmError
from ..cache import TtlCache
from . import aks, aks_checks, kube
from .aks_checks import containers_of, parse_cpu, parse_mem

LISTS = ["nodes", "pods", "pod_metrics", "node_metrics", "hpas", "pdbs", "deployments", "statefulsets", "daemonsets",
         "replicasets", "jobs", "cronjobs"]
QUOTAS_PATH = "/api/v1/resourcequotas"
CACHE_SECONDS = 120
_cache = TtlCache("capacity planning reads", CACHE_SECONDS)
ATTENTION = {"scaling", "memory", "cpu"}  # Workloads' finding categories this tab suggests a change for
LIVE = ("Running", "Pending")


def _quantities(resources):
    """(cpu millicores, memory MiB) of a requests or limits block; 0 for what isn't set."""
    resources = resources or {}
    return parse_cpu(resources.get("cpu")) or 0.0, parse_mem(resources.get("memory")) or 0.0


def container_rows(containers):
    """[{name, cpu_request, memory_request, cpu_limit, memory_limit}] (millicores and MiB; 0 when not set)."""
    rows = []
    for c in containers:
        res = c.get("resources") or {}
        (rc, rm), (lc, lm) = _quantities(res.get("requests")), _quantities(res.get("limits"))
        rows.append({"name": c.get("name") or "", "cpu_request": rc, "memory_request": rm, "cpu_limit": lc, "memory_limit": lm})
    return rows


def pod_totals(rows):
    return {key: sum(r[key] for r in rows) for key in ("cpu_request", "memory_request", "cpu_limit", "memory_limit")}


# ------------------------------------------------------------------ reading

def gather(client, cluster_id, kube_settings=None, network_settings=None):
    """Everything the tab works from: the Kubernetes lists, the pools' Azure record, quota, subnets and prices."""
    key = cluster_id.lower()
    return _cache.get_or_load(key, lambda: _read(client, cluster_id, kube_settings or {}, network_settings or {}),
                              refresh=bool(getattr(client, "is_fresh", False)))


def _read_quotas(k):
    try:
        return k.items(QUOTAS_PATH), None
    except kube.KubeUnavailable as error:
        return [], str(error)
    except Exception as error:  # an extra: never the reason the rest doesn't show
        return [], str(error).splitlines()[0][:200]


def _pool_rows(client, cluster_id):
    try:
        return readiness.aks_pools(client, [cluster_id.split("/")[2]], f" | where tolower(id) == {json.dumps(cluster_id.lower())}"), None
    except ArmError as error:
        return [], str(error).splitlines()[0]


def _read(client, cluster_id, kube_settings, network_settings):
    k, why = aks._connect(client, cluster_id, kube_settings)
    if k is None:
        return {"available": False, "reason": why}
    with ThreadPoolExecutor(max_workers=2) as side:
        pools = side.submit(_pool_rows, client, cluster_id)
        quotas = side.submit(_read_quotas, k)
        data, failed = aks.read_lists(k, LISTS)
    for required in ("nodes", "pods"):
        if required in failed:
            return {"available": False, "reason": failed[required]}
    pool_rows, pools_error = pools.result()
    quota_items, quotas_error = quotas.result()
    notes = aks.unreadable_notes(failed) + ([f"The node pools' Azure record couldn't be read: {pools_error}"] if pools_error else [])
    if quotas_error:
        notes.append(f"Namespace quotas couldn't be read: {quotas_error}")
    return {"available": True, "data": data, "hpas_read": "hpas" not in failed, "pools": pool_rows, "quotas": quota_items, "notes": notes,
            **_azure(client, cluster_id, pool_rows, network_settings, notes), "kube_settings": kube_settings}


def _azure(client, cluster_id, pool_rows, network_settings, notes):
    """The region's vCPU quota and VM sizes, the pools' subnets and each pool size's price."""
    sub = cluster_id.split("/")[2]
    location = (pool_rows[0].get("location") or "").lower() if pool_rows else ""
    usages, sizes = {}, {}
    if location:
        try:
            usages, sizes = readiness.region_quota(client, sub, location)
        except ArmError as error:
            notes.append(f"The vCPU quota couldn't be read: {str(error).splitlines()[0]}")
    subnet_ids = {s for r in pool_rows for s in (r.get("subnetId"), r.get("podSubnetId")) if s}
    try:
        subnets = readiness.read_subnets(client, subnet_ids, network_settings.get("subnet_warning_percent", 80),
                                         network_settings.get("subnet_critical_percent", 95))
    except ArmError as error:
        subnets = {}
        notes.append(f"The pools' subnets couldn't be read: {str(error).splitlines()[0]}")
    vm_sizes = sorted({r.get("vmSize") for r in pool_rows if r.get("vmSize")})
    price = {size: prices.vm_hourly(location, size) for size in vm_sizes}  # one at a time: the price list throttles bursts
    return {"location": location, "usages": usages, "sizes": sizes, "subnets": subnets, "prices": price}


# ------------------------------------------------------------------ the model: nodes, pods, pools

def owners(data):
    return aks_checks.map_pods(data["pods"], data["replicasets"], data["jobs"])[0]


def _node_row(n):
    md, st = n["metadata"], n.get("status") or {}
    labels, alloc, cap = md.get("labels") or {}, st.get("allocatable") or {}, st.get("capacity") or {}
    ready = any(c.get("type") == "Ready" and c.get("status") == "True" for c in st.get("conditions") or [])
    return {"name": md["name"], "pool": aks_checks._pool_of(n), "vm_size": labels.get("node.kubernetes.io/instance-type", ""),
            "zone": labels.get("topology.kubernetes.io/zone", ""), "ready": ready,
            "schedulable": ready and not (n.get("spec") or {}).get("unschedulable"),
            "alloc_cpu": parse_cpu(alloc.get("cpu")) or 0.0, "alloc_mem": parse_mem(alloc.get("memory")) or 0.0,
            "cap_cpu": parse_cpu(cap.get("cpu")) or 0.0, "cap_mem": parse_mem(cap.get("memory")) or 0.0,
            "max_pods": int(alloc.get("pods") or 0), "pods": [], "req_cpu": 0.0, "req_mem": 0.0, "lim_cpu": 0.0,
            "lim_mem": 0.0, "ds_cpu": 0.0, "ds_mem": 0.0, "ds_pods": 0}


def nodes_with_pods(data, pod_owner):
    """[node] with what its live pods request and limit, DaemonSet pods apart (every node in the pool carries them)."""
    nodes = {n["metadata"]["name"]: _node_row(n) for n in data["nodes"]}
    for p in data["pods"]:
        md, spec = p["metadata"], p.get("spec") or {}
        node = nodes.get(spec.get("nodeName"))
        if node is None or (p.get("status") or {}).get("phase") not in LIVE:
            continue
        rows = container_rows(containers_of(spec))
        t = pod_totals(rows)
        owner = pod_owner.get((md["namespace"], md["name"]))
        daemon = bool(owner and owner[1] == "DaemonSet")
        node["pods"].append({"namespace": md["namespace"], "pod": md["name"], "kind": owner[1] if owner else "",
                             "workload": owner[2] if owner else "", "daemonset": daemon, **t})
        node["req_cpu"] += t["cpu_request"]
        node["req_mem"] += t["memory_request"]
        node["lim_cpu"] += t["cpu_limit"]
        node["lim_mem"] += t["memory_limit"]
        if daemon:
            node["ds_cpu"] += t["cpu_request"]
            node["ds_mem"] += t["memory_request"]
            node["ds_pods"] += 1
    for node in nodes.values():
        node["free_cpu"] = max(node["alloc_cpu"] - node["req_cpu"], 0.0)
        node["free_mem"] = max(node["alloc_mem"] - node["req_mem"], 0.0)
        node["free_pods"] = max(node["max_pods"] - len(node["pods"]), 0)
    return sorted(nodes.values(), key=lambda n: (n["pool"], n["name"]))


def allocatable_ratio(nodes):
    """(cpu, memory): the share of a VM's size this cluster's nodes give pods, measured on the nodes themselves."""
    def share(alloc, cap):
        pairs = [(n[alloc], n[cap]) for n in nodes if n[cap]]
        return sum(a for a, _ in pairs) / sum(c for _, c in pairs) if pairs else None
    return share("alloc_cpu", "cap_cpu"), share("alloc_mem", "cap_mem")


def node_shape(model, vm_size, max_pods=None, pool=None):
    """What one more node of `vm_size` gives pods after the DaemonSets `pool`'s nodes carry: read off a node of that
    size in this cluster, else the SKU list's size times the share this cluster's nodes give pods (`estimate`)."""
    same = [n for n in model["nodes"] if n["vm_size"].lower() == (vm_size or "").lower()]
    carriers = [n for n in model["nodes"] if n["pool"] == pool] or model["nodes"]
    ds = max(((n["ds_cpu"], n["ds_mem"], n["ds_pods"]) for n in carriers), default=(0.0, 0.0, 0))
    if same:
        n = max(same, key=lambda x: x["alloc_mem"])
        cpu, mem, pods, estimate = n["alloc_cpu"], n["alloc_mem"], max_pods or n["max_pods"], False
    else:
        size = model["sizes"].get((vm_size or "").lower())
        ratio_cpu, ratio_mem = allocatable_ratio(model["nodes"])
        if not size or not size.vcpus or ratio_cpu is None:
            return None
        cpu, mem, pods, estimate = size.vcpus * 1000 * ratio_cpu, size.memory_gb * 1024 * ratio_mem, max_pods or 30, True
    return {"vm_size": vm_size, "alloc_cpu": cpu, "alloc_mem": mem, "max_pods": pods, "ds_cpu": ds[0], "ds_mem": ds[1],
            "ds_pods": ds[2], "free_cpu": max(cpu - ds[0], 0.0), "free_mem": max(mem - ds[1], 0.0),
            "free_pods": max(pods - ds[2], 0), "estimate": estimate}


def fits_on(free_cpu, free_mem, free_pods, cpu, mem):
    """How many pods of one size fit in that room."""
    counts = [free_pods]
    if cpu > 0:
        counts.append(math.floor(free_cpu / cpu))
    if mem > 0:
        counts.append(math.floor(free_mem / mem))
    return max(min(counts), 0)


def build(gathered):
    """The read turned into what every section works from."""
    data = gathered["data"]
    pod_owner = owners(data)
    nodes = nodes_with_pods(data, pod_owner)
    return {**gathered, "pod_owner": pod_owner, "nodes": nodes, "pool_rows": {r["pool"]: r for r in gathered["pools"]},
            "sidecars": injected_sidecars(data, pod_owner)}


def injected_sidecars(data, pod_owner):
    """{namespace: [container]}: containers the pods run that their workload's template doesn't list (a mesh's proxy
    added as pods are created), so a new workload in that namespace gets them too. Read off the pods, nothing named."""
    templates = {}
    for kind, key in (("Deployment", "deployments"), ("StatefulSet", "statefulsets"), ("DaemonSet", "daemonsets")):
        for o in data.get(key) or []:
            names = {c.get("name") for c in containers_of(o["spec"]["template"]["spec"])}
            templates[(o["metadata"]["namespace"], kind, o["metadata"]["name"])] = names
    seen = defaultdict(dict)
    for p in data["pods"]:
        owner = pod_owner.get((p["metadata"]["namespace"], p["metadata"]["name"]))
        if not owner or owner not in templates or (p.get("status") or {}).get("phase") not in LIVE:
            continue
        for row in container_rows(containers_of(p.get("spec") or {})):
            if row["name"] not in templates[owner]:
                entry = seen[owner[0]].setdefault(row["name"], {**row, "workloads": set()})
                entry["workloads"].add(owner[1:])
    return {ns: [{**{k: v for k, v in c.items() if k != "workloads"}, "workloads": len(c["workloads"])} for c in found.values()]
            for ns, found in seen.items()}


# ------------------------------------------------------------------ section 1: room on each node

def pool_view(model, name, nodes):
    row = model["pool_rows"].get(name) or {}
    size = model["sizes"].get((row.get("vmSize") or (nodes[0]["vm_size"] if nodes else "")).lower())
    autoscale = bool(row.get("autoscale"))
    now, top = len(nodes), (row.get("maxCount") if autoscale else len(nodes))
    node_ips, pod_ips = readiness.ips_per_node(row) if row else (None, None)
    subnet = model["subnets"].get(row.get("subnetId") or "")
    best = max(nodes, key=lambda n: min(n["free_cpu"] / n["alloc_cpu"] if n["alloc_cpu"] else 0,
                                        n["free_mem"] / n["alloc_mem"] if n["alloc_mem"] else 0), default=None)
    return {"pool": name, "mode": row.get("mode") or "", "vm_size": row.get("vmSize") or (nodes[0]["vm_size"] if nodes else ""),
            "spot": row.get("priority") == "Spot", "vcpus": size.vcpus if size else None,
            "memory_gb": size.memory_gb if size else None, "nodes": now, "autoscale": autoscale,
            "min": row.get("minCount"), "max": top, "can_add": max((top or now) - now, 0) if row else None,
            "max_pods": row.get("maxPods"), "ips_per_node": node_ips, "pod_ips_per_node": pod_ips,
            "subnet": _subnet_view(subnet), "price": model["prices"].get(row.get("vmSize") or ""),
            "most_free": {"node": best["name"], "cpu": best["free_cpu"], "memory": best["free_mem"]} if best else None,
            "daemonsets": {"cpu": max((n["ds_cpu"] for n in nodes), default=0), "memory": max((n["ds_mem"] for n in nodes), default=0),
                           "pods": max((n["ds_pods"] for n in nodes), default=0)},
            "node_rows": [_node_view(n) for n in nodes]}


def _subnet_view(subnet):
    if not subnet or subnet.get("used") is None or not subnet.get("usable"):
        return None
    return {"name": f"{subnet['row'].get('vnet')} / {subnet['name']}", "free": subnet["usable"] - subnet["used"],
            "usable": subnet["usable"]}


def _node_view(n):
    pct = lambda part, whole: round(100 * part / whole) if whole else None  # noqa: E731
    return {**{k: n[k] for k in ("name", "zone", "ready", "schedulable", "alloc_cpu", "alloc_mem", "req_cpu", "req_mem",
                                 "free_cpu", "free_mem", "lim_cpu", "lim_mem", "max_pods", "free_pods")},
            "pod_count": len(n["pods"]), "limits_cpu_pct": pct(n["lim_cpu"], n["alloc_cpu"]),
            "limits_mem_pct": pct(n["lim_mem"], n["alloc_mem"]),
            "pods": sorted(n["pods"], key=lambda p: (p["daemonset"], -p["memory_request"]))}


def quota_view(model):
    """The region's vCPU quota for the pools' families: free now and what one more node of each pool takes."""
    rows, by_name = [], model["usages"]
    for name, row in sorted(model["pool_rows"].items()):
        size = model["sizes"].get((row.get("vmSize") or "").lower())
        if not size or not size.family:
            continue
        usage = by_name.get("lowprioritycores" if row.get("priority") == "Spot" else size.family.lower())
        if usage:
            rows.append({"pool": name, "family": (usage.get("name") or {}).get("localizedValue") or size.family,
                         "free": int(usage.get("limit") or 0) - int(usage.get("currentValue") or 0), "per_node": size.vcpus})
    total = by_name.get("cores")
    return {"families": rows, "regional_free": int(total.get("limit") or 0) - int(total.get("currentValue") or 0) if total else None}


def room(model):
    by_pool = defaultdict(list)
    for n in model["nodes"]:
        by_pool[n["pool"]].append(n)
    names = sorted(set(by_pool) | set(model["pool_rows"]))
    return [pool_view(model, name, by_pool.get(name, [])) for name in names]
