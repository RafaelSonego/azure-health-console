"""A Key Vault's Details beyond expiry: its set-up in words, refused, missing and throttled requests, who was refused
and why from its audit log, and its access policies."""
from datetime import datetime, timedelta, timezone

import pytest

from healthconsole.core import graph
from healthconsole.core.arm import ArmError
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import FakeClient, details_tab, facts_of, rid, timed_metrics as metrics

VAULT = rid("sec", "Microsoft.KeyVault/vaults", "shop-kv")
APP, MI = "0a1b2c3d-1111-4222-8333-444455556666", rid("apps", "Microsoft.ManagedIdentity/userAssignedIdentities", "shop-id")


def logs(rows):
    columns = ["code", "op", "area", "item", "upn", "mi", "app", "hits", "newest", "ip", "why"]
    return {"tables": [{"columns": [{"name": c} for c in columns], "rows": [[r.get(c) for c in columns] for r in rows]}]}


def tab(by_key=None, log_rows=None, clients=None, sent=True, **props):
    row = {"id": VAULT, "name": "shop-kv", "type": "microsoft.keyvault/vaults",
           "properties": {"enableRbacAuthorization": True, "enableSoftDelete": True, "sku": {"name": "standard"}, **props}}
    posts = {"/providers/microsoft.insights/logs": log_rows if callable(log_rows) else logs(log_rows or [])}
    audit = {"value": [{"properties": {"workspaceId": "/w", "logs": [{"categoryGroup": "audit", "enabled": True}]}}]}
    return details_tab(row, {"/providers/Microsoft.Insights/metrics": metrics(by_key or {}),
                             "/diagnosticSettings": audit if sent else {"value": []}}, posts=posts, client_out=clients)


QUIET = {("ServiceApiResult", "PT1H"): {("200", "SecretGet"): [500] * 24, ("401", "Authentication"): [80] * 24},
         ("ServiceApiResult", "PT5M"): {("200", "SecretGet"): [20] * 12, ("401", "Authentication"): [3] * 12},
         ("SaturationShoebox", "PT5M"): {"": [2, 4.25, 3]}}


def test_a_quiet_vault_is_green_says_401s_are_normal_and_reads_no_audit_log():
    clients = []
    sections, errors = tab(QUIET, clients=clients)
    requests = facts_of(sections["Requests"])
    assert requests["Requests"] == ("nothing refused, missing, throttled or failing in 24 h", HEALTHY)
    assert requests["Sign-in challenges (401)"] == ("1,920 in 24 h, 36 in the last hour: sign in 1,920", None)
    assert requests["Answered"] == ("12,000 in 24 h", None)
    assert requests["Busiest share of its request limit"] == ("4.2%", HEALTHY)
    assert not [t for t in sections if t.startswith("Who was refused")] and clients[0].posted == []
    assert errors == []


def test_refusals_now_are_yellow_older_ones_only_counted_and_the_portals_404s_left_out():
    by_key = {("ServiceApiResult", "PT1H"): {("403", "SecretGet"): [5] * 24, ("403", "KeyList"): [1],
                                             ("404", "CertificateContactsGet"): [9] * 24, ("429", "SecretGet"): [2],
                                             ("503", "SecretGet"): [1]},
              ("ServiceApiResult", "PT5M"): {("403", "SecretGet"): [0] * 11 + [2],
                                             ("404", "CertificateContactsGet"): [1]}}
    requests = facts_of(tab(by_key)[0]["Requests"])
    assert requests["Refused (403)"] == ("121 in 24 h, 2 in the last hour: read a secret 120, list keys 1", WARNING)
    assert requests["Throttled (429)"] == ("2 in 24 h, 0 in the last hour: read a secret 2", None)
    assert requests["Server errors (5xx)"][1] is None
    assert "Not found (404)" not in requests and "Requests" not in requests


@pytest.mark.parametrize("peak,status", [(79.9, HEALTHY), (80, WARNING), (100, CRITICAL)])
def test_the_request_limit_is_yellow_from_80_and_red_at_100(peak, status):
    requests = facts_of(tab({("SaturationShoebox", "PT5M"): {"": [peak]}})[0]["Requests"])
    assert requests["Busiest share of its request limit"][1] == status


REFUSED = {("ServiceApiResult", "PT1H"): {("403", "SecretGet"): [9]}, ("ServiceApiResult", "PT5M"): {}}


def test_who_was_refused_names_the_caller_the_item_and_why_in_words(monkeypatch):
    monkeypatch.setattr(FakeClient, "token_provider", object(), raising=False)
    monkeypatch.setattr(graph, "service_principals_by_app", lambda provider, ids: {APP: {"name": "orders-api"}})
    newest = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    rows = [{"code": 403, "op": "SecretGet", "area": "secrets", "item": "db-password", "app": APP.upper(), "hits": 40,
             "newest": newest, "ip": "20.4.1.2", "why": "Client address is not authorized and caller is not a trusted service."},
            {"code": 403, "op": "SecretGet", "area": "secrets", "item": "api-key", "mi": MI, "app": APP, "hits": 6,
             "newest": newest, "why": "Caller is not authorized to perform action on resource.\nIf role assignments…"},
            {"code": 403, "op": "KeyList", "area": "keys", "upn": "ana@example.com", "app": APP, "hits": 2,
             "newest": newest, "why": "Public network access is disabled and request is not from a trusted service"},
            {"code": 404, "op": "SecretGet", "area": "secrets", "item": "old-conn", "app": "9f9f9f9f-0000-4000-8000-000000000000",
             "hits": 3, "newest": newest},
            {"code": 403, "op": "SecretGet", "area": "secrets", "item": "off", "app": APP, "hits": 1, "newest": newest,
             "why": "Operation get is not allowed on a disabled secret."},
            {"code": 404, "op": "SecretGetDeleted", "area": "deletedsecrets", "item": "x", "hits": 1, "newest": newest}]
    clients = []
    section = tab(REFUSED, rows, clients=clients)[0]["Who was refused or not found"]
    got = section["table"]["rows"]
    assert got[0] == ["orders-api (app)", "read a secret", "secret db-password",
                      "blocked by the vault's firewall: 20.4.1.2 isn't allowed", "40", "3 h ago"]
    assert got[1][0] == "shop-id (managed identity)" and got[1][3] == "no role on the vault allows this"
    assert got[2][:4] == ["ana@example.com", "list keys", "key", "public access is off and it didn't come through a "
                                                                 "private endpoint"]
    assert got[3][0] == "app 9f9f9f9f-0000-4000-8000-000000000000" and got[3][3] == "doesn't exist"
    assert got[4][3] == "the item is disabled"
    assert got[5][0] == "unknown caller" and got[5][2:4] == ["deleted secret x", "isn't among the deleted items"]
    assert clients[0].post_timeouts == [10]
    policy_vault = tab(REFUSED, rows[1:2], enableRbacAuthorization=False)[0]
    assert policy_vault["Who was refused or not found"]["table"]["rows"][0][3] == "no access policy allows this"


def test_an_unread_or_empty_audit_log_says_so():
    def refuse(body):
        raise ArmError("timed out")
    unread = facts_of(tab(REFUSED, refuse)[0]["Who was refused or not found"])
    assert unread["Logs"][0].startswith("not readable within 10 s")
    unsent = facts_of(tab(REFUSED, [], sent=False)[0]["Who was refused or not found"])
    assert unsent["Logs"][0].startswith("not sent: the vault's diagnostic settings don't send its AuditEvent log")
    empty = facts_of(tab(REFUSED, [])[0]["Who was refused or not found"])
    assert empty["Audit log"][0].startswith("nothing refused or not found in 24 h")


def test_the_vault_is_set_up_in_words():
    vault = facts_of(tab(enableRbacAuthorization=False, enablePurgeProtection=True, softDeleteRetentionInDays=30,
                         enabledForTemplateDeployment=True, enabledForDiskEncryption=True, sku={"name": "Premium"})[0]["Vault"])
    assert vault["Permission model"][0].startswith("access policies: the list below decides")
    assert vault["Soft delete"][0] == "on: a deleted item can be recovered for 30 days"
    assert vault["Purge protection"][0] == "on: a deleted item can't be removed for good before its 30 days are up"
    assert vault["Azure may read it for"][0] == "ARM template deployments (secrets), disk encryption (keys)"
    assert vault["SKU"][0] == "premium (keys can be HSM-protected)"
    rbac = facts_of(tab()[0]["Vault"])
    assert rbac["Permission model"][0].startswith("Azure RBAC") and "Access policies" not in rbac
    assert rbac["Soft delete"][0].endswith("90 days") and rbac["Purge protection"][0].startswith("off")
    assert rbac["Azure may read it for"][0] == "nothing beyond your own callers"


def test_access_policies_are_listed_widest_first_and_ignored_under_rbac(monkeypatch):
    monkeypatch.setattr(FakeClient, "token_provider", object(), raising=False)
    people = {"u1": {"type": "user", "name": "Ana"}, "g1": {"type": "group", "name": "Ops"}}

    def lookup(provider, object_id):
        if object_id == "gone":
            raise ArmError("not found", status=404)
        return people[object_id]
    monkeypatch.setattr(graph, "directory_object", lookup)
    policies = [{"objectId": "u1", "permissions": {"secrets": ["List"]}},
                {"objectId": "g1", "permissions": {"keys": ["Get", "Sign"]}},
                {"objectId": "gone", "permissions": {"secrets": ["Get", "List"], "storage": ["Get"]}}]
    sections, _ = tab(enableRbacAuthorization=False, accessPolicies=policies)
    assert "Access policies" not in facts_of(sections["Vault"])  # they're in force here, not ignored
    table = sections["Access policies (3)"]
    assert table["table"]["columns"] == ["Who", "Secrets", "Keys", "Certificates", "Storage", "What it allows"]
    assert [r[0] for r in table["table"]["rows"]] == ["deleted (gone)", "Ops (group)", "Ana (person)"]
    assert table["table"]["rows"][0][1:] == ["get, list", None, None, "get", "reads secret values or releases keys"]
    assert table["table"]["rows"][1][-1] == "uses keys (encrypt, sign …)" and table["note"].startswith("These decide")
    rbac, _ = tab(accessPolicies=policies[:1])
    assert facts_of(rbac["Vault"])["Access policies"][0] == "1 set, ignored: the vault uses Azure RBAC"
    assert rbac["Access policies (1)"]["note"].startswith("Ignored") and "Storage" not in rbac["Access policies (1)"]["table"]["columns"]
