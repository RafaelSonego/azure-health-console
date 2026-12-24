"""The Azure roles a resource can act with: those of its system-assigned identity, of every user-assigned identity
attached to it (wherever that identity lives), and, for an AKS cluster, of its kubelet identity. A user-assigned
identity resource is its own identity. One Resource Graph query for the identities, one for their role assignments."""
import json
import re

from .. import discovery, graph, ids, taxonomy
from ..arm import ArmError
from ..model import WARNING
from .dependencies import role_assignments

USER_ASSIGNED = "microsoft.managedidentity/userassignedidentities"
KINDS = {"system": "System-assigned", "user": "User-assigned", "kubelet": "Kubelet (node pools)", "self": "This identity"}
# An application permission that changes data or access tenant-wide, by Microsoft's own naming of permissions.
WIDE = re.compile(r"ReadWrite|Manage|FullControl|FullAccess|^Mail\.Send$|^RoleManagement\.|^AppRoleAssignment\.", re.I)


def _identities(row):
    """[{kind, name, principal, id}] for the resource row (id, name, type, identity, properties)."""
    ident, props = row.get("identity") or {}, row.get("properties") or {}
    out = []
    if (row.get("type") or "").lower() == USER_ASSIGNED and props.get("principalId"):
        out.append({"kind": "self", "name": row.get("name") or "", "principal": props["principalId"], "id": row.get("id")})
    if ident.get("principalId"):
        out.append({"kind": "system", "name": row.get("name") or "", "principal": ident["principalId"], "id": None})
    for identity_id, value in sorted((ident.get("userAssignedIdentities") or {}).items()):
        if (value or {}).get("principalId"):
            out.append({"kind": "user", "name": identity_id.rstrip("/").split("/")[-1], "principal": value["principalId"],
                        "id": identity_id})
    kubelet = (props.get("identityProfile") or {}).get("kubeletidentity") or {}
    if kubelet.get("objectId"):
        out.append({"kind": "kubelet", "name": (kubelet.get("resourceId") or "").rstrip("/").split("/")[-1] or "kubelet",
                    "principal": kubelet["objectId"], "id": kubelet.get("resourceId")})
    return out


def identity_roles(client, resource_id):
    """{identities: [{kind, kind_label, name, id, roles}], roles: [{role, scope, scope_kind, scope_name, identity, kind}],
    notes}. Searches every subscription this session can read; a role elsewhere isn't seen, and the notes say so."""
    try:
        rows = client.query(f"Resources | where tolower(id) == {json.dumps(ids.normalise(resource_id))}"
                            " | project id, name, type = tolower(type), identity, properties")
    except ArmError as error:
        return {"identities": [], "roles": [], "notes": [f"The resource couldn't be read: {str(error)[:200]}"]}
    if not rows:
        return {"identities": [], "roles": [], "notes": ["The resource couldn't be read."]}
    found = _identities(rows[0])
    if not found:
        return {"identities": [], "roles": [], "notes": []}
    by_principal = {i["principal"].lower(): i for i in found}
    notes = ["Searched every subscription you can read: a role in one you can't read isn't listed."]
    try:
        assigned = role_assignments(client, sorted({p for i in found for p in (i["principal"], i["principal"].lower())}), None)
    except ArmError as error:
        assigned, notes = [], [f"Its role assignments couldn't be read: {str(error)[:200]}"]
    subscriptions = discovery.subscription_names(
        client, {r["scope"].split("/")[2] for r in assigned if discovery.scope_kind(r["scope"]) == "subscription"})
    roles = []
    for r in assigned:
        identity = by_principal.get((r.get("principal") or "").lower())
        if not identity:
            continue
        scope, kind = r["scope"], discovery.scope_kind(r["scope"])
        if kind == "subscription":
            name = subscriptions.get(scope.split("/")[2], scope.split("/")[2])
        elif kind:
            name = scope.rstrip("/").split("/")[-1]
        else:
            parts = ids.top_level(scope).split("/")  # .../providers/<namespace>/<type>/<name>
            name = parts[-1]
            kind = taxonomy.display_name("/".join(parts[-3:-1])) if len(parts) >= 3 else "resource"
        roles.append({"role": r.get("role_name") or "role", "scope": scope, "scope_kind": kind, "scope_name": name,
                      "identity": identity["name"], "kind": identity["kind"]})
    roles.sort(key=lambda r: (r["identity"], r["role"], r["scope_name"]))
    out = [{**i, "kind_label": KINDS[i["kind"]], "roles": sum(1 for r in roles if r["identity"] == i["name"] and r["kind"] == i["kind"])}
           for i in found]
    permissions, more = api_permissions(getattr(client, "token_provider", None), found)
    return {"identities": [{k: v for k, v in i.items() if k != "principal"} for i in out], "roles": roles,
            "permissions": permissions, "notes": notes + more}


def api_permissions(token_provider, identities):
    """([{identity, api, permission, kind, everyone, status, setting}], notes): what each identity may do through
    Microsoft Graph and other APIs. An application permission that writes or manages tenant-wide is a yellow setting."""
    if token_provider is None:
        return [], []
    try:
        found = graph.api_permissions(token_provider, [i["principal"] for i in identities])
    except ArmError as error:
        return [], [f"Its permissions outside Azure couldn't be read: {str(error).splitlines()[0][:200]}"]
    rows = []
    for i in identities:
        for p in found.get(i["principal"].lower()) or []:
            wide = p["kind"] == "application" and bool(WIDE.search(p["permission"]))
            rows.append({**p, "identity": i["name"], "status": WARNING if wide else None, "setting": wide})
    return rows, []
