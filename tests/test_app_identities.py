import json

import pytest

from healthconsole.core import app_identities, checks, diagram, discovery, graph, user_access
from healthconsole.core.arm import ArmError, WriteBlocked
from healthconsole.core.discovery import DiscoveryOptions
from tests.conftest import FakeClient, FakeTokens

SUB, SUB2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
RG = f"/subscriptions/{SUB}/resourcegroups/app-rg"
VAULT = f"{RG}/providers/microsoft.keyvault/vaults/kv"
SITE = f"{RG}/providers/microsoft.web/sites/shop"
MG = "/providers/Microsoft.Management/managementGroups/platform"
OWNER, READER, SECRETS = (f"dddddddd-0000-0000-0000-00000000000{i}" for i in range(1, 4))
ROLES = {OWNER: ("Owner", [{"actions": ["*"]}]), READER: ("Reader", [{"actions": ["*/read"]}]),
         SECRETS: ("Key Vault Secrets User", [{"dataActions": ["Microsoft.KeyVault/vaults/secrets/getSecret/action"]}])}
PIPE, VM_MI, GONE, READONLY, OTHER = (f"cccccccc-0000-0000-0000-00000000000{i}" for i in range(1, 6))
VM = f"/subscriptions/{SUB}/resourcegroups/vm-rg/providers/microsoft.compute/virtualmachines/vm-1"
SPS = {PIPE: {"id": PIPE, "app_id": "aaaaaaaa-0000-0000-0000-000000000001", "name": "deploy-pipeline", "type": "Application",
              "owner_tenant": "tenant-1", "resource_id": "", "user_assigned": False, "enabled": True},
       VM_MI: {"id": VM_MI, "app_id": "aaaaaaaa-0000-0000-0000-000000000002", "name": "vm-1", "type": "ManagedIdentity",
               "owner_tenant": "", "resource_id": VM, "user_assigned": False, "enabled": True},
       READONLY: {"id": READONLY, "app_id": "aaaaaaaa-0000-0000-0000-000000000003", "name": "dashboards", "type": "Application",
                  "owner_tenant": "tenant-1", "resource_id": "", "user_assigned": False, "enabled": True},
       OTHER: {"id": OTHER, "app_id": "aaaaaaaa-0000-0000-0000-000000000004", "name": "vendor-backup", "type": "Application",
               "owner_tenant": "f00d0000-0000-0000-0000-000000000000", "resource_id": "", "user_assigned": False, "enabled": True}}


ANA, GUEST, OPS, LEFT = (f"aaaaaaaa-0000-0000-0000-00000000001{i}" for i in range(4))
USERS = {ANA: {"id": ANA, "name": "Ana", "upn": "ana@contoso.example", "enabled": True, "guest": False},
         GUEST: {"id": GUEST, "name": "Vendor Vic", "upn": "vic_vendor.example#EXT#@contoso.example", "enabled": True,
                 "guest": True}}
GROUPS = {OPS: {"id": OPS, "name": "Ops"}}


def assignment(principal, role, scope, kind="ServicePrincipal"):
    return {"properties": {"principalId": principal, "principalType": kind, "scope": scope,
                           "roleDefinitionId": f"/providers/Microsoft.Authorization/roleDefinitions/{role}"}}


class Client(FakeClient):
    def __init__(self, assignments, refuse=()):
        super().__init__()
        self.assignments, self.refuse = assignments, set(refuse)

    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        if path.endswith("/providers/Microsoft.Authorization/roleAssignments"):
            scope = path[:-len("/providers/Microsoft.Authorization/roleAssignments")]
            if scope in self.refuse:
                raise ArmError("Azure returned 403", 403)
            return {"value": self.assignments.get(scope, [])}
        if path.endswith("roleDefinitions"):
            return {"value": [{"name": g, "properties": {"roleName": n, "permissions": p}} for g, (n, p) in ROLES.items()]}
        if path == "/subscriptions":
            return {"value": [{"subscriptionId": SUB, "displayName": "sub-a"}]}
        return None


@pytest.fixture(autouse=True)
def known(monkeypatch):
    user_access._built_in.clear()
    monkeypatch.setattr(graph, "service_principals", lambda provider, object_ids: {i: SPS[i] for i in object_ids if i in SPS})
    monkeypatch.setattr(graph, "owned_apps", lambda provider, refresh=False: {})
    monkeypatch.setattr(graph, "users_by_id", lambda provider, object_ids: {i: USERS[i] for i in object_ids if i in USERS})
    monkeypatch.setattr(graph, "groups_by_id", lambda provider, object_ids: {i: GROUPS[i] for i in object_ids if i in GROUPS})
    for name in ("group_owners", "app_owners", "app_federated", "app_credentials"):
        monkeypatch.setattr(graph, name, lambda provider, ids: {})
    monkeypatch.setattr(graph, "sso_apps", lambda provider, owned_only=False: {})


class Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class Session:
    """Microsoft Graph answering an `in (...)` filter the way it does, a secret's hint and a certificate's key included."""

    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append((url, params))
        wanted = set(params["$filter"].split("(", 1)[1].rstrip(")").replace("'", "").split(","))
        field = "appId" if url.endswith("/applications") else "id"
        return Response({"value": [r for r in self.rows if r[field] in wanted]})


def test_graph_reads_service_principals_and_apps_in_batches_and_never_keeps_a_secret_hint(monkeypatch):
    monkeypatch.undo()
    graph.forget()
    ids = [f"eeeeeeee-0000-0000-0000-{i:012d}" for i in range(20)]
    rows = [{"id": i, "appId": i, "displayName": f"app {n}", "servicePrincipalType": "Application",
             "appOwnerOrganizationId": "tenant-1", "alternativeNames": [],
             "passwordCredentials": [{"displayName": "ci", "endDateTime": "2027-01-01T00:00:00Z", "hint": "abc",
                                      "secretText": None, "keyId": "k"}],
             "keyCredentials": [{"displayName": "cert", "endDateTime": "2027-02-01T00:00:00Z", "key": "MIIB...", "usage": "Verify"}]}
            for n, i in enumerate(ids[:19])]  # the last one isn't in Graph any more
    session = Session(rows)
    found = graph.service_principals(FakeTokens(), ids, session)
    assert len(found) == 19 and len(session.calls) == 2  # 15 per request
    assert graph.service_principals(FakeTokens(), ids, session) == found and len(session.calls) == 2  # cached, missing too
    apps = graph.app_credentials(FakeTokens(), ids[:3], session)
    assert apps[ids[0]]["secrets"] == [{"name": "ci", "start": None, "end": "2027-01-01T00:00:00Z"}]
    assert apps[ids[0]]["certificates"][0]["name"] == "cert"
    assert "abc" not in json.dumps(apps) and "MIIB" not in json.dumps(apps) and "hint" not in json.dumps(apps)
    assert "abc" not in json.dumps(graph._cache._items, default=str)  # not kept in memory either
    graph.forget()


def test_service_principals_are_found_by_client_id_apart_from_object_ids(monkeypatch):
    monkeypatch.undo()
    graph.forget()

    class ByField(Session):
        def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
            self.calls.append((url, params))
            field, values = params["$filter"].split(" in (", 1)
            wanted = set(values.rstrip(")").replace("'", "").split(","))
            return Response({"value": [r for r in self.rows if r[field] in wanted]})
    same = "cccccccc-0000-0000-0000-000000000001"  # one app's client ID is another's object ID: kept apart
    rows = [{"id": "dddddddd-0000-0000-0000-000000000001", "appId": same, "displayName": "orders-api"},
            {"id": same, "appId": "eeeeeeee-0000-0000-0000-000000000009", "displayName": "other"}]
    session = ByField(rows)
    assert graph.service_principals_by_app(FakeTokens(), [same.upper()], session)[same]["name"] == "orders-api"
    assert graph.service_principals(FakeTokens(), [same], session)[same]["name"] == "other"
    assert session.calls[0][1]["$filter"].startswith("appId in") and len(session.calls) == 2
    graph.forget()


def test_users_and_groups_holding_roles_are_named_in_batches_by_reading_only(monkeypatch):
    monkeypatch.undo()
    graph.forget()

    class ByPath(Session):
        def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
            graph.check_graph_read(method, url)  # the guard every Graph read passes: never the tenant's group list
            self.calls.append((url, params))
            if "/groups/" in url:
                found = next((r for r in self.rows["groups"] if url.endswith(r["id"])), None)
                if found is None:
                    gone = Response({"error": {"code": "Request_ResourceNotFound", "message": "Resource does not exist."}})
                    gone.status_code = 404
                    return gone
                return Response(found)
            wanted = set(params["$filter"].split(" in (", 1)[1].rstrip(")").replace("'", "").split(","))
            return Response({"value": [r for r in self.rows["users"] if r["id"] in wanted]})
    person, team = "abababab-0000-0000-0000-000000000001", "cdcdcdcd-0000-0000-0000-000000000001"
    session = ByPath({"users": [{"id": person, "displayName": "Ana", "userPrincipalName": "x_y.example#EXT#@t.example",
                                 "userType": "Guest"}], "groups": [{"id": team, "displayName": "Ops"}]})
    assert graph.users_by_id(FakeTokens(), [person.upper()], session)[person]["guest"] is True
    deleted = "cdcdcdcd-0000-0000-0000-000000000009"
    assert graph.groups_by_id(FakeTokens(), [team.upper(), deleted], session) == {team: {"id": team, "name": "Ops"}}
    assert any(url.endswith(f"/v1.0/groups/{team}") for url, _ in session.calls)
    graph.forget()


def test_owned_apps_are_read_once_and_shaped_before_they_are_kept(monkeypatch):
    monkeypatch.undo()
    graph.forget()

    class Owned(Session):
        def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
            self.calls.append((url, params))
            return Response({"value": [{"id": "o1", "appId": "AAAAAAAA-0000-0000-0000-000000000001", "displayName": "mine",
                                        "passwordCredentials": [{"displayName": "s", "endDateTime": "2027-01-01T00:00:00Z",
                                                                 "hint": "xyz"}], "keyCredentials": []}]})
    session = Owned([])
    owned = graph.owned_apps(FakeTokens(), session)
    assert list(owned) == ["aaaaaaaa-0000-0000-0000-000000000001"] and owned["aaaaaaaa-0000-0000-0000-000000000001"]["name"] == "mine"
    assert session.calls[0][0].endswith("/v1.0/me/ownedObjects/microsoft.graph.application")
    graph.owned_apps(FakeTokens(), session)
    assert len(session.calls) == 1 and "xyz" not in json.dumps(graph._cache._items, default=str)
    graph.forget()


def test_graph_guard_allows_only_reading_service_principals_and_apps():
    graph.check_graph_read("GET", "https://graph.microsoft.com/v1.0/servicePrincipals")
    graph.check_graph_read("GET", "https://graph.microsoft.com/v1.0/me/ownedObjects/microsoft.graph.application")
    graph.check_graph_read("GET", "https://graph.microsoft.com/v1.0/applications")
    graph.check_graph_read("GET", f"https://graph.microsoft.com/v1.0/servicePrincipals/{PIPE}/transitiveMemberOf/microsoft.graph.group")
    for method, url in (("POST", "https://graph.microsoft.com/v1.0/applications"),
                        ("GET", f"https://graph.microsoft.com/v1.0/applications/{PIPE}/addPassword"),
                        ("GET", f"https://graph.microsoft.com/v1.0/servicePrincipals/{PIPE}/owners")):
        with pytest.raises(WriteBlocked):
            graph.check_graph_read(method, url)


def test_kinds_and_where_a_managed_identity_belongs():
    assert app_identities.kind(SPS[PIPE], "tenant-1") == "app"
    assert app_identities.kind(SPS[OTHER], "tenant-1") == "other_tenant"
    assert app_identities.kind({**SPS[VM_MI], "user_assigned": True}, "tenant-1") == "managed_identity_user"
    assert app_identities.kind(None, "tenant-1") == "unknown"
    agent = {**SPS[OTHER], "type": "ServiceIdentity", "owner_tenant": ""}  # Graph's @odata.type is agentIdentity
    assert app_identities.describe(agent, "tenant-1")["kind_label"] == "AI agent"
    assert app_identities.kind({**agent, "type": "SocialIdp"}, "tenant-1") == "unknown"
    about = app_identities.describe(SPS[VM_MI], "tenant-1")
    assert (about["kind_label"], about["resource_label"]) == ("Managed identity (system-assigned)", "Virtual Machine vm-1")
    policy = "/providers/Microsoft.Management/managementGroups/mg/providers/Microsoft.Authorization/policyAssignments/diag"
    assert app_identities.resource_label(policy) == "Policy Assignment diag"
    assert app_identities.resource_label(f"{RG}/providers/Microsoft.Sql/servers/s1/databases/d1") == "SQL Server s1"
    defender = f"/subscriptions/{SUB}/providers/Microsoft.Security/pricings/StorageAccounts/securityOperators/Operator"
    assert app_identities.resource_label(defender) == "Defender plan StorageAccounts"  # one per subscription and plan
    assert app_identities.covers(MG, VAULT) and app_identities.covers(RG, VAULT) and app_identities.covers(VAULT, VAULT)
    assert not app_identities.covers(SITE, VAULT) and not app_identities.covers(f"{RG}2", VAULT)


def levels(client, roles):
    from healthconsole.core import access_audit
    return access_audit.role_levels(client, roles)


def test_who_can_act_on_a_resource_lists_only_roles_on_it_and_counts_the_ones_above():
    child = f"{VAULT}/secrets/db-password"
    client = Client({VAULT: [assignment(VM_MI, SECRETS, VAULT), assignment(PIPE, OWNER, MG), assignment(PIPE, READER, RG),
                             assignment(READONLY, READER, child), assignment(GONE, OWNER, VAULT),
                             assignment(OTHER, OWNER, SITE),  # Azure lists below a scope too: not this resource
                             assignment(OTHER, OWNER, f"/subscriptions/{SUB}"),
                             assignment(ANA, OWNER, VAULT, kind="User"), assignment(OPS, READER, VAULT, kind="Group"),
                             assignment(GUEST, SECRETS, VAULT, kind="User"), assignment(LEFT, READER, VAULT, kind="User"),
                             assignment(OPS, OWNER, RG, kind="Group")]})
    held = app_identities.holders(client, FakeTokens(), VAULT, levels)
    by_name = {i["name"] or i["id"]: i for i in held["identities"]}
    # people, groups and apps together, widest first, readers then deleted last (a deleted user as a deleted app)
    assert list(by_name) == ["Ana", "Vendor Vic", "vm-1", "dashboards", "Ops", GONE, LEFT]
    assert by_name["Ana"]["kind_label"] == "Person" and by_name["Ana"]["upn"] == "ana@contoso.example"
    assert by_name["Vendor Vic"]["kind"] == "guest" and by_name["Ops"]["kind_label"].startswith("Group")
    assert by_name[LEFT]["deleted"] and not by_name["Ops"]["deleted"]
    assert held["above"] == 2  # deploy-pipeline (management group, group) and the subscription's Owner: the audit's
    assert by_name["dashboards"]["roles"][0]["scope_kind"] == "inside" and by_name["dashboards"]["level"] == "reads"
    assert by_name["vm-1"]["roles"][0]["scope_kind"] == "this resource" and by_name["vm-1"]["level"] == "credentials"
    assert by_name["vm-1"]["resource_label"] == "Virtual Machine vm-1" and by_name[GONE]["deleted"]
    assert held["readers"] == 2 and held["notes"] == []  # the page folds the deleted ones into their own line
    refused = app_identities.holders(Client({}, refuse={VAULT}), FakeTokens(), VAULT, levels)
    assert refused["identities"] == [] and "couldn't be read" in refused["notes"][0]
    unnamed = app_identities.holders(client, None, VAULT, levels)  # no Graph sign-in: listed by ID, nothing called deleted
    assert len(unnamed["identities"]) == 7 and not any(i["deleted"] for i in unnamed["identities"])
    assert "no Azure CLI sign-in" in unnamed["notes"][0]
    only_above = app_identities.holders(Client({VAULT: [assignment(PIPE, OWNER, RG)]}), FakeTokens(), VAULT, levels)
    assert only_above["identities"] == [] and only_above["above"] == 1


def test_who_can_act_on_a_resource_group_includes_roles_on_what_is_inside_it():
    group = Client({RG: [assignment(VM_MI, SECRETS, VAULT), assignment(PIPE, OWNER, RG), assignment(READONLY, OWNER, f"{RG}2")]})
    held = app_identities.holders(group, FakeTokens(), RG, levels)
    kinds = {i["name"]: i["roles"][0]["scope_kind"] for i in held["identities"]}
    assert kinds == {"deploy-pipeline": "this resource group", "vm-1": "inside"} and held["target"] == "resource group"
    above = app_identities.holders(Client({RG: [assignment(PIPE, OWNER, MG)]}), FakeTokens(), RG, levels)
    assert [i["name"] for i in above["identities"]] == ["deploy-pipeline"] and above["above"] == 0  # a group keeps it all


def test_app_registration_expiry_covers_apps_with_a_role_in_scope(monkeypatch):
    soon = __import__("datetime").datetime.now(__import__("datetime").timezone.utc) + __import__("datetime").timedelta(days=3)
    monkeypatch.setattr(graph, "app_credentials", lambda provider, app_ids: {k: v for k, v in {
        SPS[PIPE]["app_id"]: {"id": "o1", "app_id": SPS[PIPE]["app_id"], "name": "deploy-pipeline",
                              "secrets": [{"name": "ci", "start": None, "end": soon.isoformat()}],
                              "certificates": [{"name": "", "start": None, "end": "2020-01-01T00:00:00Z"}]}}.items() if k in app_ids})
    client = Client({f"/subscriptions/{SUB}": [assignment(PIPE, OWNER, MG), assignment(VM_MI, OWNER, RG),
                                               assignment(OTHER, OWNER, f"/subscriptions/{SUB}"),
                                               assignment(READONLY, OWNER, f"/subscriptions/{SUB}/resourcegroups/other-rg")]},
                    refuse={f"/subscriptions/{SUB2}"})
    rows, errors = app_identities.app_registration_expiry(client, FakeTokens(), [SUB, SUB2], 30, 7)
    assert {(r["vault"], r["kind"], r["status"]) for r in rows} == {("deploy-pipeline", "secret", "critical"),
                                                                   ("deploy-pipeline", "certificate", "critical")}
    assert all(r["source"] == "App registration" and r["portal"].endswith(SPS[PIPE]["app_id"]) for r in rows)
    assert {r["name"] for r in rows} == {"ci", "(no description)"}
    assert any("1 subscription" in e for e in errors) and any("1 app(s)" in e for e in errors)  # dashboards: no registration shown
    owned = {"bbbbbbbb-0000-0000-0000-000000000001": {"id": "o9", "app_id": "bbbbbbbb-0000-0000-0000-000000000001",
                                                      "name": "apim-audience", "certificates": [],
                                                      "secrets": [{"name": "apim", "start": None, "end": soon.isoformat()}]},
             SPS[PIPE]["app_id"]: {"id": "o1", "app_id": SPS[PIPE]["app_id"], "name": "deploy-pipeline", "secrets": [], "certificates": []}}
    monkeypatch.setattr(graph, "owned_apps", lambda provider, refresh=False: owned)
    mine, _ = app_identities.app_registration_expiry(client, FakeTokens(), [SUB], 30, 7)
    flags = {(r["vault"], r["name"]): (r["role_in_scope"], r["owned"], r["subscriptions"]) for r in mine}
    assert flags[("apim-audience", "apim")] == (False, True, 0)  # owned, no Azure role anywhere in scope
    assert flags[("deploy-pipeline", "ci")] == (True, True, 1)  # both: the role read's credentials win
    assert len(app_identities.app_registration_expiry(client, FakeTokens(), [SUB], 30, 7, owned=False)[0]) == 2
    narrowed, _ = app_identities.app_registration_expiry(client, FakeTokens(), [SUB], 30, 7, group_keys=[f"{SUB}/app-rg"])
    assert {r["vault"] for r in narrowed if r["role_in_scope"]} == {"deploy-pipeline"}  # a management group role still applies
    result = checks.add_rows({"rows": [], "errors": []}, rows)
    assert result["counts"]["critical"] == 2 and result["counts"]["expired"] == 1


GRAPH_RG = f"/subscriptions/{SUB}/resourceGroups/app-rg"


def resource(rid, rtype, **extra):
    return {"id": rid, "name": rid.rsplit("/", 1)[-1], "type": rtype, "resourceGroup": "app-rg", "subscriptionId": SUB,
            "properties": {}, **extra}


def test_a_group_graph_shows_apps_from_outside_with_roles_on_its_resources(monkeypatch):
    site = resource(SITE, "microsoft.web/sites", identity={"principalId": "own-identity"})
    vault = resource(VAULT, "microsoft.keyvault/vaults")
    app_roles = [{"principalId": PIPE, "scope": VAULT, "roleGuid": SECRETS},
                 {"principalId": GONE, "scope": VAULT, "roleGuid": SECRETS},  # deleted: gives nobody access, not drawn
                 {"principalId": PIPE, "scope": f"{SITE}/slots/staging", "roleGuid": OWNER},
                 {"principalId": "own-identity", "scope": VAULT, "roleGuid": SECRETS}]  # the site's own: drawn already
    client = FakeClient([site, vault], query_handlers=[("principalType) == 'ServicePrincipal'", lambda kql: app_roles),
                                                       ("roleassignments", lambda kql: []),
                                                       ("resourceGroup =~", lambda kql: [site, vault])])
    client.get = Client({}).get
    client.token_provider = FakeTokens()
    found = discovery.discover_group(client, SUB, "app-rg", DiscoveryOptions())
    assert [(a["name"], a["kind"]) for a in found.apps] == [("deploy-pipeline", "app")]
    assert found.apps[0]["targets"] == {SITE.lower(): ["Owner"], VAULT.lower(): ["Key Vault Secrets User"]}
    many = [{"principalId": f"ffffffff-0000-0000-0000-{i:012d}", "scope": VAULT, "roleGuid": SECRETS} for i in range(7)]
    monkeypatch.setattr(graph, "service_principals", lambda provider, object_ids: {i: {**SPS[PIPE], "id": i} for i in object_ids})
    client.query_handlers[0] = ("principalType) == 'ServicePrincipal'", lambda kql: many)
    folded = discovery.discover_group(client, SUB, "app-rg", DiscoveryOptions())
    assert [a["name"] for a in folded.apps] == ["7 apps hold roles here"] and folded.apps[0]["targets"] == {VAULT.lower(): ["7 apps"]}


def test_the_diagram_draws_apps_outside_the_picture_and_their_arrows():
    node = {"id": VAULT, "name": "kv", "type": "microsoft.keyvault/vaults", "display_type": "Key Vault", "status": "healthy",
            "signals": [], "roles": []}
    snap = {"root_id": "", "nodes": [node], "edges": [],
            "apps": [{"id": f"app:{PIPE}", "name": "deploy-pipeline", "kind_label": "App registration", "resource_label": "",
                      "targets": {VAULT: ["Key Vault Secrets User"], SITE: ["Owner"]}}]}
    svg = diagram.render_svg(snap, title="t")
    assert 'data-goto-audit="apps"' in svg and "APPS OUTSIDE THE PICTURE" in svg
    assert f'data-source="app:{PIPE}" data-target="{VAULT}"' in svg and SITE not in svg  # nothing drawn to point at
    assert "data-goto-audit" not in diagram.render_svg({**snap, "apps": [{**snap["apps"][0], "targets": {SITE: ["Owner"]}}]})


def _web(client, tmp_path):
    from flask import Flask

    from healthconsole.core import config
    from healthconsole.web import create_blueprint
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, {**config.load("/nonexistent"), "cache_dir": str(tmp_path)},
                                            authorize=lambda: None))
    return app.test_client()


def test_details_role_holders_route_and_secrets_scan_include_apps(monkeypatch, tmp_path):
    import time
    client = Client({VAULT: [assignment(PIPE, OWNER, VAULT), assignment(READONLY, OWNER, RG)],
                     f"/subscriptions/{SUB}": [assignment(PIPE, OWNER, RG)]})
    client.token_provider = FakeTokens()
    monkeypatch.setattr(graph, "app_credentials", lambda provider, app_ids: {SPS[PIPE]["app_id"]: {
        "id": "o1", "app_id": SPS[PIPE]["app_id"], "name": "deploy-pipeline", "certificates": [],
        "secrets": [{"name": "ci", "start": None, "end": "2020-01-01T00:00:00Z"}]}})
    http = _web(client, tmp_path)
    held = http.get(f"/api/explore/role-holders?id={VAULT}").get_json()
    assert held["identities"][0]["name"] == "deploy-pipeline" and held["labels"]["manage_access"] == "Manages access"
    assert len(held["identities"]) == 1 and held["above"] == 1
    job_id = http.post("/api/secrets", json={"subscriptions": [SUB]}).get_json()["job_id"]
    for _ in range(100):
        job = http.get(f"/api/checks/{job_id}").get_json()
        if job["status"] != "running":
            break
        time.sleep(0.02)
    result = job["result"]
    assert result["app_registrations"] == 1 and result["counts"]["expired"] == 1
    assert [r["vault"] for r in result["rows"] if r["source"] == "App registration"] == ["deploy-pipeline"]
    md = http.get(f"/api/secrets/{job_id}/export?format=md&include_old=1&view=apps").get_data(as_text=True)
    assert "deploy-pipeline" in md and "1 app registration(s)" in md and "| App |" in md
    assert http.get(f"/api/secrets/{job_id}/export?format=pdf&include_old=1&view=apps").status_code == 200
    assert "deploy-pipeline" not in http.get(f"/api/secrets/{job_id}/export?format=md&include_old=1&view=apps&which=owned").get_data(as_text=True)
    vaults = http.get(f"/api/secrets/{job_id}/export?format=md&include_old=1").get_data(as_text=True)
    assert "deploy-pipeline" not in vaults and "Key Vault(s)" in vaults
    # Export follows the page: the rows it listed, by their place in the result; a Key Vault row asked in apps view is dropped.
    at = next(i for i, r in enumerate(result["rows"]) if r["source"] == "App registration")
    listed = http.post(f"/api/secrets/{job_id}/export?format=md", json={"view": "apps", "keep": [at, 999, "x"]}).get_data(as_text=True)
    assert "deploy-pipeline" in listed and "1 item(s) the page listed" in listed
    assert "deploy-pipeline" not in http.post(f"/api/secrets/{job_id}/export?format=md", json={"view": "apps", "keep": []}).get_data(as_text=True)
    assert "deploy-pipeline" not in http.post(f"/api/secrets/{job_id}/export?format=md", json={"keep": [at]}).get_data(as_text=True)


def test_every_app_registration_in_the_tenant_is_read_page_by_page_and_shaped_as_it_arrives(monkeypatch):
    monkeypatch.undo()
    graph.forget()

    class Paged(Session):
        def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
            self.calls.append((url, params))
            page = 0 if params else 1
            rows = [{"id": f"o{page}", "appId": f"AAAAAAAA-0000-0000-0000-00000000000{page}", "displayName": f"app {page}",
                     "passwordCredentials": [{"displayName": "s", "endDateTime": "2027-01-01T00:00:00Z", "hint": "xyz"}],
                     "keyCredentials": []}]
            return Response({"value": rows, **({"@odata.nextLink": "https://graph.microsoft.com/v1.0/applications?$skiptoken=x"}
                                               if not page else {})})
    session, seen = Paged([]), []
    apps = graph.all_apps(FakeTokens(), seen.append, session)
    assert sorted(apps) == [f"aaaaaaaa-0000-0000-0000-00000000000{i}" for i in (0, 1)] and seen == [1, 2]
    assert session.calls[0][1]["$top"] == "999" and "passwordCredentials" in session.calls[0][1]["$select"]
    assert "xyz" not in json.dumps(apps) and "xyz" not in json.dumps(graph._cache._items, default=str)
    graph.all_apps(FakeTokens(), None, session)
    assert len(session.calls) == 2  # kept, not read again
    graph.forget()


def test_service_principal_search_by_name_or_by_app_or_object_id(monkeypatch):
    monkeypatch.undo()
    graph.forget()

    class Search(Session):
        def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
            self.calls.append((url, params))
            return Response({"value": [{"id": PIPE, "appId": SPS[PIPE]["app_id"], "displayName": "deploy-pipeline",
                                        "servicePrincipalType": "Application", "appOwnerOrganizationId": "tenant-1"}]})
    session = Search([])
    assert graph.search_service_principals(FakeTokens(), "d", session) == []  # too short: nothing sent
    assert graph.search_service_principals(FakeTokens(), "o'dep", session)[0]["name"] == "deploy-pipeline"
    assert session.calls[0][1]["$search"] == '"displayName:o\'dep"' and "$filter" not in session.calls[0][1]
    graph.search_service_principals(FakeTokens(), SPS[PIPE]["app_id"].upper(), session)
    assert session.calls[1][1]["$filter"] == f"appId eq '{SPS[PIPE]['app_id']}' or id eq '{SPS[PIPE]['app_id']}'"
    graph.forget()



# ------------------------------------------------------------------ owners, single sign-on, federated

def owner(name, upn="", enabled=True):
    return {"id": name.lower(), "name": name, "upn": upn, "kind": "user", "enabled": enabled}


@pytest.mark.parametrize("owners,words", [
    ([], "nobody"),
    ([owner("Ana", "ana@contoso.example")], "Ana (ana@contoso.example)"),
    ([owner("robot", "robot")], "robot"),
    ([owner("Old", "old@x.example", enabled=False), owner("Ana")], "Ana"),
    ([owner("Old", "old@x.example", enabled=False)], "only disabled accounts: Old (old@x.example)"),
    ([owner(n) for n in "ABCDE"], "A, B, C, and 2 more"),
])
def test_owners_in_words_say_nobody_disabled_or_the_first_three(owners, words):
    assert app_identities.owner_words(owners) == words


def days(n):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(days=n)).isoformat()


def test_single_sign_on_rows_colour_the_certificate_in_use_unless_the_app_is_off():
    apps = {"s1": {"id": "s1", "app_id": "a1", "name": "HR", "enabled": True, "signing": {"name": "CN=hr", "start": None, "end": days(3)}},
            "s2": {"id": "s2", "app_id": "a2", "name": "Old", "enabled": False, "signing": {"name": "", "start": None, "end": days(-200)}},
            "s3": {"id": "s3", "app_id": "a3", "name": "No cert", "enabled": True, "signing": None}}
    rows = {r["vault"]: r for r in app_identities.sso_rows(apps, 30, 7, owned={"s1"})}
    assert set(rows) == {"HR", "Old"}
    assert rows["HR"]["status"] == "critical" and rows["HR"]["owned"] and rows["HR"]["kind"] == "single sign-on certificate"
    assert rows["HR"]["source"] == "Enterprise app" and "a1" in rows["HR"]["portal"] and not rows["HR"]["role_in_scope"]
    assert rows["Old"]["status"] == "info" and "turned off" in rows["Old"]["note"] and rows["Old"]["name"] == "(no description)"


def test_owners_are_read_for_app_registrations_that_need_action_most_urgent_first(monkeypatch):
    asked = []

    def owners(provider, ids):
        asked.append(list(ids))
        return {"o1": [], "o2": [owner("Ana")]}
    monkeypatch.setattr(graph, "app_owners", owners)
    monkeypatch.setattr(app_identities, "OWNER_APPS", 2)
    row = lambda oid, status, left, source="App registration": {"object_id": oid, "status": status, "days_left": left,  # noqa: E731
                                                                "source": source}
    rows = [row("o1", "critical", -3), row("o2", "warning", 20), row("o0", "warning", 25), row("o4", "healthy", 300),
            row("o5", "critical", -400), row("s1", "critical", 1, "Enterprise app"), row("o2", "critical", 2)]
    errors = []
    app_identities.with_owners(FakeTokens(), rows, errors)
    assert asked == [["o1", "o2"]]  # o0 is third; o4 is fine, o5 long expired, s1 isn't a registration
    assert [r.get("owners") for r in rows] == ["nobody", "Ana", None, None, None, None, "Ana"] and errors == []

    def refused(provider, ids):
        raise ArmError("Graph returned 403", 403)
    monkeypatch.setattr(graph, "app_owners", refused)
    fresh = [row("o1", "critical", -3)]
    app_identities.with_owners(FakeTokens(), fresh, errors)
    assert "owners" not in fresh[0] and "couldn't be read" in errors[0]


def test_who_can_act_on_it_names_group_owners_and_where_an_app_signs_in_without_a_secret(monkeypatch):
    monkeypatch.setattr(graph, "group_owners", lambda provider, ids: {OPS: [owner("Dana", "dana@contoso.example")]})
    monkeypatch.setattr(graph, "app_credentials", lambda provider, app_ids: {
        SPS[PIPE]["app_id"]: {"id": "REG-1", "app_id": SPS[PIPE]["app_id"]}} if SPS[PIPE]["app_id"] in app_ids else {})
    monkeypatch.setattr(graph, "app_federated", lambda provider, ids: {"reg-1": [
        {"name": "ado", "issuer": "https://vstoken.dev.azure.com/x", "subject": "sc://contoso/shop/deploy"}]} if "REG-1" in ids else {})
    client = Client({VAULT: [assignment(PIPE, OWNER, VAULT), assignment(OPS, READER, VAULT, kind="Group")]})
    held = {i["name"]: i for i in app_identities.holders(client, FakeTokens(), VAULT, levels)["identities"]}
    assert held["Ops"]["owners"] == "Dana (dana@contoso.example)"
    assert len(held["deploy-pipeline"]["federated"]) == 1 and "shop" in held["deploy-pipeline"]["federated"][0]

    def refused(provider, ids):
        raise ArmError("Graph returned 403", 403)
    monkeypatch.setattr(graph, "group_owners", refused)
    notes = app_identities.holders(client, FakeTokens(), VAULT, levels)["notes"]
    assert any("Group owners" in n for n in notes)


def test_a_site_s_identity_is_an_app_service_app_since_its_id_can_t_tell_which_kind():
    site = f"{RG}/providers/Microsoft.Web/sites/jobs"
    assert app_identities.resource_label(site) == "App Service app jobs"
    assert app_identities.resource_label(VM) == "Virtual Machine vm-1"
