"""Service principals and managed identities that hold Azure roles: what kind each is, the resource a managed identity
belongs to, the role assignments that reach a scope, and the credential dates of app registrations. Shared by the access
audit, Details, the graph and Secrets. Read-only; a secret's value or hint is never read or kept (graph._credential)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import graph, inventory, scopes, taxonomy
from .clouds import ACTIVE
from .arm import ArmError, Cancelled
from .explore import keyvault
from .federated import credential_words
from .model import CRITICAL, WARNING
from .user_access import role_names

ASSIGNMENTS_API = "2022-04-01"
PARALLEL = 8
KINDS = {"app": "App registration", "managed_identity_system": "Managed identity (system-assigned)",
         "managed_identity_user": "Managed identity (user-assigned)", "other_tenant": "Another tenant's app",
         "agent": "AI agent", "unknown": "Service principal", "person": "Person", "guest": "Guest (another organization)",
         "group": "Group (its members get the role)", "other": "Other principal"}
# A role assignment's principalType → how Microsoft Graph names it (users_by_id, groups_by_id, service_principals).
LOOKUPS = {"User": "users_by_id", "Group": "groups_by_id", "ServicePrincipal": "service_principals"}
# Roles this wide on a subscription or management group are the ones worth a second look for an app.
BROAD_LEVELS = ("manage_access", "change_all")
PORTAL_APP = f"https://{ACTIVE['portal']}" + "/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade/~/Credentials/appId/{app_id}"
PORTAL_SSO = f"https://{ACTIVE['portal']}" + "/#view/Microsoft_AAD_IAM/ManagedAppMenuBlade/~/SignOn/objectId/{object_id}/appId/{app_id}"
OWNER_APPS = 200  # the most urgent apps whose owners are read: one Graph read each
APP_SOURCES = ("App registration", "Enterprise app")  # Secrets' App registrations list
OWNERS_SHOWN = 3
HOLDER_LOOKUPS = 50  # groups and apps in Who can act on it whose owners or federated credentials are read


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
    rtype = "/".join(parts[:2]).lower()  # a site's ID can't tell a web app from a function or logic app
    return f"{'App Service app' if rtype == 'microsoft.web/sites' else taxonomy.display_name(rtype)} {parts[2]}"


def describe(sp, tenant_id, object_id=""):
    """{id, name, kind, kind_label, app_id, resource_id, resource_label, enabled} for the UI and exports."""
    sp = sp or {}
    key = kind(sp or None, tenant_id)
    return {"id": sp.get("id") or object_id, "name": sp.get("name") or "", "kind": key, "kind_label": KINDS[key],
            "app_id": sp.get("app_id") or "", "resource_id": sp.get("resource_id") or "",
            "resource_label": resource_label(sp.get("resource_id")), "enabled": sp.get("enabled", True)}


def describe_principal(principal_type, found, tenant_id, object_id):
    """`describe` for any role holder: a person or guest (with their sign-in name), a group or a service principal."""
    if principal_type == "ServicePrincipal":
        return describe(found, tenant_id, object_id)
    found = found or {}
    key = ("guest" if found.get("guest") else "person") if principal_type == "User" else \
        "group" if principal_type == "Group" else "other"
    return {"id": found.get("id") or object_id, "name": found.get("name") or "", "kind": key, "kind_label": KINDS[key],
            "app_id": "", "upn": found.get("upn") or "", "resource_id": "", "resource_label": "",
            "enabled": found.get("enabled", True)}


def principal_names(token_provider, rows):
    """({principal type: {object id: what Graph has}} for the types it was asked about, notes)."""
    if token_provider is None:
        return {}, ["Microsoft Graph couldn't name them: this session has no Azure CLI sign-in to read Microsoft Graph with"]
    found, notes = {}, []
    for principal_type, lookup in LOOKUPS.items():
        wanted = {r["principal_id"] for r in rows if r["principal_type"] == principal_type}
        if not wanted:
            continue
        try:
            found[principal_type] = getattr(graph, lookup)(token_provider, wanted)
        except ArmError as error:
            notes.append(f"Microsoft Graph couldn't name them: {str(error).splitlines()[0][:200]}")
    return found, list(dict.fromkeys(notes))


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
    """Details → "Who can act on it" (and a resource group's or subscription's page): the people, groups, apps and
    managed identities with a role on a resource itself or inside it (`above` counts those holding one only higher up, which Security →
    Access audit lists); on a resource group or subscription, on it, above it or inside it (scope_kind "inside").
    Widest first, one that only reads has level "reads". {identities: [{...describe, level, deleted, roles: [{role,
    level, scope, scope_label, scope_kind}]}], readers: how many only read, above, notes}. `levels(client, role ids)`
    gives levels."""
    from .access_audit import LEVELS  # it imports this module
    empty = {"identities": [], "readers": 0, "above": 0, "notes": [], "target": scopes.kind(resource_id)}
    try:
        container = scopes.kind(resource_id) in ("resource group", "subscription")
        held = assignments(client, resource_id)
    except ArmError as error:
        return {**empty, "notes": [f"Its role assignments couldn't be read: {str(error).splitlines()[0][:200]}"]}
    here = lambda r: r["scope"].lower() == resource_id.lower().rstrip("/") or inside(r["scope"], resource_id)  # noqa: E731
    rows = [r for r in held if (covers(r["scope"], resource_id) if container else False) or here(r)]
    listed = {r["principal_id"] for r in rows}
    empty["above"] = len({r["principal_id"] for r in held if covers(r["scope"], resource_id) and r["principal_id"] not in listed})
    if not rows:
        return empty
    found, notes = principal_names(token_provider, rows)
    names, level_of = role_names(client, {r["role_id"] for r in rows}), levels(client, {r["role_id"] for r in rows})
    sub_names = inventory.scope_names(client)
    tenant, rank, out = tenant_of(token_provider), {key: i for i, key in enumerate(LEVELS)}, {}
    for r in rows:
        looked = found.get(r["principal_type"])  # None: not asked (another type) or Graph failed: never "deleted"
        obj = (looked or {}).get(r["principal_id"])
        entry = out.setdefault(r["principal_id"], {**describe_principal(r["principal_type"], obj, tenant, r["principal_id"]),
                                                   "roles": [], "deleted": looked is not None and not obj})
        entry["roles"].append({"role": names.get(r["role_id"]) or r["role_id"], "level": level_of.get(r["role_id"]) or "reads",
                               "scope": r["scope"], "scope_label": scopes.label(r["scope"], sub_names),
                               "scope_kind": _scope_kind(r["scope"], resource_id)})
    for entry in out.values():
        entry["roles"].sort(key=lambda r: rank[r["level"]])
        entry["level"] = entry["roles"][0]["level"]
    ordered = sorted(out.values(), key=lambda i: (i["deleted"], rank[i["level"]], (i["name"] or "").lower()))
    if token_provider is not None:
        notes += _owners_and_sign_ins(token_provider, [i for i in ordered if not i["deleted"]])
    return {**empty, "identities": ordered, "readers": sum(1 for i in ordered if i["level"] == "reads" and not i["deleted"]),
            "notes": notes}


def _owners_and_sign_ins(token_provider, identities):
    """Adds `owners` to groups (who can change their members) and `federated` to this tenant's apps (who signs in as
    them without a secret), for the HOLDER_LOOKUPS widest of each; notes when Graph didn't answer or some weren't read."""
    groups = [i for i in identities if i["kind"] == "group"][:HOLDER_LOOKUPS]
    apps = [i for i in identities if i["kind"] == "app" and i["app_id"]][:HOLDER_LOOKUPS]
    notes = []
    try:
        owners = graph.group_owners(token_provider, [g["id"] for g in groups])
        registrations = graph.app_credentials(token_provider, {a["app_id"] for a in apps})
        federated = graph.app_federated(token_provider, [r["id"] for r in registrations.values()])
    except ArmError as error:
        return [f"Group owners and apps' federated credentials couldn't be read: {str(error).splitlines()[0][:200]}"]
    for g in groups:
        if g["id"].lower() in owners:
            g["owners"] = owner_words(owners[g["id"].lower()])
    for a in apps:
        found = federated.get(((registrations.get(a["app_id"]) or {}).get("id") or "").lower())
        if found:
            a["federated"] = [credential_words(f["issuer"], f["subject"], []) for f in found]
    more = sum(1 for i in identities if i["kind"] == "group") > HOLDER_LOOKUPS or \
        sum(1 for i in identities if i["kind"] == "app") > HOLDER_LOOKUPS
    if more:
        notes.append(f"Owners and federated credentials are read for the {HOLDER_LOOKUPS} widest groups and apps.")
    return notes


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


def _status(end, warn_days, critical_days, now, enabled=True):
    try:
        exp = int(datetime.fromisoformat(end.replace("Z", "+00:00")).timestamp()) if end else None
    except ValueError:
        exp = None
    return keyvault._item({"properties": {"attributes": {"enabled": enabled, "exp": exp}}}, warn_days, now, critical_days)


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
    rows = credential_rows({**owned_apps, **registrations}, warn_days, critical_days, held, set(owned_apps))
    if owned:
        rows += _sso(token_provider, True, warn_days, critical_days, errors)
    return with_owners(token_provider, rows, errors, report), errors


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
                             "object_id": reg["id"],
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
    report("Reading enterprise apps that sign people in (single sign-on)")
    rows = credential_rows(registrations, warn_days, critical_days, held, set(owned_apps))
    rows += _sso(token_provider, False, warn_days, critical_days, errors)
    return with_owners(token_provider, rows, errors, report), errors


def _sso(token_provider, owned_only, warn_days, critical_days, errors):
    """Single sign-on certificate rows: the ones you own, or every one in the tenant (tagged when you own it)."""
    try:
        apps = graph.sso_apps(token_provider, owned_only=owned_only)
        mine = set(apps) if owned_only else set(graph.sso_apps(token_provider, owned_only=True))
    except ArmError as error:
        errors.append(f"Enterprise apps (single sign-on): Microsoft Graph didn't answer: {str(error).splitlines()[0][:200]}")
        return []
    return sso_rows(apps, warn_days, critical_days, mine)


def sso_rows(apps, warn_days, critical_days, owned=()):
    """One Secrets row per enterprise app signing people in with SAML: the certificate it signs with now (its expiry
    is when sign-in to that app stops). A turned-off app isn't coloured."""
    now, rows = datetime.now(timezone.utc), []
    for app in apps.values():
        cert = app["signing"]
        if not cert:
            continue
        item = _status(cert["end"], warn_days, critical_days, now, enabled=app["enabled"])
        if not app["enabled"]:
            item["note"] = "the app is turned off: nobody signs in with it"
        rows.append({**item, "source": "Enterprise app", "vault": app["name"], "vault_id": "", "app_id": app["app_id"],
                     "object_id": app["id"], "portal": PORTAL_SSO.format(object_id=app["id"], app_id=app["app_id"]),
                     "resource_group": "", "subscription_id": "", "subscriptions": 0, "role_level": "",
                     "role_in_scope": False, "owned": app["id"] in owned, "kind": "single sign-on certificate",
                     "name": cert["name"] or "(no description)"})
    return rows


def with_owners(token_provider, rows, errors, progress=None):
    """Adds `owners` (in words) to app registration rows that need action, the OWNER_APPS most urgent apps: who can
    rotate the secret. Nobody, or only disabled accounts, is said as such."""
    urgent = {}
    for r in rows:
        days = r.get("days_left")
        if r["source"] == "App registration" and r["status"] in (CRITICAL, WARNING) and (days is None or days >= -keyvault.LONG_EXPIRED_DAYS):
            urgent[r["object_id"]] = min(urgent.get(r["object_id"], days or 0), days or 0)
    if not urgent:
        return rows
    (progress or (lambda message: None))(f"App registrations: reading who owns {min(len(urgent), OWNER_APPS)} that need action")
    try:
        owners = graph.app_owners(token_provider, sorted(urgent, key=urgent.get)[:OWNER_APPS])
    except ArmError as error:
        errors.append(f"App registration owners couldn't be read: {str(error).splitlines()[0][:200]}")
        return rows
    for r in rows:
        if r.get("object_id") in owners:
            r["owners"] = owner_words(owners[r["object_id"]])
    return rows


def owner_words(owners):
    """"Ana Silva (ana@contoso.example), and 2 more", "nobody", or "only disabled accounts: …"."""
    live = [o for o in owners if o["enabled"]]
    names = [f"{o['name']} ({o['upn']})" if o.get("upn") and o["upn"] != o["name"] else o["name"] or o["id"] for o in live or owners]
    text = ", ".join(names[:OWNERS_SHOWN]) + (f", and {len(names) - OWNERS_SHOWN} more" if len(names) > OWNERS_SHOWN else "")
    if not owners:
        return "nobody"
    return text if live else f"only disabled accounts: {text}"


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
