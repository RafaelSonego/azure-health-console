"""From one resource outward: what it references and what references it, up to N hops.

Relations come from resource IDs found inside properties, so this works on
types nobody wrote a rule for; type-specific rules only add edges."""
import json
import logging
from dataclasses import dataclass

from . import app_identities, graph as entra, ids, taxonomy, user_access
from .arm import AccessDenied, ArmError, kql_list, kql_string
from .model import UNKNOWN, Edge, Node

logger = logging.getLogger(__name__)

FETCH_BATCH = 100
RESOURCE_COLUMNS = ("id, name, type=tolower(type), kind, location, resourceGroup,"
                    " subscriptionId, properties, identity, sku, managedBy")


@dataclass
class DiscoveryOptions:
    auto: bool = False
    depth: int = 2
    max_nodes: int = 60
    inbound: bool = True
    inbound_limit: int = 25
    inbound_scope: str = "subscription"
    refresh_minutes: int = 5  # the page's own: how often a graph on screen checks again


class _Graph:
    def __init__(self, max_nodes):
        self.nodes = {}
        self.edges = []
        self.warnings = []
        self.apps = []
        self.max_nodes = max_nodes
        self.full_note = f"Stopped at {max_nodes} resources. Raise max_nodes or lower the depth to see more."
        self._full_warned = False

    def add(self, node, capped=True):
        if node.id in self.nodes:
            return True
        if capped and len(self.nodes) >= self.max_nodes:
            if not self._full_warned:
                self.warnings.append(self.full_note)
                self._full_warned = True
            return False
        self.nodes[node.id] = node
        return True

    def link(self, source, target, label, kind=""):
        if source != target and source in self.nodes and target in self.nodes:
            self.edges.append(Edge(source=source, target=target, label=label, kind=kind))


def discover(client, root_id, options, progress=None):
    report = progress or (lambda message: None)
    graph = _Graph(options.max_nodes)
    root = ids.normalise(root_id)

    report("Reading the selected resource")
    rows = _fetch(client, {root})
    if root not in rows:
        graph.add(_unreadable(root, hop=0, direction="root"))
        graph.warnings.append(
            "The selected resource can't be read with this session. It may no longer exist, "
            "or it needs Reader on the resource, its resource group or subscription "
            "(activate it in PIM if you're eligible, then click Refresh access)."
        )
        return graph
    graph.add(_node(rows[root], hop=0, direction="root"))

    if options.inbound and options.depth > 0:
        report("Finding resources that point at it")
        _add_inbound(client, graph, graph.nodes[root], options)

    frontier = [root]
    for hop in range(1, options.depth + 1):
        report(f"Following references, hop {hop} of {options.depth}")
        frontier = _expand(client, graph, frontier, hop)
        if not frontier:
            break

    report("Reading role assignments")
    _add_role_links(client, graph, [n.properties for n in graph.nodes.values() if n.readable and n.properties],
                    add_targets=True)
    _add_app_roles(client, graph, [n.properties for n in graph.nodes.values() if n.readable and n.properties])
    _dedupe(graph)
    return graph


def discover_group(client, subscription_id, resource_group, options, progress=None):
    """Every resource in one resource group, the links between them, and what they reference
    outside the group (one hop, not expanded further)."""
    report = progress or (lambda message: None)
    graph = _Graph(options.max_nodes)
    report("Listing the resource group's resources")
    rows = client.query(
        f"Resources | where resourceGroup =~ {json.dumps(resource_group)}"
        f" | where tolower(type) !in ({kql_list(taxonomy.NOISE_TYPES)})"
        f" | project {RESOURCE_COLUMNS}", subscriptions=[subscription_id])
    rows.sort(key=lambda r: (taxonomy.display_name(r.get("type"), r.get("kind")), r.get("name") or ""))
    for row in rows:  # the whole group, whatever max_nodes says: it limits only what's added from outside it
        graph.add(_node(row, hop=0, direction="group"), capped=False)
    if not rows:
        graph.warnings.append("No resources in this resource group are readable with this session.")
        return graph
    graph.max_nodes = len(graph.nodes) + options.max_nodes
    graph.full_note = (f"Stopped adding what the group references outside it at {options.max_nodes} resources "
                       "(max_nodes); every resource in the group is here.")
    report("Linking resources")
    members = [node_id for node_id, node in graph.nodes.items() if node.hop == 0]
    _expand(client, graph, members, hop=1, follow_leaves=True)
    report("Reading role assignments")
    _add_role_links(client, graph, rows)
    _add_app_roles(client, graph, rows)
    _dedupe(graph)
    return graph


USER_ASSIGNED = "microsoft.managedidentity/userassignedidentities"
# One query for every identity in the group; role names come from user_access.role_names (built-in ones aren't here).
ROLE_ASSIGNMENTS = (
    "authorizationresources | where type =~ 'microsoft.authorization/roleassignments'"
    " | extend principalId = tolower(tostring(properties.principalId)), scope = tolower(tostring(properties.scope)),"
    " roleGuid = tolower(extract(@'([0-9a-fA-F-]{{36}})$', 1, tostring(properties.roleDefinitionId)))"
    " | where principalId in ({principals}) | project principalId, scope, roleGuid")
PRINCIPAL_BATCH = 400


def _principals(rows):
    """{principal object ID: the resource that signs in as it}. A user-assigned identity is its own principal; a
    system-assigned identity, or an AKS cluster's kubelet identity, belongs to its resource unless that's an identity here."""
    owners, identities = {}, {}
    for row in rows:
        resource_id, props = ids.normalise(row.get("id")), row.get("properties") or {}
        if (row.get("type") or "").lower() == USER_ASSIGNED and props.get("principalId"):
            identities[str(props["principalId"]).lower()] = resource_id
        kubelet = ((props.get("identityProfile") or {}).get("kubeletidentity") or {}).get("objectId")
        for principal in ((row.get("identity") or {}).get("principalId"), kubelet):
            if principal:
                owners.setdefault(str(principal).lower(), resource_id)
    return {**owners, **identities}


def _add_role_links(client, graph, rows, add_targets=False):
    """An arrow from each identity in `rows` to every resource it holds a role on, labelled with the role(s); a role on
    part of a resource (a storage container) counts for the resource. `add_targets` also adds those resources to the
    graph (a single resource's picture), else only ones already in it are linked (a group). Roles on a whole group,
    subscription or management group go on the holder's node (`roles`). A failed read is a note, not a failed check."""
    owners = {p: o for p, o in _principals(rows).items() if o in graph.nodes}
    if not owners:
        return
    subscriptions = sorted({n.subscription_id for n in graph.nodes.values() if n.subscription_id})
    principals, found = sorted(owners), []
    try:
        for start in range(0, len(principals), PRINCIPAL_BATCH):
            found += client.query(ROLE_ASSIGNMENTS.format(principals=kql_list(principals[start:start + PRINCIPAL_BATCH])),
                                  subscriptions=subscriptions)
    except ArmError as error:
        graph.warnings.append(f"Role assignments not read, so who can reach what isn't drawn: {str(error)[:200]}")
        return
    names = user_access.role_names(client, {r.get("roleGuid") for r in found})
    if add_targets:
        missing = {ids.top_level(ids.normalise(r.get("scope"))) for r in found
                   if owners.get(r.get("principalId")) and not scope_kind(ids.normalise(r.get("scope")))}
        for row in _fetch(client, missing - set(graph.nodes)).values():
            graph.add(_node(row, hop=1, direction="outbound"))
    roles, wide = {}, []
    for r in found:
        source, target = owners.get(r.get("principalId")), ids.normalise(r.get("scope"))
        target = target if scope_kind(target) else ids.top_level(target)
        role = names.get(r.get("roleGuid"), "role")
        if source and target in graph.nodes and source != target:
            roles.setdefault((source, target), set()).add(role)
        elif source and scope_kind(target):
            wide.append((source, role, target))
    for (source, target), held in sorted(roles.items()):
        graph.link(source, target, ", ".join(sorted(held)), kind="role")
    sub_names = subscription_names(client, {t.split("/")[2] for _, _, t in wide if scope_kind(t) == "subscription"})
    for source, role, target in sorted(set(wide)):
        kind = scope_kind(target)
        name = sub_names.get(target.split("/")[2], target.split("/")[2]) if kind == "subscription" else target.split("/")[-1]
        graph.nodes[source].roles.append({"role": role, "scope": target, "scope_kind": kind, "scope_name": name})


# Roles held on the resources in the picture by service principals, one query per batch of resource groups.
APP_ROLES = ("authorizationresources | where type =~ 'microsoft.authorization/roleassignments'"
             " | where tostring(properties.principalType) == 'ServicePrincipal'"
             " | extend scope = tolower(tostring(properties.scope)) | where {groups}"
             " | project principalId = tolower(tostring(properties.principalId)), scope,"
             " roleGuid = tolower(extract(@'([0-9a-fA-F-]{{36}})$', 1, tostring(properties.roleDefinitionId)))")
GROUP_BATCH = 40
APPS_SHOWN = 6  # more than this become one "N apps hold roles here" box


def _add_app_roles(client, graph, rows):
    """graph.apps: apps and managed identities from outside the picture with a role on a resource in it (identities
    of resources in it are drawn by _add_role_links). Past APPS_SHOWN they fold into one entry. A failed read is a
    warning; Microsoft Graph only names them, so without it they show by object ID."""
    inside = set(_principals(rows))
    groups = sorted({"/".join(n.id.split("/")[:5]) for n in graph.nodes.values()
                     if n.readable and n.id.count("/") >= 8 and n.resource_group})
    found = []
    try:
        for start in range(0, len(groups), GROUP_BATCH):
            clause = " or ".join(f"scope startswith {kql_string(g + '/providers/')}" for g in groups[start:start + GROUP_BATCH])
            found += client.query(APP_ROLES.format(groups=clause),
                                  subscriptions=sorted({g.split("/")[2] for g in groups[start:start + GROUP_BATCH]}))
    except ArmError as error:
        graph.warnings.append(f"Apps with roles on these resources weren't read: {str(error)[:200]}")
        return
    held = {}
    for r in found:
        target = ids.top_level(ids.normalise(r.get("scope")))
        if r.get("principalId") and r["principalId"] not in inside and target in graph.nodes:
            held.setdefault(r["principalId"], {}).setdefault(target, set()).add(r.get("roleGuid"))
    if not held:
        return
    names = user_access.role_names(client, {g for targets in held.values() for roles in targets.values() for g in roles})
    try:
        token_provider = getattr(client, "token_provider", None)
        sps = entra.service_principals(token_provider, set(held)) if token_provider else None
    except ArmError:
        sps = None
    if sps is not None:  # Graph answered: ones it doesn't have were deleted and give nobody access
        held = {p: t for p, t in held.items() if p in sps}
        if not held:
            return
    sps = sps or {}
    tenant = app_identities.tenant_of(getattr(client, "token_provider", None))
    apps = []
    for principal, targets in held.items():
        about = app_identities.describe(sps.get(principal), tenant, principal)
        apps.append({**about, "id": f"app:{principal}", "object_id": principal,
                     "targets": {t: sorted(names.get(g) or "role" for g in roles) for t, roles in sorted(targets.items())}})
    apps.sort(key=lambda a: (-len(a["targets"]), (a["name"] or a["object_id"]).lower()))
    if len(apps) > APPS_SHOWN:
        targets = {}
        for a in apps:
            for t in a["targets"]:
                targets.setdefault(t, set()).add(a["object_id"])
        apps = [{"id": "app:many", "name": f"{len(apps)} apps hold roles here", "kind": "many",
                 "kind_label": "Apps and managed identities", "count": len(apps), "resource_label": "",
                 "names": sorted(a["name"] or a["object_id"] for a in apps),
                 "targets": {t: [f"{len(who)} app{'s' if len(who) > 1 else ''}"] for t, who in sorted(targets.items())}}]
    graph.apps = apps


def scope_kind(scope):
    """"group", "subscription" or "management group" for a scope wider than one resource; "" otherwise."""
    parts = (scope or "").lower().strip("/").split("/")
    if len(parts) == 2 and parts[0] == "subscriptions":
        return "subscription"
    if len(parts) == 4 and parts[0] == "subscriptions" and parts[2] == "resourcegroups":
        return "group"
    if "managementgroups" in parts and parts[-2] == "managementgroups":
        return "management group"
    return ""


def subscription_names(client, subscription_ids):
    if not subscription_ids:
        return {}
    try:
        rows = client.query("resourcecontainers | where type =~ 'microsoft.resources/subscriptions'"
                            f" | where subscriptionId in ({kql_list(sorted(subscription_ids))}) | project subscriptionId, name",
                            subscriptions=sorted(subscription_ids))
    except ArmError:
        return {}
    return {r["subscriptionId"].lower(): r["name"] for r in rows if r.get("subscriptionId")}


def _expand(client, graph, frontier, hop, follow_leaves=False):
    referenced = {}
    for source_id in frontier:
        source = graph.nodes[source_id]
        if not source.readable or (source.hop > 0 and taxonomy.is_leaf(source.type) and not follow_leaves):
            continue
        for candidate in _referenced_ids(source.properties):
            referenced.setdefault(candidate, set()).add(source_id)

    resolved, rows = _resolve(client, set(referenced))
    added = []
    for candidate, sources in sorted(referenced.items()):
        target = resolved.get(candidate)
        if target is None:
            target = ids.top_level(candidate)
            if taxonomy.is_noise(ids.resource_type_of(target)):
                continue
            node = _unreadable(target, hop=hop, direction="outbound")
        elif target in graph.nodes:
            node = graph.nodes[target]
        else:
            row = rows[target]
            if taxonomy.is_noise(row.get("type")):
                continue
            node = _node(row, hop=hop, direction="outbound")
        is_new = node.id not in graph.nodes
        if not graph.add(node):
            continue
        if is_new:
            added.append(node.id)
        for source_id in sources:
            graph.link(source_id, node.id, _label(graph.nodes[source_id], node))

    for source_id in frontier:
        for row, label, kind in _extra_relations(client, graph.nodes[source_id]):
            node = _node(row, hop=hop, direction="outbound")
            is_new = node.id not in graph.nodes
            if graph.add(node):
                if is_new:
                    added.append(node.id)
                source, target = (node.id, source_id) if kind == OWNER else (source_id, node.id)
                graph.link(source, target, label, "" if kind == OWNER else kind)  # _dedupe drops a repeat
    return added


def _add_inbound(client, graph, root, options):
    """Resources whose properties mention the root, e.g. a private endpoint or an App Gateway."""
    scope = [root.subscription_id] if options.inbound_scope == "subscription" else None
    try:
        rows = client.query(
            f"Resources | where tostring(properties) contains {json.dumps(root.id)}"
            f" or tolower(id) startswith {json.dumps(root.id + '/')}"
            f" | where tolower(type) !in ({kql_list(taxonomy.NOISE_TYPES)})"
            f" | project {RESOURCE_COLUMNS} | take {options.inbound_limit + 1}",
            subscriptions=scope,
        )
    except ArmError as error:
        graph.warnings.append(f"Couldn't search for resources pointing at it: {error}")
        return

    matched = 0
    for row in rows:
        row_id = ids.normalise(row.get("id"))
        if row_id == root.id or matched >= options.inbound_limit or taxonomy.is_noise(row.get("type")):
            continue
        # `contains` is a substring match, so ".../app" also matches ".../app-2".
        refs = {ids.normalise(candidate) for candidate in _referenced_ids(row)}
        if not any(ref == root.id or ref.startswith(root.id + "/") for ref in refs):
            continue
        node = _node(row, hop=1, direction="inbound")
        if graph.add(node):
            matched += 1
            graph.link(node.id, root.id, _label(node, root))
    if len(rows) > options.inbound_limit:
        graph.warnings.append(
            f"More than {options.inbound_limit} resources point at the selected "
            f"one; only the first {options.inbound_limit} are shown."
        )


OWNER = "owner"  # an _extra_relations kind: the row owns the node, so the link is drawn from the row


def _extra_relations(client, node):
    """Links that aren't a resource ID in properties, as (row, label, kind); kind "part" means the row is part of
    the node (an AKS cluster's load balancer), so the graph can fold it in; OWNER, that the row owns the node (a
    node pool's cluster). Add new type rules here."""
    if not node.readable:
        return []
    if node.type == "microsoft.compute/virtualmachinescalesets":  # an AKS node pool: its cluster names this group
        group = node.id.split("/")[4] if node.id.count("/") >= 4 else ""
        try:
            rows = client.query(
                "Resources | where type =~ 'microsoft.containerservice/managedclusters'"
                f" | where tostring(properties.nodeResourceGroup) =~ {json.dumps(group)}"
                f" | project {RESOURCE_COLUMNS}",
                subscriptions=[node.subscription_id],
            ) if group else []
        except ArmError:
            return []
        return [(row, "node pool", OWNER) for row in rows]
    if node.type == "microsoft.containerservice/managedclusters":
        node_rg = (node.properties.get("properties") or {}).get("nodeResourceGroup")
        if not node_rg:
            return []
        try:
            rows = client.query(
                f"Resources | where resourceGroup =~ {json.dumps(node_rg)}"
                " | where tolower(type) in ('microsoft.compute/virtualmachinescalesets',"
                " 'microsoft.network/loadbalancers')"
                f" | project {RESOURCE_COLUMNS}",
                subscriptions=[node.subscription_id],
            )
        except ArmError:
            return []
        labels = {"microsoft.compute/virtualmachinescalesets": "node pool",
                  "microsoft.network/loadbalancers": "load balancer"}
        # Node pools are drawn (a scale set is where nodes run); a load balancer folds into the cluster.
        return [(row, labels.get(row.get("type"), "uses"), "" if row.get("type", "").lower().endswith("scalesets") else "part")
                for row in rows]
    return []


# ------------------------------------------------------------------ fetching


def _fetch(client, resource_ids):
    """Full rows (with properties) from Resource Graph, keyed by normalised ID."""
    wanted = sorted({ids.normalise(rid) for rid in resource_ids})
    rows = {}
    for start in range(0, len(wanted), FETCH_BATCH):
        batch = wanted[start:start + FETCH_BATCH]
        try:
            result = client.query(
                f"Resources | where tolower(id) in ({kql_list(batch)})"
                f" | project {RESOURCE_COLUMNS}"
            )
        except AccessDenied:
            continue
        for row in result:
            rows[ids.normalise(row.get("id"))] = row
    return rows


def _resolve(client, candidates):
    """Map each referenced ID to the deepest resource Resource Graph knows, so a
    subnet reference lands on its VNet. None means it couldn't be read at all."""
    pending = {candidate: ids.normalise(candidate) for candidate in candidates}
    resolved, rows = {}, {}
    while pending:
        rows.update(_fetch(client, set(pending.values()) - set(rows)))
        next_pending = {}
        for original, current in pending.items():
            if current in rows:
                resolved[original] = current
                continue
            parent = ids.parent_of(current)
            if parent:
                next_pending[original] = parent
            else:
                resolved[original] = None
        pending = next_pending
    return resolved, rows


def _walk(value, found):
    """IDs hide in values and in dict keys (how user-assigned identities are encoded)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                found.update(ids.RESOURCE_ID_PATTERN.findall(key))
            _walk(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk(item, found)
    elif isinstance(value, str):
        found.update(ids.RESOURCE_ID_PATTERN.findall(value))


def _referenced_ids(row):
    found = set()
    for key in ("properties", "identity", "managedBy"):
        _walk(row.get(key), found)
    own = ids.normalise(row.get("id"))
    parent = ids.parent_of(own)  # a nested resource (SQL database, Service Bus queue) is linked to its parent by its ID
    return {ids.normalise(candidate) for candidate in found | ({parent} if parent else set())} - {own}


# --------------------------------------------------------------------- nodes


def _group_name(row):
    """Resource Graph's resourceGroup is lower case; the ID keeps the group's name as Azure spells it (MC_…)."""
    listed, spelled = row.get("resourceGroup") or "", ids.resource_group_of(row.get("id"))
    return spelled if spelled.lower() == listed.lower() or not listed else listed


def _node(row, hop, direction):
    resource_id = ids.normalise(row.get("id"))
    resource_type = (row.get("type") or ids.resource_type_of(resource_id)).lower()
    return Node(
        id=resource_id,
        name=row.get("name") or ids.name_of(resource_id),
        type=resource_type,
        display_type=taxonomy.display_name(resource_type, row.get("kind")),
        hop=hop,
        direction=direction,
        kind=row.get("kind") or "",
        location=row.get("location") or "",
        subscription_id=(row.get("subscriptionId") or ids.subscription_of(resource_id)).lower(),
        resource_group=_group_name(row),
        properties=row,
    )


def _unreadable(resource_id, hop, direction):
    resource_type = ids.resource_type_of(resource_id)
    return Node(
        id=resource_id,
        name=ids.name_of(resource_id),
        type=resource_type,
        display_type=taxonomy.display_name(resource_type),
        hop=hop,
        direction=direction,
        subscription_id=ids.subscription_of(resource_id),
        resource_group=ids.resource_group_of(resource_id),
        readable=False,
        status=UNKNOWN,
    )


def _label(source, target):
    source_type, target_type = source.type, target.type
    if source.id.startswith(target.id + "/"):
        return "part of"
    if source_type == "microsoft.web/sites" and target_type == "microsoft.web/serverfarms":
        return "runs on"
    if source_type == "microsoft.network/privateendpoints":
        return "private link to"
    if source_type == "microsoft.insights/autoscalesettings":
        return "scales"
    if "managedidentity" in target_type:
        return "authenticates as"
    if "keyvault" in target_type:
        return "uses vault"
    if "insights" in target_type or "operationalinsights" in target_type:
        return "sends telemetry to"
    if target_type == "microsoft.network/virtualnetworks":
        return "in network"
    if "microsoft.network/" in target_type:
        return "uses"
    return "references"


def _dedupe(graph):
    seen = set()
    kept = []
    for edge in graph.edges:
        key = (edge.source, edge.target, edge.kind)
        if key in seen:
            continue
        seen.add(key)
        kept.append(edge)
    graph.edges = kept
