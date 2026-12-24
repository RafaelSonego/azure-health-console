"""What a resource runs on, found from data: every resource in a resource group Azure manages for it (an AKS node
resource group, a Databricks managed group; `managedBy` names the resource) and the compute or hosting its own record
names (an App Service plan, a VM's disks), each with Resource Health now. Then Azure's own events about the VMs and
scale sets among them, read separately, after the page shows. The reverse, what runs on it (a plan's apps), is `hosted`."""
from concurrent.futures import ThreadPoolExecutor

from .. import ids, taxonomy
from ..arm import ArmError, kql_list, kql_string
from . import vmss

LIMIT = 300  # resources listed; an AKS node group holds a few dozen
HOSTING = ("compute", "platform")  # the graph's bands for what something runs on (taxonomy.TIERS)
NOT_UNDER = ("observability", "security", "outside")  # in a managed group but not run on: alert rules, identities
COMPUTE = (vmss.VMSS_TYPE, "microsoft.compute/virtualmachines")
_COLUMNS = "id, name, type, kind, resourceGroup, subscriptionId, location, tags, properties"


def _found(client, resource_id):
    """(the rows it runs on, the managed groups' names, whether the list was cut). Raises ArmError."""
    lowered = ids.normalise(resource_id)
    sub = ids.subscription_of(lowered)
    own = client.query(f"Resources | where tolower(id) == {kql_string(lowered)}"
                       " | project id, type, properties, identity, managedBy", subscriptions=[sub])
    groups = client.query("resourcecontainers | where type =~ 'microsoft.resources/subscriptions/resourcegroups'"
                          f" | where tolower(managedBy) == {kql_string(lowered)} | project name, subscriptionId")
    named = sorted(ids.referenced_ids(own[0])) if own else []
    where = [f"tolower(id) in ({kql_list(named)})"] if named else []
    by_sub = {}
    for group in groups:
        by_sub.setdefault(group["subscriptionId"].lower(), []).append(group["name"].lower())
    where += [f"(subscriptionId =~ {kql_string(s)} and tolower(resourceGroup) in ({kql_list(names)}))"
              for s, names in by_sub.items()]
    if not where:
        return [], [], False
    rows = client.query(f"Resources | where {' or '.join(where)} | project {_COLUMNS} | take {LIMIT + 1}",
                        subscriptions=sorted({sub, *by_sub}))
    managed = {(s, n) for s, names in by_sub.items() for n in names}

    def runs_on_it(row):
        band = taxonomy.tier(row.get("type"))
        in_managed = ((row.get("subscriptionId") or "").lower(), (row.get("resourceGroup") or "").lower()) in managed
        return band in HOSTING or (in_managed and band not in NOT_UNDER)
    keep = [r for r in rows if ids.normalise(r["id"]) != lowered and runs_on_it(r)]
    return keep[:LIMIT], sorted(g["name"] for g in groups), len(rows) > LIMIT


def _health_now(client, rows):
    """{resource ID: Resource Health now} for the rows, in one Resource Graph query."""
    if not rows:
        return {}
    found = client.query("HealthResources | where type =~ 'microsoft.resourcehealth/availabilitystatuses'"
                         f" | where tolower(tostring(properties.targetResourceId)) in ({kql_list([ids.normalise(r['id']) for r in rows])})"
                         " | project target=tolower(tostring(properties.targetResourceId)),"
                         " state=tostring(properties.availabilityState), summary=tostring(properties.summary),"
                         " since=tostring(properties.occurredTime)",
                         subscriptions=sorted({ids.subscription_of(r["id"]) for r in rows}))
    return {r["target"]: r for r in found}


def _listed(client, rows, groups, out):
    """Fill out["resources"] from the rows, each with Resource Health now; worst first, then compute before the rest."""
    try:
        health = _health_now(client, rows)
    except ArmError as error:
        health = {}
        out["errors"].append(f"Resource Health now: {str(error).splitlines()[0]}")
    groups = {g.lower(): g for g in groups}  # Resource Graph lower-cases a row's resourceGroup
    for row in rows:
        now = health.get(ids.normalise(row["id"]), {})
        kind = (row.get("type") or "").lower()
        out["resources"].append({
            "id": row["id"], "name": row.get("name") or ids.name_of(row["id"]), "type": kind,
            "display_type": taxonomy.display_name(kind, row.get("kind")),
            "group": groups.get((row.get("resourceGroup") or "").lower(), row.get("resourceGroup") or ""),
            "via": "managed" if (row.get("resourceGroup") or "").lower() in groups else "named",
            "compute": kind in COMPUTE, "health": now.get("state") or "", "health_summary": now.get("summary") or "",
            "health_since": now.get("since") or ""})
    rank = {"Unavailable": 0, "Degraded": 1, "Unknown": 2}
    out["resources"].sort(key=lambda r: (rank.get(r["health"], 3), not r["compute"], r["display_type"], r["name"]))
    return out


def runs_on(client, resource_id):
    """What it runs on, each with its type, where it was found (a managed group or its own record) and Resource
    Health now. Nothing found is an empty list, not an error."""
    out = {"resources": [], "groups": [], "truncated": False, "errors": []}
    try:
        rows, out["groups"], out["truncated"] = _found(client, resource_id)
    except ArmError as error:
        out["errors"].append(f"What it runs on: {str(error).splitlines()[0]}")
        return out
    return _listed(client, rows, out["groups"], out)


# A host's type -> the property each type it hosts names it in (the reverse of runs_on's "named in its settings").
HOSTS = {
    "microsoft.web/serverfarms": ["properties.serverFarmId"],
    "microsoft.web/hostingenvironments": ["properties.hostingEnvironmentProfile.id"],
    "microsoft.app/managedenvironments": ["properties.managedEnvironmentId", "properties.environmentId"],
}


def hosted(client, resource_id):
    """What runs on it: every resource whose own record names it as its host (a plan's apps, an environment's
    container apps), with Resource Health now. A type that hosts nothing answers without asking Azure."""
    out = {"resources": [], "groups": [], "truncated": False, "errors": []}
    fields = HOSTS.get(ids.resource_type_of(resource_id))
    if not fields:
        return out
    lowered = ids.normalise(resource_id)
    where = " or ".join(f"tolower(tostring({f})) == {kql_string(lowered)}" for f in fields)
    try:
        rows = client.query(f"Resources | where {where} | project {_COLUMNS} | take {LIMIT + 1}",
                            subscriptions=[ids.subscription_of(lowered)])
    except ArmError as error:
        out["errors"].append(f"What runs on it: {str(error).splitlines()[0]}")
        return out
    out["truncated"] = len(rows) > LIMIT
    return _listed(client, rows[:LIMIT], [], out)


def events(client, resource_id, days=30, now=None):
    """Azure's own events about the VMs and scale sets it runs on (a failing host, a redeploy and its date, instances
    replaced since), like a cluster's Nodes tab, for any resource. One read per scale set or VM; only when asked."""
    try:
        rows, _groups, _cut = _found(client, resource_id)
    except ArmError as error:
        return {"available": False, "reason": str(error).splitlines()[0], "days": days}
    sets = [r for r in rows if (r.get("type") or "").lower() == vmss.VMSS_TYPE]
    plain = [r for r in rows if (r.get("type") or "").lower() == "microsoft.compute/virtualmachines"]
    try:
        with ThreadPoolExecutor(max_workers=vmss.EVENT_WORKERS) as pool:
            listed = list(pool.map(lambda s: client.get_paged(f"{s['id']}/virtualMachines", vmss.COMPUTE_API_VERSION), sets))
    except ArmError as error:
        return {"available": False, "reason": str(error).splitlines()[0], "days": days}
    return {**vmss.azure_events(client, sets, {s["id"]: vms for s, vms in zip(sets, listed)}, plain, days, now),
            "compute": len(sets) + len(plain)}
