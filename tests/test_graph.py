"""Microsoft Graph's own client, at the HTTP edge: what it asks Graph, what it refuses to ask, and what it keeps."""
import json
import re
from urllib.parse import urlsplit

import pytest

from healthconsole.core import graph
from healthconsole.core.arm import ArmError, WriteBlocked
from healthconsole.core.credentials import Identity
from tests.conftest import FakeTokens

GUID = "AAAAAAAA-1111-2222-3333-444444444444"
LOWER = GUID.lower()


class Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code, self.headers, self.text = payload, status, {}, json.dumps(payload)

    def json(self):
        return self.payload


class Graph:
    """Answers by path; records every request (path, params, headers)."""

    def __init__(self, answers=None):
        self.answers, self.sent = answers or {}, []

    def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
        parts = urlsplit(url)
        self.sent.append({"method": method, "path": parts.path, "query": parts.query, "params": params or {},
                          "headers": headers or {}})
        answer = self.answers.get(parts.path + (f"?{parts.query}" if parts.query else ""), self.answers.get(parts.path))
        if answer is None:
            return Response({"error": {"message": f"nothing at {parts.path}"}}, 404)
        return answer if isinstance(answer, Response) else Response(answer)


@pytest.fixture(autouse=True)
def fresh():
    graph.forget()
    yield
    graph.forget()


# ------------------------------------------------------------------ what may be asked

@pytest.mark.parametrize("method,url", [
    ("POST", "https://graph.microsoft.com/v1.0/users"),
    ("GET", "http://graph.microsoft.com/v1.0/users"),
    ("GET", "https://graph.microsoft.com.evil.example/v1.0/users"),
    ("GET", "https://graph.microsoft.com/v1.0/groups"),
    ("GET", "https://graph.microsoft.com/v1.0/users/not-a-guid"),
    ("GET", f"https://graph.microsoft.com/v1.0/users/{GUID}/memberOf"),
    ("GET", "https://graph.microsoft.com/beta/users"),
    ("GET", "https://graph.microsoft.com/v1.0/auditLogs/signIns"),
    ("GET", f"https://graph.microsoft.com/v1.0/applications/{GUID}/extensionProperties"),
    ("GET", f"https://graph.microsoft.com/v1.0/servicePrincipals/{GUID}/owners"),
    ("POST", f"https://graph.microsoft.com/v1.0/servicePrincipals/{GUID}/appRoleAssignments"),
])
def test_only_listed_reads_are_allowed(method, url):
    with pytest.raises(WriteBlocked):
        graph.check_graph_read(method, url)


@pytest.mark.parametrize("path", ["/v1.0/users", f"/v1.0/users/{GUID}", f"/v1.0/groups/{GUID}", f"/v1.0/directoryObjects/{GUID}",
                                  "/v1.0/servicePrincipals", "/v1.0/applications", graph.GROUPS_PATH,
                                  f"/v1.0/applications/{GUID}/owners", f"/v1.0/applications/{GUID}/federatedIdentityCredentials",
                                  f"/v1.0/groups/{GUID}/owners", f"/v1.0/servicePrincipals/{GUID}",
                                  f"/v1.0/servicePrincipals/{GUID}/appRoleAssignments",
                                  f"/v1.0/servicePrincipals/{GUID}/oauth2PermissionGrants",
                                  "/v1.0/me/ownedObjects/microsoft.graph.servicePrincipal"])
def test_the_listed_reads_pass(path):
    graph.check_graph_read("GET", f"https://graph.microsoft.com{path}")


@pytest.mark.parametrize("read", [graph.user_groups, graph.app_groups, graph.user, graph.group, graph.directory_object,
                                  graph.group_users])
@pytest.mark.parametrize("bad", ["", None, "me", "../groups", f"{GUID}/x", GUID[:-1]])
def test_an_id_that_is_not_a_guid_is_refused_before_anything_is_sent(read, bad):
    session = Graph()
    with pytest.raises(ValueError):
        read(FakeTokens(), bad, session=session)
    assert session.sent == []


@pytest.mark.parametrize("read,path", [
    (graph.user_groups, f"/v1.0/users/{LOWER}/transitiveMemberOf/microsoft.graph.group"),
    (graph.app_groups, f"/v1.0/servicePrincipals/{LOWER}/transitiveMemberOf/microsoft.graph.group"),
    (graph.group_users, f"/v1.0/groups/{LOWER}/transitiveMembers/microsoft.graph.user"),
])
def test_a_guid_is_asked_for_in_lower_case_at_its_own_path(read, path):
    session = Graph({path: {"value": []}})
    assert read(FakeTokens(), GUID, session=session) == []
    assert [s["path"] for s in session.sent] == [path]


# ------------------------------------------------------------------ shapes

def test_groups_are_named_sorted_and_fall_back_to_their_id():
    session = Graph({graph.GROUPS_PATH: {"value": [{"id": "g2", "displayName": "beta"}, {"id": "g3"},
                                                   {"id": "g1", "displayName": "Alpha"}]}})
    assert graph.my_groups(FakeTokens(), session) == [{"id": "g1", "name": "Alpha"}, {"id": "g2", "name": "beta"},
                                                      {"id": "g3", "name": "g3"}]
    assert session.sent[0]["params"] == {"$select": "id,displayName", "$top": "999"}
    graph.my_groups(FakeTokens(), session)
    assert len(session.sent) == 1  # kept for the same viewer


@pytest.mark.parametrize("row,guest,enabled", [
    ({"userType": "Guest"}, True, True),
    ({"userType": "Member", "userPrincipalName": "a_b.com#EXT#@t.onmicrosoft.com"}, True, True),
    ({"userType": "Member", "userPrincipalName": "a@t.com"}, False, True),
    ({"accountEnabled": False}, False, False),
    ({"accountEnabled": None}, False, True),
])
def test_a_user_is_a_guest_by_type_or_ext_name_and_enabled_unless_said_otherwise(row, guest, enabled):
    session = Graph({f"/v1.0/users/{LOWER}": {"id": GUID, "displayName": "Ann", **row}})
    found = graph.user(FakeTokens(), GUID, session)
    assert (found["guest"], found["enabled"], found["name"]) == (guest, enabled, "Ann")
    assert session.sent[0]["params"] == {"$select": graph.USER_FIELDS}


def test_a_group_and_any_object_are_named_and_typed():
    session = Graph({f"/v1.0/groups/{LOWER}": {"id": GUID, "displayName": "Admins"},
                     f"/v1.0/directoryObjects/{LOWER}": {"id": GUID, "displayName": "Pipeline",
                                                          "@odata.type": "#microsoft.graph.servicePrincipal"}})
    assert graph.group(FakeTokens(), GUID, session) == {"id": GUID, "name": "Admins"}
    obj = graph.directory_object(FakeTokens(), GUID, session)
    assert (obj["type"], obj["name"]) == ("servicePrincipal", "Pipeline")
    graph.group(FakeTokens(), GUID, session), graph.directory_object(FakeTokens(), GUID, session)
    assert len(session.sent) == 2  # both kept
    assert graph.group(FakeTokens(), GUID.replace("A", "B"), Graph({f"/v1.0/groups/{LOWER.replace('a', 'b')}": {"id": "x"}})) \
        == {"id": "x", "name": ""}


def test_a_managed_identity_names_its_resource_and_whether_it_was_made_on_its_own():
    rows = [{"id": GUID, "appId": GUID, "displayName": "mi", "servicePrincipalType": "ManagedIdentity",
             "appOwnerOrganizationId": "T", "accountEnabled": False,
             "alternativeNames": ["isExplicit=True", "/subscriptions/s/resourcegroups/rg/providers/x/y/mi"]},
            {"id": GUID.replace("A", "C"), "appId": "x", "displayName": "app", "alternativeNames": []}]
    session = Graph({"/v1.0/servicePrincipals": {"value": rows}})
    found = graph.service_principals(FakeTokens(), [GUID, GUID.replace("A", "C"), "not-a-guid"], session)
    mi, app = found[LOWER], found[GUID.replace("A", "C").lower()]
    assert mi == {"id": LOWER, "app_id": LOWER, "name": "mi", "type": "ManagedIdentity", "owner_tenant": "t",
                  "resource_id": "/subscriptions/s/resourcegroups/rg/providers/x/y/mi", "user_assigned": True, "enabled": False}
    assert (app["resource_id"], app["user_assigned"], app["enabled"], app["type"]) == ("", False, True, "")
    assert "not-a-guid" not in session.sent[0]["params"]["$filter"]


# ------------------------------------------------------------------ search

def test_search_needs_two_characters_and_asks_nothing_for_less():
    session = Graph()
    assert graph.search_users(FakeTokens(), " a ", session) == [] and graph.search_users(FakeTokens(), "a", session, with_total=True) == ([], 0)
    assert graph.search_service_principals(FakeTokens(), "x", session, with_total=True) == ([], 0)
    assert session.sent == []


def test_search_asks_every_field_for_every_word_with_quotes_escaped_and_counts_all_matches():
    session = Graph({"/v1.0/users": {"value": [{"id": "u1", "displayName": "Ann"}], "@odata.count": 37}})
    rows, total = graph.search_users(FakeTokens(), 'an"n', session, with_total=True)
    assert [r["name"] for r in rows] == ["Ann"] and total == 37
    sent = session.sent[0]
    assert sent["params"]["$search"] == '"displayName:an\\"n" OR "userPrincipalName:an\\"n" OR "mail:an\\"n"'
    assert sent["params"]["$top"] == str(graph.SEARCH_LIMIT) and sent["params"]["$count"] == "true"
    assert sent["headers"]["ConsistencyLevel"] == "eventual"


def test_search_of_nothing_but_punctuation_asks_nothing():
    session = Graph()
    assert graph.search_users(FakeTokens(), "--..", session, with_total=True) == ([], 0) and session.sent == []


def test_an_object_id_finds_that_user_and_a_deleted_one_finds_nobody():
    session = Graph({f"/v1.0/users/{LOWER}": {"id": GUID, "displayName": "Ann"}})
    assert [u["name"] for u in graph.search_users(FakeTokens(), GUID, session)] == ["Ann"]
    assert graph.search_users(FakeTokens(), GUID.replace("A", "D"), Graph(), with_total=True) == ([], 0)
    failing = Graph({f"/v1.0/users/{GUID.replace('A', 'E').lower()}": Response({"error": {"message": "no"}}, 403)})
    with pytest.raises(ArmError):
        graph.search_users(FakeTokens(), GUID.replace("A", "E"), failing)


def test_an_app_or_object_id_finds_that_service_principal():
    session = Graph({"/v1.0/servicePrincipals": {"value": [{"id": GUID, "appId": "a", "displayName": "app"}]}})
    rows, total = graph.search_service_principals(FakeTokens(), GUID, session, with_total=True)
    assert [r["name"] for r in rows] == ["app"] and total == 1
    assert session.sent[0]["params"]["$filter"] == f"appId eq '{LOWER}' or id eq '{LOWER}'"
    named = Graph({"/v1.0/servicePrincipals": {"value": [{"id": "x", "displayName": "pipe"}], "@odata.count": 2}})
    assert graph.search_service_principals(FakeTokens(), "pipe", named, with_total=True)[1] == 2
    assert named.sent[0]["params"]["$search"] == '"displayName:pipe"'


# ------------------------------------------------------------------ paging and errors

def test_pages_are_followed_until_the_last_and_progress_is_reported():
    next_url = "https://graph.microsoft.com/v1.0/applications?$skiptoken=2"
    session = Graph({"/v1.0/applications?$skiptoken=2": {"value": [{"appId": "B", "displayName": "b"}]},
                     "/v1.0/applications": {"value": [{"appId": "A", "displayName": "a", "id": "1"}],
                                            "@odata.nextLink": next_url}})
    seen = []
    apps = graph.all_apps(FakeTokens(), progress=seen.append, session=session)
    assert sorted(apps) == ["a", "b"] and seen == [1, 2]
    assert session.sent[1]["params"] == {}  # the next link carries its own query
    assert all(s["headers"]["Authorization"] == "Bearer token" for s in session.sent)


def test_paging_stops_at_its_limit():
    loop = {"value": [{"id": "g"}], "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/transitiveMemberOf/microsoft.graph.group"}
    session = Graph({graph.GROUPS_PATH: loop})
    assert len(graph._get(FakeTokens(), graph.GROUPS_PATH, {}, session, pages=3)) == 3 and len(session.sent) == 3


def test_graph_s_error_is_passed_on_with_its_status_and_message():
    session = Graph({f"/v1.0/groups/{LOWER}": Response({"error": {"message": "Insufficient privileges"}}, 403)})
    with pytest.raises(ArmError) as error:
        graph.group(FakeTokens(), GUID, session)
    assert error.value.status == 403 and "403: Insufficient privileges" in str(error.value)


def test_a_count_is_reported_only_when_graph_sends_one():
    meta = {}
    graph._get(FakeTokens(), "/v1.0/users", {}, Graph({"/v1.0/users": {"value": []}}), meta=meta)
    assert meta == {}
    graph._get(FakeTokens(), "/v1.0/users", {}, Graph({"/v1.0/users": {"value": [], "@odata.count": 0}}), meta=meta)
    assert meta == {"count": 0}


def test_owned_apps_keep_names_and_dates_only():
    row = {"id": "1", "appId": "APP", "displayName": "mine",
           "passwordCredentials": [{"displayName": "ci", "startDateTime": "s", "endDateTime": "e", "hint": "abc"}],
           "keyCredentials": [{"displayName": "cert", "endDateTime": "e2", "key": "MIIB"}]}
    session = Graph({"/v1.0/me/ownedObjects/microsoft.graph.application": {"value": [row, {"id": "2", "appId": ""}]}})
    apps = graph.owned_apps(FakeTokens(), session)
    assert apps == {"app": {"id": "1", "app_id": "app", "name": "mine", "secrets": [{"name": "ci", "start": "s", "end": "e"}],
                            "certificates": [{"name": "cert", "start": None, "end": "e2"}]}}


def test_a_400_is_an_error_and_a_non_json_answer_is_quoted():
    class Text(Response):
        def json(self):
            raise ValueError("not json")
    session = Graph({f"/v1.0/groups/{LOWER}": Text({}, 400)})
    session.answers[f"/v1.0/groups/{LOWER}"].text = "Bad Request: " + "x" * 400
    with pytest.raises(ArmError) as error:
        graph.group(FakeTokens(), GUID, session)
    assert error.value.status == 400 and str(error.value).endswith("Bad Request: " + "x" * 287)


def test_two_characters_are_enough_to_search():
    session = Graph({"/v1.0/users": {"value": [{"id": "u", "displayName": "Al", "mail": "al@x.example"}]},
                     "/v1.0/servicePrincipals": {"value": []}})
    assert graph.search_users(FakeTokens(), "al", session)[0]["mail"] == "al@x.example"
    graph.search_service_principals(FakeTokens(), "al", session)
    assert [s["path"] for s in session.sent] == ["/v1.0/users", "/v1.0/servicePrincipals"]


class DeletedPrincipal(Graph):
    """Graph's real answer to `id in (...)` holding a deleted object: 404 for the whole filter, naming it or not."""

    def __init__(self, deleted, names_it=True):
        super().__init__()
        self.deleted, self.names_it = deleted, names_it

    def request(self, method, url, params=None, headers=None, timeout=None, allow_redirects=True):
        self.sent.append({"params": params or {}})
        asked = re.findall(r"'([0-9a-f-]+)'", (params or {}).get("$filter", ""))
        if self.deleted in asked:
            named = f"Resource '{self.deleted}'" if self.names_it else "Resource"
            return Response({"error": {"message": f"{named} does not exist or one of its queried reference-property "
                                                  "objects are not present."}}, 404)
        return Response({"value": [{"id": i, "appId": i, "displayName": f"sp {i[-2:]}"} for i in asked]})


@pytest.mark.parametrize("names_it", [True, False])
def test_a_deleted_principal_is_left_out_instead_of_failing_the_read(names_it):
    """An Azure role assignment can outlive its service principal ("Identity not found"); the audit must still load."""
    ids = [f"aaaaaaaa-0000-0000-0000-{i:012d}" for i in range(5)]
    session = DeletedPrincipal(ids[2], names_it)
    found = graph.service_principals(FakeTokens(), ids, session)
    assert sorted(found) == sorted(ids[:2] + ids[3:])
    assert len(session.sent) <= (2 if names_it else 7)  # named: asked once more without it; else halved down to it
    assert graph.service_principals(FakeTokens(), ids, session) == found and len(session.sent) <= 7  # cached, deleted too


def test_ids_are_asked_fifteen_at_a_time():
    ids = [f"aaaaaaaa-0000-0000-0000-{i:012d}" for i in range(16)]
    session = Graph({"/v1.0/servicePrincipals": {"value": []}})
    graph.service_principals(FakeTokens(), ids, session)
    assert [s["params"]["$filter"].count("'") // 2 for s in session.sent] in ([15, 1], [1, 15])


def test_each_signed_in_account_has_its_own_answers():
    class Other(FakeTokens):
        identity = Identity("oid-2", "other@example.com", "tenant-1")
    session = Graph({graph.GROUPS_PATH: {"value": [{"id": "g", "displayName": "mine"}]}})
    graph.my_groups(FakeTokens(), session)
    graph.my_groups(Other(), session)
    assert len(session.sent) == 2  # never another account's groups from the cache


# ------------------------------------------------------------------ owners, permissions, single sign-on

def test_owners_are_read_per_object_and_a_deleted_one_is_left_out():
    other = "bbbbbbbb-0000-0000-0000-000000000001"
    session = Graph({f"/v1.0/groups/{LOWER}/owners": {"value": [
        {"@odata.type": "#microsoft.graph.user", "id": "U1", "displayName": "Dana", "userPrincipalName": "dana@x.example"},
        {"@odata.type": "#microsoft.graph.servicePrincipal", "id": "S1", "displayName": "robot", "accountEnabled": False}]}})
    found = graph.group_owners(FakeTokens(), [GUID, other, "not-a-guid"], session)
    assert found == {LOWER: [{"id": "u1", "name": "Dana", "upn": "dana@x.example", "kind": "user", "enabled": True},
                             {"id": "s1", "name": "robot", "upn": "", "kind": "app", "enabled": False}]}
    assert sorted(s["path"] for s in session.sent) == sorted([f"/v1.0/groups/{LOWER}/owners", f"/v1.0/groups/{other}/owners"])
    graph.group_owners(FakeTokens(), [GUID], session)
    assert len(session.sent) == 2  # cached


def test_a_refused_owner_read_is_an_error_not_an_empty_list():
    session = Graph({f"/v1.0/applications/{LOWER}/owners": Response({"error": {"message": "no"}}, 403)})
    with pytest.raises(ArmError):
        graph.app_owners(FakeTokens(), [GUID], session)


def test_api_permissions_name_the_api_and_role_and_split_delegated_scopes():
    api = "cccccccc-0000-0000-0000-000000000001"
    role = "dddddddd-0000-0000-0000-000000000001"
    session = Graph({
        f"/v1.0/servicePrincipals/{LOWER}/appRoleAssignments": {"value": [
            {"resourceId": api, "resourceDisplayName": "old name", "appRoleId": role},
            {"resourceId": api, "appRoleId": "00000000-0000-0000-0000-000000000000"}]},
        f"/v1.0/servicePrincipals/{LOWER}/oauth2PermissionGrants": {"value": [
            {"resourceId": api, "scope": " User.Read  openid ", "consentType": "AllPrincipals"},
            {"resourceId": api, "scope": "Mail.Read", "consentType": "Principal"}]},
        f"/v1.0/servicePrincipals/{api}": {"id": api, "displayName": "Microsoft Graph",
                                             "appRoles": [{"id": role.upper(), "value": "Mail.Send"}]}})
    found = graph.api_permissions(FakeTokens(), [GUID], session)
    assert found == {LOWER: [
        {"api": "Microsoft Graph", "kind": "application", "everyone": False, "permission": "default access"},
        {"api": "Microsoft Graph", "kind": "application", "everyone": False, "permission": "Mail.Send"},
        {"api": "Microsoft Graph", "kind": "delegated", "everyone": False, "permission": "Mail.Read"},
        {"api": "Microsoft Graph", "kind": "delegated", "everyone": True, "permission": "openid"},
        {"api": "Microsoft Graph", "kind": "delegated", "everyone": True, "permission": "User.Read"}]}


def test_an_identity_with_no_permissions_is_left_out():
    session = Graph({f"/v1.0/servicePrincipals/{LOWER}/appRoleAssignments": {"value": []},
                     f"/v1.0/servicePrincipals/{LOWER}/oauth2PermissionGrants": {"value": []}})
    assert graph.api_permissions(FakeTokens(), [GUID], session) == {}


def _key(raw, name, end):
    import base64
    return {"displayName": name, "usage": "Verify", "endDateTime": end, "key": base64.b64encode(raw).decode()}


def test_the_sso_certificate_in_use_is_the_one_whose_sha1_is_the_thumbprint():
    import hashlib
    used, spare = b"certificate in use", b"next certificate"
    row = {"id": "S", "appId": "A", "displayName": "HR", "preferredTokenSigningKeyThumbprint": hashlib.sha1(used).hexdigest().upper(),
           "keyCredentials": [_key(spare, "CN=next", "2030-01-01"), _key(used, "CN=now", "2027-01-01"), {"key": "!!not base64"}]}
    assert graph._active_signing(row) == {"name": "CN=now", "start": None, "end": "2027-01-01"}
    assert graph._active_signing({**row, "preferredTokenSigningKeyThumbprint": "00"}) is None
    assert graph._active_signing({**row, "preferredTokenSigningKeyThumbprint": None}) is None


def test_sso_apps_filter_saml_tenant_wide_or_keep_only_saml_among_yours():
    row = {"id": "S1", "appId": "A1", "displayName": "HR", "accountEnabled": False, "preferredSingleSignOnMode": "saml"}
    session = Graph({"/v1.0/servicePrincipals": {"value": [row]},
                     "/v1.0/me/ownedObjects/microsoft.graph.servicePrincipal": {"value": [
                         row, {**row, "id": "S2", "preferredSingleSignOnMode": "oidc"}]}})
    every = graph.sso_apps(FakeTokens(), session=session)
    assert every == {"s1": {"id": "s1", "app_id": "a1", "name": "HR", "enabled": False, "signing": None}}
    assert session.sent[0]["params"]["$filter"] == "preferredSingleSignOnMode eq 'saml'"
    assert "key" not in json.dumps(every)
    assert list(graph.sso_apps(FakeTokens(), owned_only=True, session=session)) == ["s1"]
