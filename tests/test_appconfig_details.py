"""An App Configuration store's Details: requests refused for its limit, who can read its settings (from each role's
own permissions), who asked (its request log), and how it's set up."""
from datetime import datetime, timedelta, timezone

import pytest

from healthconsole.core import user_access
from healthconsole.core.arm import ArmError
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import monitor
from tests.test_monitoring_details import rid, tab

STORE = rid("Microsoft.AppConfiguration/configurationStores", "shop-config")
OTHER = rid("Microsoft.Storage/storageAccounts", "shopdata")
NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)
READER, CUSTOM, PLAIN_READER = "role-data-reader", "role-custom-settings", "role-reader"


@pytest.fixture(autouse=True)
def fresh_roles():
    user_access._built_in.clear()
    yield
    user_access._built_in.clear()


def hourly(*rows):
    """[(dims, 24 hourly values, oldest first)] as Azure Monitor's timeseries, the newest point 30 minutes ago."""
    return [{"metadatavalues": [{"name": {"value": k}, "value": v} for k, v in dims.items()],
             "data": [{"timeStamp": (NOW - timedelta(minutes=30) - timedelta(hours=len(values) - 1 - i)).isoformat(),
                       "total": v, "maximum": v, "average": v} for i, v in enumerate(values)]} for dims, values in rows]


def store(**props):
    return {"id": STORE, "name": "shop-config", "type": "microsoft.appconfiguration/configurationstores",
            "sku": {"name": "standard"}, "properties": {"disableLocalAuth": False, "softDeleteRetentionInDays": 0, **props}}


def role(guid, name, data=()):
    return {"name": guid, "properties": {"roleName": name, "type": "BuiltInRole", "permissions": [
        {"actions": ["*/read"] if not data else [], "notActions": [], "dataActions": list(data), "notDataActions": []}]}}


def assignment(principal, kind, guid, scope):
    return {"properties": {"principalId": principal, "principalType": kind, "scope": scope,
                           "roleDefinitionId": f"/providers/Microsoft.Authorization/roleDefinitions/{guid}"}}


def read(row=None, metrics=None, assignments=(), diagnostics=None, logs=None, nics=()):
    gets = {"/providers/Microsoft.Insights/metrics": monitor(metrics or {}),
            "/providers/Microsoft.Authorization/roleAssignments": assignments if callable(assignments)
            else {"value": list(assignments)},
            "/providers/Microsoft.Authorization/roleDefinitions": {"value": [
                role(READER, "App Configuration Data Reader", ["Microsoft.AppConfiguration/configurationStores/*/read"]),
                role(CUSTOM, "Settings checker", ["Microsoft.AppConfiguration/configurationStores/keyValues/read"]),
                role(PLAIN_READER, "Reader")]},
            "/providers/microsoft.insights/diagnosticSettings": diagnostics or {"value": []},
            "/replicas": {"value": []}}
    from tests.conftest import FakeClient
    from healthconsole.core.explore import details
    client = FakeClient([row or store()], gets, query_handlers=[("tolower(id) ==", lambda kql: [row or store()]),
                                                                ("microsoft.network", lambda kql: list(nics))],
                        posts={"/providers/microsoft.insights/logs": logs} if logs else None)
    out = details.details(client, STORE)
    return {s["title"]: s for s in out["sections"]}


def facts(section):
    return {f["label"]: (f["value"], f["status"]) for f in section["facts"]}


def requests_metrics(refused, total=1000):
    return {("HttpIncomingRequestCount", None): hourly(({}, [total] * 24)),
            ("ThrottledHttpRequestCount", None): hourly(({}, refused))}


def test_requests_refused_for_the_limit_are_yellow_in_the_last_hour_and_red_past_five_percent():
    now = facts(read(metrics=requests_metrics([0] * 23 + [20]))["Requests, last 24 hours"])
    assert now["Refused for its request limit"] == ("20 in 24 h (at most 20 in an hour), 20 in the last hour: apps got "
                                                    "an error instead of their settings", WARNING)
    assert facts(read(metrics=requests_metrics([0] * 23 + [80]))["Requests, last 24 hours"])[
        "Refused for its request limit"][1] == CRITICAL
    earlier = facts(read(metrics=requests_metrics([0] * 10 + [500] + [0] * 13))["Requests, last 24 hours"])
    assert earlier["Refused for its request limit"][1] is None and "0 in the last hour" in earlier[
        "Refused for its request limit"][0]
    assert facts(read(metrics=requests_metrics([0] * 24))["Requests, last 24 hours"])[
        "Refused for its request limit"] == ("none in 24 h", HEALTHY)


def test_answers_name_each_status_and_azure_errors_in_the_last_hour_are_yellow():
    metrics = {**requests_metrics([0] * 24), ("HttpIncomingRequestCount", "StatusCode eq '*'"): hourly(
        ({"StatusCode": "200"}, [900] * 24), ({"StatusCode": "404"}, [5] * 24), ({"StatusCode": "500"}, [0] * 23 + [2]))}
    found = facts(read(metrics=metrics)["Requests, last 24 hours"])
    assert found["Answers"][0] == "OK (200): 21,600; not found (404): 120; Azure failed (500): 2"
    assert found["Azure's errors (5xx), last hour"] == ("2", WARNING)


def test_who_can_read_comes_from_each_roles_own_permissions_and_only_roles_reaching_the_store():
    held = [assignment("app-1", "ServicePrincipal", READER, STORE),
            assignment("group-1", "Group", CUSTOM, STORE.split("/providers/")[0]),
            assignment("reader-1", "ServicePrincipal", PLAIN_READER, STORE),
            assignment("elsewhere", "ServicePrincipal", READER, OTHER)]
    metrics = {("HttpIncomingRequestCount", "Authentication eq '*'"): hourly(
        ({"Authentication": "Bearer"}, [100] * 24), ({"Authentication": "HMAC"}, [0] * 23 + [7]))}
    section = read(metrics=metrics, assignments=held)["Who can read its settings (2)"]
    found = facts(section)
    assert found["app-1"][0].endswith("App Configuration Data Reader on this store")
    assert found["group-1"][0].endswith("Settings checker on resource group rg-ops")
    assert "reader-1" not in found and "elsewhere" not in found
    assert found["Requests signed in with"][0] == "Entra ID: 2,400; an access key: 7"
    assert found["Access keys"][0].endswith("7 requests used one in 24 h")
    off = facts(read(row=store(disableLocalAuth=True))["Who can read its settings"])
    assert off["Access keys"][0] == "off: only signed-in identities with a role below"
    assert off["Roles"][0] == "nobody holds a role that reads its settings"


def test_who_asked_needs_the_request_log_and_names_callers_and_addresses():
    assert facts(read()["Who asked, last 24 hours"])["Logs"][0].startswith("not sent:")
    sent = {"value": [{"properties": {"workspaceId": "ws", "logs": [{"category": "HttpRequest", "enabled": True}]}}]}
    columns = ["oid", "key", "ip", "hits", "limited", "failed", "refused", "newest", "agent"]
    rows = [["", True, "10.0.0.4", 50, 5, 0, 0, NOW.isoformat(), "python"],
            ["", False, "198.51.100.7", 3, 0, 0, 3, NOW.isoformat(), "curl"]]
    nic = {"id": rid("Microsoft.Network/networkInterfaces", "vm-nic"), "name": "vm-nic",
           "type": "microsoft.network/networkinterfaces", "properties": {
               "virtualMachine": {"id": rid("Microsoft.Compute/virtualMachines", "batch-vm")},
               "ipConfigurations": [{"properties": {"privateIPAddress": "10.0.0.4"}}]}}
    table = read(diagnostics=sent, nics=[nic], logs={"tables": [{"name": "PrimaryResult", "columns": [
        {"name": c} for c in columns], "rows": rows}]})["Who asked, last 24 hours"]["table"]["rows"]
    assert table[0][:4] == ["someone with an access key", "10.0.0.4 (vm-nic on batch-vm)", "50", "5"]
    assert table[1][0] == "not signed in" and table[1][4] == "3"


def test_how_its_set_up_is_in_words_and_never_coloured():
    found = facts(read(row=store(enablePurgeProtection=True, defaultKeyValueRevisionRetentionPeriodInSeconds=604800))[
        "How it's set up"])
    assert found["Soft delete"] == ("off: a deleted store is gone for good", None)
    assert found["Old values kept"] == ("7 days", None) and found["Tier"][0] == "Standard"
    assert all(status is None for _, status in found.values())


def test_role_assignments_azure_refuses_say_so_instead_of_nobody():
    def refused(params):
        raise ArmError("Azure returned 500: busy", 500)
    assert facts(read(assignments=refused)["Who can read its settings"])["Roles"] == ("not readable", None)
