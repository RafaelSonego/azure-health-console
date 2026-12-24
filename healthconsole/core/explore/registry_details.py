"""A container registry's Details for an incident, from what Reader can see: pulls and pushes that failed, its storage
against the limit, replications, task runs that failed, what pulls from it and how it's set up. Its repositories and
images aren't listed: that is the registry's own API (acr.py reads one image's tags), which needs AcrPull. A task's steps
and credentials are dropped as they're read."""
from datetime import timedelta

from .. import ids
from ..arm import kql_list, kql_string
from ..model import CRITICAL, HEALTHY, WARNING
from ..user_access import role_names
from .details_parts import Reads, ago, fact, limit_colour, moment, size_text, summed
from .scale_rules import plural

RUNS_API = "2019-06-01-preview"  # task runs and tasks have no stable version
RUNS_READ, SHOWN = 20, 10
INCLUDED = "Size"  # storage the SKU includes; more is billed, not refused
LIMITS = {"MaximumStorageCapacity": "Storage", "Webhooks": "Webhooks", "Geo-replications": "Replications",
          "IPRules": "IP rules", "VNetRules": "Network rules", "PrivateEndpointConnections": "Private endpoints",
          "ScopeMaps": "Scope maps", "Tokens": "Tokens"}
REPLICA_STATES = {"Ready": None, "Syncing": WARNING, "Failed": CRITICAL}
PULLERS = ("microsoft.web/sites", "microsoft.app/containerapps", "microsoft.app/jobs")


def sections(client, row, tolerant):
    """Pulls and pushes, Storage and limits, Replications, Tasks, What pulls from it, How it's set up."""
    props = row.get("properties") or {}
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    hour_start = day.now - timedelta(hours=1)
    pulls, pulled, pushes, pushed, usages, replicas, tasks, runs, users = Reads.all(
        *[lambda n=n: day.series(n, "Total", "PT1H", refused=None)
          for n in ("TotalPullCount", "SuccessfulPullCount", "TotalPushCount", "SuccessfulPushCount")],
        lambda: day.get(f"{row['id']}/listUsages", unreadable={"value": None}).get("value"),
        lambda: day.get(f"{row['id']}/replications", unreadable={"value": None}).get("value"),
        lambda: _tasks(day, row["id"]), lambda: _runs(day, row["id"]),
        lambda: tolerant(lambda: [pullers(client, row)], [None])[0])
    return [_traffic(pulls, pulled, pushes, pushed, hour_start), _limits(usages, row), _replicas(replicas, row),
            _tasks_section(tasks, runs, day.now), _pullers_section(users, props), _setup(row, replicas)]


def _tasks(day, registry_id):
    """Its tasks, without their steps and credentials (a step can carry values)."""
    found = day.tolerant(lambda: [day.client.get_pages(f"{registry_id}/tasks", RUNS_API, max_pages=2)[0]], None)
    return None if found is None else [{"name": t.get("name"), "properties": {
        k: v for k, v in (t.get("properties") or {}).items() if k in ("status", "trigger", "isSystemTask")}} for t in found[0]]


def _runs(day, registry_id):
    found = day.tolerant(lambda: [day.client.get(f"{registry_id}/runs", RUNS_API, params={"$top": RUNS_READ},
                                                 tolerate=(400, 404))], None)
    return None if found is None else [(r.get("properties") or {}) for r in (found[0] or {}).get("value") or []]


def _traffic(pulls, pulled, pushes, pushed, hour_start):
    facts = [_failed("Pulls", pulls, pulled, hour_start), _failed("Pushes", pushes, pushed, hour_start)]
    return {"title": "Pulls and pushes, last 24 hours", "facts": facts, "note": (
        "From Azure Monitor: every pull or push against the ones that worked. One that failed is yellow (a wrong image "
        "name or tag, no permission, a blocked network); red when none worked in the last hour.")}


def _failed(label, tried, worked, hour_start):
    if tried is None or worked is None:  # a refused count would read as nothing working
        return fact(label, "not readable")
    total, ok = summed(tried), summed(worked)
    if not total:
        return fact(label, "none")
    lost = max(round(total - ok), 0)
    if not lost:
        return fact(label, f"{total:,.0f}, every one worked", HEALTHY)
    recent, recent_ok = summed(tried, hour_start), summed(worked, hour_start)
    status = CRITICAL if recent and not recent_ok else WARNING
    return fact(label, f"{lost:,} of {total:,.0f} failed" + (", none worked in the last hour" if status == CRITICAL else ""),
                status)


def _limits(usages, row):
    if usages is None:
        return {"title": "Storage and limits", "facts": [fact("Use", "not readable")]}
    by_name = {u.get("name"): u for u in usages}
    facts = []
    included = by_name.get(INCLUDED)
    if included and included.get("limit"):
        used, limit = included.get("currentValue") or 0, included["limit"]
        facts.append(fact("Storage used", f"{size_text(used)} of {size_text(limit)} included with "
                          f"{(row.get('sku') or {}).get('name') or 'its SKU'}" + (", the rest billed per GB" if used > limit else "")))
    for name, label in LIMITS.items():
        u = by_name.get(name)
        if not u or (u.get("limit") or 0) <= 0 or (name != "MaximumStorageCapacity" and not u.get("currentValue")):  # -1: none
            continue
        used, limit = u.get("currentValue") or 0, u["limit"]
        share = round(100 * used / limit)
        words = f"{size_text(used)} of {size_text(limit)}" if u.get("unit") == "Bytes" else f"{used:,} of {limit:,}"
        storage = name == "MaximumStorageCapacity"  # at it pushes fail; at a count limit, only adding more does
        colour = limit_colour(share) if storage else WARNING if share >= 100 else None
        facts.append(fact(f"{label} (limit)", f"{words} ({share}%)" + ("" if storage or not colour else ": none can be added"),
                          colour, setting=not storage and bool(colour)))
    return {"title": "Storage and limits", "facts": facts or [fact("Use", "nothing reported")], "note": (
        "From Azure. Storage beyond what the SKU includes is billed, not refused; the storage limit is where pushes "
        "fail: yellow from 80%, red from 95%. A count limit reached (webhooks, rules) is yellow as how it's set up.")}


def _regions(replicas, row):
    """(home region, [(region, replica)] with the home first): Azure lists the home region as a replication too."""
    home = (row.get("location") or "").lower().replace(" ", "")
    where = lambda r: (r.get("location") or r.get("name") or "").lower().replace(" ", "")  # noqa: E731
    return home, sorted(((where(r), r) for r in replicas), key=lambda x: (x[0] != home, x[0]))


def _replicas(replicas, row):
    if replicas is None:
        return {"title": "Replications", "facts": [fact("Replications", "not readable")]}
    home, regions = _regions(replicas, row)
    if not any(region != home for region, _ in regions):
        return {"title": "Replications", "facts": [fact("Replications", "none: it is in one region only")]}
    facts = []
    for region, r in regions:
        p = r.get("properties") or {}
        status = (p.get("status") or {}).get("displayStatus") or p.get("provisioningState") or "unknown"
        colour = CRITICAL if p.get("provisioningState") == "Failed" else REPLICA_STATES.get(status, WARNING)
        message = (p.get("status") or {}).get("message")
        words = status + (f": {message}" if message and colour else "") + (
            "" if p.get("regionEndpointEnabled", True) else ", taking no traffic (its endpoint is turned off)")
        facts.append(fact(f"{region} (home)" if region == home else region, words, colour or HEALTHY))
    return {"title": "Replications", "facts": facts, "note": (
        "From Azure: every region it's in, its home region first. A pull goes to the nearest one: a replica that "
        "failed or is still syncing can serve old images or none. Red when it failed, yellow while syncing.")}


def geo_replication(replicas, row):
    """"canadacentral (home) and canadaeast, all ready", "none: one region only", or "not readable"."""
    if replicas is None:
        return "not readable"
    home, regions = _regions(replicas, row)
    if not any(region != home for region, _ in regions):
        return "none: one region only"
    names = [f"{region} (home)" if region == home else region for region, _ in regions]
    ready = all(((r.get("properties") or {}).get("status") or {}).get("displayStatus") == "Ready" for _, r in regions)
    listed = ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"{listed}, " + ("all ready" if ready else "not all ready: see Replications")


def _tasks_section(tasks, runs, now):
    if tasks is None and runs is None:
        return {"title": "Tasks", "facts": [fact("Tasks", "not readable")]}
    facts = []
    failed = [r for r in runs or [] if r.get("status") in ("Failed", "Error", "Timeout")]
    for r in failed[:SHOWN]:
        when = moment(r.get("finishTime") or r.get("createTime"))
        recent = when is not None and now - when <= timedelta(hours=24)
        facts.append(fact(f"Run {r.get('runId')} ({r.get('task') or r.get('runType') or 'quick run'})",
                          f"{r.get('status')} {ago(when, now)}" + (f": {r['runErrorMessage']}" if r.get("runErrorMessage") else ""),
                          WARNING if recent else None))
    stopped = [t["name"] for t in tasks or [] if (t["properties"].get("status") or "Enabled") != "Enabled"]
    if stopped:
        facts.append(fact("Tasks turned off", ", ".join(stopped[:SHOWN])))
    if not facts:
        newest = moment((runs or [{}])[0].get("finishTime")) if runs else None
        facts.append(fact("Runs", f"none of the last {len(runs)} failed (newest {ago(newest, now)})", HEALTHY) if runs
                     else fact("Runs", "none"))
    listed = [t for t in tasks or [] if not t["properties"].get("isSystemTask")]
    return {"title": f"Tasks ({plural(len(listed), 'task')})", "facts": facts, "note": (
        f"From Azure: its newest {RUNS_READ} task runs. Tasks build images or purge old ones on a schedule; a run "
        "that failed in the last 24 hours is yellow, older ones are listed without colour.")}


def pullers(client, row):
    """[{id, name, type, how}]: web apps and container apps whose settings name its login server, and AKS clusters
    whose kubelet identity holds a role on it (or above it). Three queries side by side. Raises ArmError."""
    server = ((row.get("properties") or {}).get("loginServer") or "").lower()
    if not server:
        return []
    named = kql_string(server)
    lowered = ids.normalise(row["id"])
    covering = [lowered, "/".join(lowered.split("/")[:5]), "/".join(lowered.split("/")[:3])]
    apps, held, clusters = Reads.all(
        lambda: client.query(
            f"Resources | where type in~ ({kql_list(PULLERS)})"
            " | extend fx = tolower(strcat(tostring(properties.siteConfig.linuxFxVersion), tostring(properties.siteConfig.windowsFxVersion)))"
            f" | extend inImages = tolower(tostring(properties.template.containers)) contains {named}"
            f" | where fx contains {named} or inImages or tolower(tostring(properties.configuration.registries)) contains {named}"
            " | project id, name, type, mi = tobool(properties.siteConfig.acrUseManagedIdentityCreds),"
            " registries = properties.configuration.registries"),
        lambda: client.query("authorizationresources | where type =~ 'microsoft.authorization/roleassignments'"
                             f" | where tolower(tostring(properties.scope)) in ({kql_list(covering)})"
                             " | where tostring(properties.principalType) =~ 'ServicePrincipal'"
                             " | project principal = tostring(properties.principalId),"
                             " role = tolower(tostring(split(properties.roleDefinitionId, '/')[-1]))"),
        lambda: client.query("Resources | where type =~ 'microsoft.containerservice/managedclusters'"
                             " | extend kubelet = tostring(properties.identityProfile.kubeletidentity.objectId)"
                             " | where isnotempty(kubelet) | project id, name, kubelet"))
    out = [{"id": a["id"], "name": a["name"], "type": a["type"].lower(), "how": _how(a, server, row)} for a in apps]
    return out + _clusters(client, held, clusters)


def _how(app, server, row):
    """How an app signs in to pull: "identity", "password", "admin" (the registry's admin user) or "unknown"."""
    if app["type"].lower() == "microsoft.web/sites":
        return "identity" if app.get("mi") else "password"
    entry = next((r for r in app.get("registries") or [] if (r.get("server") or "").lower() == server), None)
    if not entry:
        return "unknown"
    if entry.get("identity"):
        return "identity"
    return "admin" if (entry.get("username") or "").lower() == (row.get("name") or "").lower() else "password"


def _clusters(client, held, clusters):
    """The clusters whose kubelet identity holds one of the role assignments, with those roles by name."""
    roles = {}
    for h in held:
        roles.setdefault(h["principal"], set()).add(h["role"])
    found = [c for c in clusters if c["kubelet"] in roles]
    names = role_names(client, {r for c in found for r in roles[c["kubelet"]]}) if found else {}
    return [{"id": c["id"], "name": c["name"], "type": "microsoft.containerservice/managedclusters", "how": "role",
             "roles": ", ".join(sorted(names.get(r, r) for r in roles[c["kubelet"]]))} for c in found]


HOW = {"identity": "with its managed identity", "password": "with a username and password in its settings (not read)",
       "admin": "with the registry's admin password", "unknown": "names it in its settings"}
KIND = {"microsoft.web/sites": "Web app", "microsoft.app/containerapps": "Container app", "microsoft.app/jobs": "Container Apps job",
        "microsoft.containerservice/managedclusters": "AKS cluster"}


def _pullers_section(users, props):
    if users is None:
        return {"title": "What pulls from it", "facts": [fact("Apps and clusters", "not readable")]}
    facts = []
    for u in sorted(users, key=lambda u: (KIND.get(u["type"], u["type"]).lower(), u["name"].lower())):
        refused = u["how"] == "admin" and not props.get("adminUserEnabled")
        words = f"its kubelet identity holds {u['roles']}" if u["how"] == "role" else HOW[u["how"]]
        facts.append({**fact(u["name"], words + (": the admin user is off, so its pulls are refused" if refused else ""),
                             CRITICAL if refused else None), "kind": KIND.get(u["type"], u["type"])})
    return {"title": f"What pulls from it ({len(users)})", "facts": facts or [fact("Apps and clusters", "none found")], "note": (
        "From Resource Graph: web apps and container apps whose settings name its login server, and AKS clusters whose "
        "node identity has a role on it, its resource group or subscription. A cluster pulling with an image pull "
        "secret isn't seen. Red when an app signs in with the admin password and the admin user is off.")}


def _setup(row, replicas):
    p, sku = row.get("properties") or {}, (row.get("sku") or {}).get("name") or ""
    policies = p.get("policies") or {}
    retention = policies.get("retentionPolicy") or {}
    soft = policies.get("softDeletePolicy") or {}
    admin = p.get("adminUserEnabled")
    facts = [fact("SKU", sku), fact("Login server", p.get("loginServer")),
             fact("Admin user", "on: a shared username and password can push and pull, and can't be traced to a person or app"
                  if admin else "off", WARNING if admin else None, setting=bool(admin)),
             fact("Anonymous pull", "on: anyone who can reach it can pull" if p.get("anonymousPullEnabled") else "off",
                  WARNING if p.get("anonymousPullEnabled") else None, setting=bool(p.get("anonymousPullEnabled"))),
             fact("Public network access", p.get("publicNetworkAccess")),
             fact("Untagged images", f"deleted after {plural(retention.get('days'), 'day')}" if retention.get("status") == "enabled"
                  else "kept until someone deletes them" if sku == "Premium" else "kept (retention needs Premium)"),
             fact("Soft delete", f"on, {plural(soft.get('retentionDays'), 'day')}" if soft.get("status") == "enabled" else "off"),
             fact("Content trust", "on" if (policies.get("trustPolicy") or {}).get("status") == "enabled" else "off"),
             fact("Geo-replication", geo_replication(replicas, row)),
             fact("Zone redundancy", p.get("zoneRedundancy")),
             fact("Created", str(p.get("creationDate") or "")[:10] or None)]
    return {"title": "How it's set up", "facts": facts, "note": (
        "From its settings. The admin user or anonymous pull on is yellow as how it's set up. Its repositories and "
        "images aren't listed: that is the registry's own API, which needs AcrPull (Reader can't) and often a private "
        "network. Image vulnerabilities, and the tags of a vulnerable image, are on the Vulnerabilities tab.")}

