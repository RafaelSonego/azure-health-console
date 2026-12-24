"""The pickers: tenants, subscriptions, resource groups and the resources in them."""
import json

from . import exposure, taxonomy
from .arm import ArmError, kql_list, rg_clause
from .cache import TtlCache

TENANTS_API_VERSION = "2022-12-01"
SUBSCRIPTIONS_API_VERSION = "2022-12-01"


def list_tenants(client):
    rows = client.get_paged("/tenants", TENANTS_API_VERSION)
    tenants = [{
        "id": row.get("tenantId"),
        "name": row.get("displayName") or row.get("defaultDomain") or row.get("tenantId"),
        "domain": row.get("defaultDomain") or "",
    } for row in rows]
    return sorted(tenants, key=lambda tenant: (tenant["name"] or "").lower())


def list_subscriptions(client):
    rows = client.get_paged("/subscriptions", SUBSCRIPTIONS_API_VERSION)
    subscriptions = [{
        "id": (row.get("subscriptionId") or "").lower(),
        "name": row.get("displayName") or row.get("subscriptionId"),
        "state": row.get("state") or "",
        "tenant_id": row.get("tenantId") or "",
    } for row in rows]
    return sorted(subscriptions, key=lambda sub: (sub["name"] or "").lower())


_MG_NAMES = ("resourcecontainers | where type =~ 'microsoft.resources/subscriptions'"
             " | mv-expand g = properties.managementGroupAncestorsChain"
             " | project name = tolower(tostring(g.name)), displayName = tostring(g.displayName) | distinct name, displayName")
_mg_names = TtlCache("management group names", 3600)


def management_group_names(client):
    """{management group ID: display name}, from the subscriptions' ancestor chains (Resource Graph doesn't list
    management groups to a subscription-scoped query); every group above a subscription you can see, the root included."""
    def load():
        try:
            rows = client.query(_MG_NAMES)
        except ArmError:
            return {}
        return {r["name"]: r["displayName"] for r in rows if r.get("name") and r.get("displayName")}
    return _mg_names.get_or_load(client.identity.tenant_id, load)


def scope_names(client):
    """Names for scopes.label: subscriptions by ID, plus management groups by ID."""
    return {**management_group_names(client), **{s["id"]: s["name"] for s in list_subscriptions(client)}}


def list_resource_groups(client, subscription_ids):
    if not subscription_ids:
        return []
    rows = client.query(
        "ResourceContainers"
        " | where type =~ 'microsoft.resources/subscriptions/resourcegroups'"
        " | project id, name, subscriptionId, location, tags",
        subscriptions=subscription_ids,
    )
    groups = [{
        "id": row.get("id"),
        "name": row.get("name"),
        "subscription_id": (row.get("subscriptionId") or "").lower(),
        "location": row.get("location") or "",
        # Azure tag names are case-insensitive, so filters match on the lowercased key.
        "tags": {str(k).lower(): str(v) for k, v in (row.get("tags") or {}).items()},
    } for row in rows]
    return sorted(groups, key=lambda group: (group["name"] or "").lower())


def list_resources(client, groups):
    """`groups` is a list of (subscription_id, resource_group) pairs."""
    if not groups:
        return {"resources": [], "hidden": 0}
    keys = [f"{sub.lower()}/{rg.lower()}" for sub, rg in groups]
    rows = client.query(
        "Resources"
        f" | where strcat(tolower(subscriptionId), '/', tolower(resourceGroup)) in ({kql_list(keys)})"
        " | project id, name, type=tolower(type), kind, location, resourceGroup,"
        f" subscriptionId, provisioningState=tostring(properties.provisioningState), {exposure.COLUMNS}",
        subscriptions=sorted({sub.lower() for sub, _rg in groups}),
    )
    kept = [row for row in rows if not taxonomy.is_noise(row.get("type"))]
    exposure.add_web_restrictions(client, kept, sorted({sub.lower() for sub, _rg in groups}))  # failed: stays "not read"
    resources = sorted((_resource(row) for row in kept), key=lambda r: (r["display_type"].lower(), (r["name"] or "").lower()))
    noise = sorted((_resource(row) for row in rows if taxonomy.is_noise(row.get("type"))),
                   key=lambda r: (r["display_type"].lower(), (r["name"] or "").lower()))
    return {"resources": resources, "hidden": len(noise), "hidden_resources": noise}


def scope_size(client, subscriptions, groups, most_subscriptions, most_resources):
    """How big the scope in use is, and whether it's past either setting (the notice under the scope bar)."""
    rows = client.query("Resources" + rg_clause(groups) + " | summarize n=count()", subscriptions=subscriptions)
    resources = sum(int(row.get("n") or 0) for row in rows)  # one row per batch of subscriptions
    return {"subscriptions": len(subscriptions), "resources": resources,
            "big": len(subscriptions) > most_subscriptions or resources > most_resources}


def _resource(row):
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "type": row.get("type"),
        "display_type": taxonomy.display_name(row.get("type"), row.get("kind")),
        "location": row.get("location") or "",
        "resource_group": row.get("resourceGroup") or "",
        "subscription_id": (row.get("subscriptionId") or "").lower(),
        "provisioning_state": row.get("provisioningState") or "",
        "exposure": exposure.classify(row),
        "tier_rank": taxonomy.TIER_RANK[taxonomy.tier(row.get("type"))],
        "plumbing": bool(taxonomy.graph_role(row.get("type"))),
    }


FIND_MIN = 2
FIND_LIMIT = 500
SITES = "microsoft.web/sites"
# Each product Azure files under microsoft.web/sites: a kind it has, and the KQL that picks only it.
SITE_KINDS = [("functionapp,workflowapp", "kind contains 'workflowapp'"),
              ("functionapp", "kind contains 'functionapp' and kind !contains 'workflowapp'"),
              ("app", "kind !contains 'functionapp'")]


def _site_kinds(text):
    """The KQL picking the web sites whose product `text` names ("logic app" → Standard Logic Apps), so a few
    products aren't cut by hundreds of other sites; None when it names them all ("app service")."""
    lowered = text.lower()
    picked = [clause for kind, clause in SITE_KINDS if lowered in taxonomy.names_for(SITES, kind)]
    return None if len(picked) == len(SITE_KINDS) else " or ".join(f"({c})" for c in picked)


def find_resources(client, text, subscriptions, groups=None, limit=FIND_LIMIT):
    """Resources in scope whose name or type mentions `text` ("kubernetes" finds AKS clusters): one Resource Graph
    query across the scope, for Browse's filter. {"resources": [...], "truncated": bool}."""
    text = (text or "").strip()
    if len(text) < FIND_MIN or not subscriptions:
        return {"resources": [], "truncated": False}
    needle = json.dumps(text)
    types = taxonomy.types_called(text)
    sites = _site_kinds(text) if SITES in types else None
    types = [t for t in types if t != SITES or sites is None]
    where = f"name contains {needle} or type contains {needle}" + (f" or type in~ ({kql_list(types)})" if types else "") \
        + (f" or (type =~ '{SITES}' and ({sites}))" if sites else "")
    scope = (f" | where strcat(tolower(subscriptionId), '/', tolower(resourceGroup)) in ({kql_list([g.lower() for g in groups])})"
             if groups is not None else "")
    rows = client.query(
        f"Resources{scope} | where ({where}) and type !in~ ({kql_list(taxonomy.NOISE_TYPES)})"  # the limit counts kept ones
        " | project id, name, type=tolower(type), kind, location, resourceGroup,"
        f" subscriptionId, provisioningState=tostring(properties.provisioningState), {exposure.COLUMNS}"
        f" | order by name asc | take {limit + 1}",
        subscriptions=sorted(s.lower() for s in subscriptions),
    )
    lowered = text.lower()
    kept = [_resource(row) for row in rows[:limit] if not taxonomy.is_noise(row.get("type"))
            and (lowered in (row.get("name") or "").lower() or lowered in taxonomy.names_for(row.get("type"), row.get("kind") or ""))]
    kept.sort(key=lambda r: (r["display_type"].lower(), (r["name"] or "").lower()))
    return {"resources": kept, "truncated": len(rows) > limit}
