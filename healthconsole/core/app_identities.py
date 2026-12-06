"""Service principals and managed identities that hold Azure roles: what kind each is, the resource a managed identity
belongs to, the role assignments that reach a scope, and the credential dates of app registrations. Shared by the access
audit, Details, the graph and Secrets. Read-only; a secret's value or hint is never read or kept (graph._credential)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import graph, inventory, scopes, taxonomy
from .arm import ArmError, Cancelled
from .explore import keyvault
from .user_access import role_names

ASSIGNMENTS_API = "2022-04-01"
PARALLEL = 8
KINDS = {"app": "App registration", "managed_identity_system": "Managed identity (system-assigned)",
         "managed_identity_user": "Managed identity (user-assigned)", "other_tenant": "Another tenant's app",
         "agent": "AI agent", "unknown": "Service principal"}
# Roles this wide on a subscription or management group are the ones worth a second look for an app.
BROAD_LEVELS = ("manage_access", "change_all")
PORTAL_APP = "https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade/~/Credentials/appId/{app_id}"


def kind(sp, tenant_id):
    """A key of KINDS for a graph.service_principals entry (None: not found in Microsoft Graph)."""
    if not sp:
        return "unknown"
    if sp["type"] == "ManagedIdentity":
        return "managed_identity_user" if sp["user_assigned"] else "managed_identity_system"
    if sp["type"] == "Application":
        return "app" if sp["owner_tenant"] and sp["owner_tenant"] == (tenant_id or "").lower() else "other_tenant"
    if sp["type"] == "ServiceIdentity":  # an Entra agent identity: Copilot Studio, AI Foundry, Security Copilot
        return "agent"
    return "unknown"


def resource_label(resource_id):
    """"Virtual Machine vm-1" for the resource a managed identity belongs to (a policy assignment on a management
    group too: its ID starts with /providers/)."""
    if not resource_id:
        return ""
    parts = resource_id.rstrip("/").split("/providers/")[-1].split("/")
    if len(parts) < 3:
        return resource_id.rstrip("/").split("/")[-1]
    return f"{taxonomy.display_name('/'.join(parts[:2]).lower())} {parts[2]}"


def describe(sp, tenant_id, object_id=""):
    """{id, name, kind, kind_label, app_id, resource_id, resource_label, enabled} for the UI and exports."""
    sp = sp or {}
    key = kind(sp or None, tenant_id)
    return {"id": sp.get("id") or object_id, "name": sp.get("name") or "", "kind": key, "kind_label": KINDS[key],
            "app_id": sp.get("app_id") or "", "resource_id": sp.get("resource_id") or "",
            "resource_label": resource_label(sp.get("resource_id")), "enabled": sp.get("enabled", True)}


def tenant_of(token_provider):
    return getattr(getattr(token_provider, "identity", None), "tenant_id", "") or ""


def assignments(client, scope):
    """Every role assignment Azure lists for `scope`: at it, inherited from above (management groups too, which
    Resource Graph doesn't hold) and, for a subscription or group, below it."""
    rows = client.get_paged(f"{scope.rstrip('/')}/providers/Microsoft.Authorization/roleAssignments", ASSIGNMENTS_API)
    out = []
    for item in rows:
        props = item.get("properties") or {}
        out.append({"principal_id": (props.get("principalId") or "").lower(), "principal_type": props.get("principalType") or "",
                    "role_id": (props.get("roleDefinitionId") or "").rsplit("/", 1)[-1].lower(),
                    "scope": (props.get("scope") or "/").rstrip("/") or "/"})
    return out


def holders(client, token_provider, resource_id, levels):
    """Details → "Who can act on it" (and a resource group's or subscription's page): the apps and managed identities
    with a role on it or above it and, for a resource group or subscription, on what's inside it (scope_kind
    "inside"); widest first, one that only reads has level "reads". {identities: [{...describe, level, deleted, roles: [{role, level,
    scope, scope_label, scope_kind}]}], readers: how many only read, notes}. `levels(client, role ids)` gives levels."""
    from .access_audit import LEVELS  # it imports this module
    empty = {"identities": [], "readers": 0, "notes": [], "target": scopes.kind(resource_id)}
    try:
        container = scopes.kind(resource_id) in ("resource group", "subscription")
        rows = [r for r in assignments(client, resource_id) if r["principal_type"] == "ServicePrincipal"
                and (covers(r["scope"], resource_id) or container and inside(r["scope"], resource_id))]
    except ArmError as error:
        return {**empty, "notes": [f"Its role assignments couldn't be read: {str(error).splitlines()[0][:200]}"]}
    if not rows:
        return empty
    notes, found = [], None
    try:
        if token_provider is None:
            raise ArmError("this session has no Azure CLI sign-in to read Microsoft Graph with")
        found = graph.service_principals(token_provider, {r["principal_id"] for r in rows})
    except ArmError as error:
        notes.append(f"Microsoft Graph couldn't name them: {str(error).splitlines()[0][:200]}")
    names, level_of = role_names(client, {r["role_id"] for r in rows}), levels(client, {r["role_id"] for r in rows})
    sub_names = inventory.scope_names(client)
    tenant, rank, out = tenant_of(token_provider), {key: i for i, key in enumerate(LEVELS)}, {}
    for r in rows:
        sp = (found or {}).get(r["principal_id"])
        entry = out.setdefault(r["principal_id"], {**describe(sp, tenant, r["principal_id"]), "roles": [],
                                                   "deleted": found is not None and not sp})
        entry["roles"].append({"role": names.get(r["role_id"]) or r["role_id"], "level": level_of.get(r["role_id"]) or "reads",
                               "scope": r["scope"], "scope_label": scopes.label(r["scope"], sub_names),
                               "scope_kind": _scope_kind(r["scope"], resource_id)})
    for entry in out.values():
        entry["roles"].sort(key=lambda r: rank[r["level"]])
        entry["level"] = entry["roles"][0]["level"]
    ordered = sorted(out.values(), key=lambda i: (i["deleted"], rank[i["level"]], (i["name"] or "").lower()))
    return {**empty, "identities": ordered, "readers": sum(1 for i in ordered if i["level"] == "reads" and not i["deleted"]),
            "notes": notes}


def _scope_kind(scope, target):
    """How a role's scope sits against the page's: "this resource" (or "this resource group"...), "inside", or its
    own kind (above it)."""
    if scope.lower().rstrip("/") == target.lower().rstrip("/"):
        kind_of = scopes.kind(target)
        return "this resource" if kind_of == "resource" else f"this {kind_of}"
    return "inside" if inside(scope, target) else scopes.kind(scope)


def inside(scope, container):
    """True when `scope` is below `container` (a resource in a resource group, a group in a subscription)."""
    return scope.lower().startswith(container.lower().rstrip("/") + "/")


def covers(scope, resource_id):
    """True when a role on `scope` reaches `resource_id` (the scope is the resource, above it, or a management group)."""
    scope, resource_id = scope.lower().rstrip("/") or "/", resource_id.lower().rstrip("/")
    return scope == "/" or scope.startswith("/providers/microsoft.management/") or resource_id == scope \
        or resource_id.startswith(scope + "/")


def _status(end, warn_days, critical_days, now):
    try:
        exp = int(datetime.fromisoformat(end.replace("Z", "+00:00")).timestamp()) if end else None
    except ValueError:
        exp = None
    return keyvault._item({"properties": {"attributes": {"enabled": True, "exp": exp}}}, warn_days, now, critical_days)


def app_registration_expiry(client, token_provider, subscriptions, warn_days, critical_days, group_keys=None, progress=None,
                            owned=True):
    """Secrets → App registrations: secret and certificate end dates of the app registrations whose service principals
    hold a role in the scope's subscriptions (inherited from management groups too) and, with `owned`, of those the
    signed-in user owns, wherever they're used. Rows shaped like a vault's, `source` "App registration", with
    `role_in_scope` and `owned`; names and dates only. (rows, errors)."""
    report = progress or (lambda message: None)
    report("App registrations: reading who holds roles")
    groups = {g.lower() for g in group_keys or ()}

    def one(sub):
        try:
            return sub, assignments(client, f"/subscriptions/{sub}"), None
        except Cancelled:
            raise
        except ArmError as error:
            return sub, [], str(error).splitlines()[0]
    principals, refused = {}, 0
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        for sub, rows, error in pool.map(one, subscriptions):
            refused += bool(error)
            for r in rows:
                if r["principal_type"] == "ServicePrincipal" and _in_groups(r["scope"], groups):
                    principals.setdefault(r["principal_id"], set()).add(sub.lower())
    errors = [f"App registrations: role assignments not readable in {refused} subscription(s)."] if refused else []
    registrations, subs_of, owned_apps = {}, {}, {}
    try:
        if principals:
            report(f"App registrations: naming {len(principals)} service principal(s)")
            found = graph.service_principals(token_provider, set(principals))
            tenant = tenant_of(token_provider)
            apps = {sp["app_id"]: sp for sp in found.values() if kind(sp, tenant) == "app" and sp["app_id"]}
            subs_of = {app_id: sorted(principals.get(sp["id"], ())) for app_id, sp in apps.items()}
            report(f"App registrations: reading the credential dates of {len(apps)} app(s)")
            registrations = graph.app_credentials(token_provider, set(apps))
            unreadable = len(apps) - len(registrations)
            if unreadable:
                errors.append(f"App registrations: {unreadable} app(s) in this tenant whose registration Microsoft Graph "
                              "didn't show (deleted, or hidden from your sign-in).")
        if owned:
            report("App registrations: reading the ones you own")
            owned_apps = graph.owned_apps(token_provider)
    except ArmError as error:
        return [], errors + [f"App registrations: Microsoft Graph didn't answer: {str(error).splitlines()[0][:200]}"]
    held = {app_id: {"subscriptions": subs, "level": ""} for app_id, subs in subs_of.items() if subs and app_id in registrations}
    return credential_rows({**owned_apps, **registrations}, warn_days, critical_days, held, set(owned_apps)), errors


def credential_rows(registrations, warn_days, critical_days, held=None, owned_apps=()):
    """One Secrets row per secret or certificate of `registrations` ({app id: graph._application}), shaped like a
    vault's: `source` "App registration"; `held` {app id: {subscriptions: where it holds roles, level: its widest
    ("" unknown)}}, as app_roles.held_by_app gives it."""
    now, rows, held = datetime.now(timezone.utc), [], held or {}
    for app_id, reg in registrations.items():
        roles = held.get(app_id) or {"subscriptions": [], "level": ""}
        subs = roles["subscriptions"]
        for label, creds in (("secret", reg["secrets"]), ("certificate", reg["certificates"])):
            for cred in creds:
                item = _status(cred["end"], warn_days, critical_days, now)
                rows.append({**item, "source": "App registration", "vault": reg["name"], "vault_id": "", "app_id": app_id,
                             "portal": PORTAL_APP.format(app_id=app_id), "resource_group": "",
                             "subscription_id": subs[0] if subs else "", "subscriptions": len(subs),
                             "role_level": roles["level"], "role_in_scope": app_id in held, "owned": app_id in owned_apps,
                             "kind": label, "name": cred["name"] or "(no description)"})
    return rows


def tenant_app_expiry(token_provider, warn_days, critical_days, held=None, progress=None):
    """Secrets → App registrations → all in the tenant: every app registration's secret and certificate dates
    (names and dates only), tagged with `held` (app_roles.held_by_app: its roles anywhere) and the ones you own."""
    report = progress or (lambda message: None)
    report("Reading every app registration in the tenant")
    try:
        registrations = graph.all_apps(token_provider, lambda count: report(f"App registrations: {count:,} read"))
    except ArmError as error:
        return [], [f"App registrations: Microsoft Graph didn't answer: {str(error).splitlines()[0][:200]}"]
    errors = []
    try:
        owned_apps = graph.owned_apps(token_provider)
    except ArmError as error:
        owned_apps = {}
        errors.append(f"The app registrations you own couldn't be read: {str(error).splitlines()[0][:200]}")
    return credential_rows(registrations, warn_days, critical_days, held, set(owned_apps)), errors


def _in_groups(scope, groups):
    """With the scope narrowed to resource groups ("sub/rg"): roles on those groups (or inside them) and above them."""
    if not groups:
        return True
    parts = scope.lower().split("/")
    if len(parts) < 5 or parts[1] != "subscriptions" or parts[3] != "resourcegroups":
        return True
    return f"{parts[2]}/{parts[4]}" in groups


def app_access(client, token_provider, sp, snapshot):
    """Access → Check someone's access for an app or managed identity (`sp` from graph.search_service_principals):
    its groups and every Azure role it holds in the tenant, directly or through a group, from `snapshot`
    (app_roles), each with the access audit's level (empty: it only reads)."""
    from .access_audit import LEVEL_LABELS  # it imports this module
    from . import app_roles
    notes = []
    try:
        groups = graph.app_groups(token_provider, sp["id"])
    except ArmError as error:
        groups = []
        notes.append(f"Its groups couldn't be read: {str(error).splitlines()[0][:200]}")
    sub_names = inventory.scope_names(client)
    active = sorted(app_roles.roles_of(snapshot, sp["id"], groups, sub_names),
                    key=lambda r: (r["scope"].count("/"), r["scope_label"].lower(), r["role"].lower()))
    granting = {}
    for row in active:
        if row["via"]:
            granting[row["via"]] = granting.get(row["via"], 0) + 1
    if snapshot["refused"]:
        notes.append(f"Roles in {len(snapshot['refused'])} subscription(s) weren't readable with your sign-in.")
    tenant = tenant_of(token_provider)
    return {"app": {**describe(sp, tenant), "portal": PORTAL_APP.format(app_id=sp["app_id"]) if kind(sp, tenant) == "app" else ""},
            "roles_at": snapshot["at"], "subscriptions": snapshot["subscriptions"], "done": True, "notes": notes,
            "active": active, "eligible": [], "groups": [{**g, "roles": granting.get(g["name"], 0)} for g in groups],
            "labels": LEVEL_LABELS}
