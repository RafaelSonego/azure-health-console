"""A Databricks workspace's Details: a failed workspace is red; from its logs, jobs still failing (with how the job
starts, from its own trigger), cluster changes refused (a start while already starting is normal) and access refused,
each yellow while it still happens; and its set-up in words. No logs sent: said without querying."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import details_tab, facts_of, rid

DBW = rid("data", "Microsoft.Databricks/workspaces", "shop-dbw")
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "jobs", "enabled": True}]}}]}
COLUMNS = ["part", "job", "task", "failed", "worked", "lastFail", "lastOk", "message", "state", "trigger", "action",
           "code", "recent", "area"]


def when(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def workspace(**props):
    return {"id": DBW, "name": "shop-dbw", "type": "microsoft.databricks/workspaces", "location": "canadacentral",
            "sku": {"name": "premium"}, "properties": {"provisioningState": "Succeeded", "workspaceUrl": "adb-1.azuredatabricks.net",
                                                       "managedResourceGroupId": "/subscriptions/s/resourceGroups/shop-dbw-managed",
                                                       **props}}


def tab(row=None, log_rows=(), gets=None, clients=None):
    logs = {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in log_rows]}]}
    return details_tab(row or workspace(), {"/diagnosticSettings": SENDS, **(gets or {})},
                       posts={"/providers/microsoft.insights/logs": logs}, client_out=clients)[0]


def test_jobs_still_failing_are_yellow_with_how_they_start_and_one_that_recovered_is_plain():
    rows = [{"part": "job", "job": "101", "task": "load", "failed": 24, "worked": 0, "lastFail": when(minutes=-20),
             "message": "Unable to access the notebook \"/Shared/load\""},
            {"part": "job", "job": "202", "task": "export", "failed": 2, "worked": 5, "lastFail": when(hours=-5),
             "lastOk": when(hours=-1), "message": "Workload failed, see run output for details"},
            {"part": "job", "job": "303", "task": "train", "failed": 1, "worked": 0, "lastFail": when(hours=-3), "state": "TIMEDOUT"},
            {"part": "job", "job": "404", "task": "ok", "failed": 0, "worked": 30, "lastOk": when(hours=-1)},
            {"part": "trigger", "job": "101", "trigger": "cron", "failed": 0},
            {"part": "trigger", "job": "404", "trigger": "large_file_arrival", "failed": 0}]
    section = tab(log_rows=rows)["Job runs, last 24 hours"]
    found = facts_of(section)
    assert found["Job 101, task load"] == ('24 failed runs, the last 20 min ago, started on a schedule: Unable to access the '
                                           'notebook "/Shared/load"', WARNING)
    assert found["Job 303, task train"] == ("1 failed run, the last 3 h ago, started by a person or another service (no "
                                            "schedule of its own): TIMEDOUT", WARNING)
    assert "Job 202, task export" not in found  # it succeeded since
    assert found["Runs"] == ("27 failed runs, 35 succeeded", None)
    assert [f["label"] for f in section["facts"]][:2] == ["Job 101, task load", "Job 303, task train"]
    table = section["table"]["rows"]
    assert [(r[0], r[2], r[5]) for r in table] == [("101", "on a schedule", "still failing"),
                                                   ("303", "by a person or another service (no schedule of its own)", "still failing"),
                                                   ("202", "by a person or another service (no schedule of its own)", "succeeded")]
    fine = facts_of(tab(log_rows=[rows[3]])["Job runs, last 24 hours"])
    assert fine == {"Runs": ("none failed (30 succeeded)", HEALTHY)}
    assert facts_of(tab()["Job runs, last 24 hours"]) == {"Runs": ("none in the last 24 hours", None)}


def test_a_cluster_start_while_already_starting_is_normal_and_refused_access_is_yellow_while_it_happens():
    rows = [{"part": "cluster", "action": "start", "code": 500, "failed": 24, "recent": 1, "lastFail": when(minutes=-10),
             "message": "DatabricksServiceException: INVALID_STATE: Cluster 1 is in unexpected state Pending."},
            {"part": "cluster", "action": "create", "code": 400, "failed": 2, "recent": 1, "lastFail": when(minutes=-5),
             "message": "QUOTA_EXCEEDED: vCPU quota reached"},
            {"part": "cluster", "action": "resize", "code": 400, "failed": 1, "recent": 0, "lastFail": when(hours=-6), "message": "x"},
            {"part": "refused", "area": "accounts", "action": "aadTokenLogin", "code": 401, "failed": 12, "recent": 3,
             "lastFail": when(minutes=-2)},
            {"part": "refused", "area": "unityCatalog", "action": "getTable", "code": 403, "failed": 16, "recent": 0,
             "lastFail": when(hours=-8)}]
    sections = tab(log_rows=rows)
    clusters = facts_of(sections["Clusters, last 24 hours"])
    assert clusters["start answered 500"] == ("24 times, the last 10 min ago: the cluster was already starting or stopping "
                                              "(normal)", None)
    assert clusters["create answered 400"] == ("2 times, the last 5 min ago: QUOTA_EXCEEDED: vCPU quota reached", WARNING)
    assert clusters["resize answered 400"][1] is None  # not in the last hour
    refused = facts_of(sections["Refused access, last 24 hours"])
    assert refused["Unity Catalog: getTable"] == ("16 times denied (403), the last 8 h ago", None)
    assert refused["Sign-in: aadTokenLogin"] == ("12 times not signed in (401), the last 2 min ago", WARNING)
    quiet = tab()
    assert facts_of(quiet["Clusters, last 24 hours"]) == {"Cluster changes": ("none failed", HEALTHY)}
    assert facts_of(quiet["Refused access, last 24 hours"]) == {"Sign-ins and permissions": ("nothing refused", HEALTHY)}


def test_no_logs_sent_says_so_without_querying_and_a_failed_workspace_is_red():
    clients = []
    sections = tab(workspace(provisioningState="Failed"), gets={"/diagnosticSettings": {"value": []}}, clients=clients)
    assert facts_of(sections["Job runs, clusters and access, last 24 hours"])["Logs"][0].startswith("not sent: ")
    assert not clients[0].posted and "Job runs, last 24 hours" not in sections
    assert facts_of(sections["Workspace"])["State"][1] == CRITICAL
    assert facts_of(tab()["Workspace"])["State"] == ("Succeeded", None)


def test_set_up_in_words():
    row = workspace(requiredNsgRules="NoAzureDatabricksRules", accessConnector={
        "id": rid("data", "Microsoft.Databricks/accessConnectors", "shop-ac"), "identityType": "SystemAssigned"},
        enhancedSecurityCompliance={"complianceSecurityProfile": {"value": "Enabled"}},
        parameters={"customVirtualNetworkId": {"value": rid("net", "Microsoft.Network/virtualNetworks", "shop-vnet")},
                    "customPublicSubnetName": {"value": "dbw-host"}, "customPrivateSubnetName": {"value": "dbw-container"},
                    "enableNoPublicIp": {"value": True}, "requireInfrastructureEncryption": {"value": True},
                    "storageAccountName": {"value": "dbstorageabc"}, "storageAccountSkuName": {"value": "Standard_GRS"}})
    found = facts_of(tab(row)["How it's set up"])
    assert found["Network"] == ("in your VNet shop-vnet, subnets dbw-host (host) and dbw-container (container)", None)
    assert found["Cluster public IPs"] == ("none (secure cluster connectivity)", None)
    assert found["Network security group rules"] == ("none from Azure: only through private endpoints", None)
    assert found["Unity Catalog access"] == ("through shop-ac (SystemAssigned)", None)
    assert found["Infrastructure encryption"] == ("on", None) and found["Enhanced security"] == ("Enabled", None)
    assert found["Managed resource group"] == ("shop-dbw-managed", None)
    assert found["Its storage (DBFS)"] == ("dbstorageabc (Standard_GRS)", None)
    plain = facts_of(tab()["How it's set up"])
    assert plain["Network"] == ("Azure's own network (not VNet-injected)", None)
    assert plain["Cluster public IPs"] == ("each node has one", None) and plain["Unity Catalog access"] == ("no access connector", None)
