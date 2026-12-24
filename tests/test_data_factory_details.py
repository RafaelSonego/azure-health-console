"""A Data Factory's Details: failed pipelines and the activity inside each with whose side it is, the error from its
activity log (read only when something failed), self-hosted runtimes with no node online, managed private endpoints
not approved, triggers and the factory's limits. Linked services are never read."""
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import details_tab, facts_of, rid, timed_metrics

ADF = rid("data", "Microsoft.DataFactory/factories", "etl")
PIPES = ("PipelineFailedRuns", "PT1H", "Name eq '*' and FailureType eq '*'")
STEPS = ("ActivityFailedRuns", "PT1H", "PipelineName eq '*' and Name eq '*' and ActivityType eq '*' and FailureType eq '*'")
TRIGGERS = ("TriggerFailedRuns", "PT1H", "Name eq '*'")
NODES, CPU, QUEUE = (("IntegrationRuntimeAvailableNodeNumber", "PT5M"), ("IntegrationRuntimeCpuPercentage", "PT5M"),
                     ("IntegrationRuntimeQueueLength", "PT5M"))
DIMS = {PIPES: ("Name", "FailureType"), STEPS: ("PipelineName", "Name", "ActivityType", "FailureType"), TRIGGERS: ("Name",),
        NODES: ("IntegrationRuntimeName",), CPU: ("IntegrationRuntimeName",), QUEUE: ("IntegrationRuntimeName",)}
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "ActivityRuns", "enabled": True}]}}]}
COLUMNS = ["pipeline", "activity", "kind", "code", "message", "n", "seen"]
FAILING = {PIPES: {("NightlyLoad", "UserError"): [1, 2]},
           STEPS: {("NightlyLoad", "CopyOrders", "Copy", "UserError"): [3]},
           ("PipelineSucceededRuns", "PT1H"): {(): [40]}}


def tab(metrics=None, gets=None, log_rows=(), clients=None, **props):
    row = {"id": ADF, "name": "etl", "type": "microsoft.datafactory/factories", "properties": props}
    answers = {"/diagnosticSettings": SENDS, "/providers/Microsoft.Insights/metrics": timed_metrics(metrics or {}, DIMS)}
    answers.update(gets or {})
    logs = {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in log_rows]}]}
    return details_tab(row, answers, posts={"/providers/microsoft.insights/logs": logs}, client_out=clients)[0]


def test_failed_pipelines_and_their_activities_say_whose_side_and_the_log_says_why():
    rows = [{"pipeline": "nightly-load", "activity": "copy-orders", "kind": "Copy", "code": "2200",
             "message": "The remote server returned an error: (403) Forbidden.", "n": 3, "seen": "2026-12-20T10:00:00Z"}]
    clients = []
    sections = tab(FAILING, log_rows=rows, clients=clients)
    runs = facts_of(sections["Runs, last 24 hours"])
    assert runs["Pipeline NightlyLoad"] == ("3 failed runs, the pipeline's settings or its data", WARNING)
    assert runs["Activity CopyOrders in NightlyLoad"] == ("Copy: 3 failures, the pipeline's settings or its data", WARNING)
    assert runs["Pipeline runs that succeeded"] == ("40", None)
    why = sections["Why it failed"]["table"]["rows"]
    assert why[0][:6] == ["nightly-load", "copy-orders", "Copy", "2200", "The remote server returned an error: (403) Forbidden.", "3"]
    unsent = tab(FAILING, gets={"/diagnosticSettings": {"value": []}})["Why it failed"]
    assert facts_of(unsent)["Logs"][0].startswith("not sent: the factory's diagnostic settings don't send ActivityRuns")
    quiet_clients = []
    fine = tab({("PipelineSucceededRuns", "PT1H"): {(): [40]}}, clients=quiet_clients)
    assert facts_of(fine["Runs, last 24 hours"]) == {"Failed runs": ("none (40 pipeline runs succeeded)", HEALTHY)}
    assert "Why it failed" not in fine and not quiet_clients[0].posted  # nothing failed: its logs aren't read
    idle = facts_of(tab()["Runs, last 24 hours"])
    assert idle == {"Pipeline runs": ("none in the last 24 hours", None)}
    trigger = facts_of(tab({TRIGGERS: {("hourly",): [24]}})["Runs, last 24 hours"])
    assert trigger["Trigger hourly"] == ("24 failed runs", WARNING)


def test_a_self_hosted_runtime_with_no_node_online_is_red_and_a_busy_one_yellow():
    runtimes = {"value": [{"name": "busy-ir", "properties": {"type": "SelfHosted"}},
                          {"name": "onprem-ir", "properties": {"type": "SelfHosted"}},
                          {"name": "hot-ir", "properties": {"type": "SelfHosted"}},
                          {"name": "fine-ir", "properties": {"type": "SelfHosted"}},
                          {"name": "silent-ir", "properties": {"type": "SelfHosted"}},
                          {"name": "AutoResolve", "properties": {"type": "Managed"}}]}
    metrics = {NODES: {("onprem-ir",): [2, 0], ("busy-ir",): [2], ("fine-ir",): [1], ("hot-ir",): [1]},
               CPU: {("busy-ir",): [50, 90], ("fine-ir",): [30], ("hot-ir",): [85]}, QUEUE: {("busy-ir",): [0, 6], ("fine-ir",): [0.4]}}
    section = tab(metrics, gets={"/integrationRuntimes": runtimes})["Integration runtimes (6)"]
    found = facts_of(section)
    assert found["onprem-ir"] == ("self-hosted: no node online, so activities sent to it fail", CRITICAL)
    assert found["busy-ir"] == ("self-hosted: 2 nodes online, CPU up to 90%, 6 activities waiting for a node", WARNING)
    assert found["fine-ir"] == ("self-hosted: 1 node online, CPU up to 30%", HEALTHY)
    assert found["hot-ir"] == ("self-hosted: 1 node online, CPU up to 85%", WARNING)
    assert found["silent-ir"] == ("self-hosted: no node has reported in the last 24 hours", None)
    assert found["AutoResolve"] == ("Azure-hosted", None)
    assert [f["label"] for f in section["facts"]][:3] == ["onprem-ir", "busy-ir", "hot-ir"]
    none = facts_of(tab()["Integration runtimes"])
    assert none == {"Integration runtimes": ("only Azure's default (AutoResolve)", None)}


def test_managed_private_endpoints_refused_removed_or_not_created_are_red_and_waiting_yellow():
    def endpoint(name, status, target="shopdata", group="blob", state="Succeeded"):
        return {"name": name, "properties": {"provisioningState": state, "groupId": group, "connectionState": {"status": status},
                                             "privateLinkResourceId": f"/x/storageAccounts/{target}"}}
    endpoints = {"value": [endpoint("ok", "Approved"), endpoint("waiting", "Pending"), endpoint("refused", "Rejected"),
                           endpoint("gone", "Disconnected"), {"name": "broken", "properties": {"provisioningState": "Failed",
                                                                                              "privateLinkResourceId": "/x/vaults/kv"}}]}
    section = tab(gets={"/managedPrivateEndpoints": endpoints})["Managed private endpoints (5)"]
    found = facts_of(section)
    assert found["ok"] == ("Approved to shopdata (blob)", HEALTHY)
    assert found["waiting"] == ("Pending to shopdata (blob): waiting for the target's owner to approve it, so the factory "
                                "can't reach it yet", WARNING)
    assert found["refused"][1] == CRITICAL and found["gone"][1] == CRITICAL
    assert found["broken"] == ("Failed to kv (–): Azure couldn't create it, so the factory can't reach the target", CRITICAL)
    assert [f["status"] for f in section["facts"]][:3] == [CRITICAL] * 3


def test_triggers_and_limits():
    triggers = {"value": [{"name": "hourly", "properties": {"runtimeState": "Started"}},
                          {"name": "paused", "properties": {"runtimeState": "Stopped"}}]}
    size = {("ResourceCount", "PT1H"): {(): [4900]}, ("MaxAllowedResourceCount", "PT1H"): {(): [5000]},
            ("FactorySizeInGbUnits", "PT1H"): {(): [0.5]}, ("MaxAllowedFactorySizeInGbUnits", "PT1H"): {(): [2]}}
    sections = tab(size, gets={"/triggers": triggers}, repoConfiguration={"type": "FactoryGitHubConfiguration", "repositoryName": "etl"})
    assert facts_of(sections["Triggers (2)"]) == {"Started": ("1 trigger", None), "Stopped": ("paused", None)}
    factory = facts_of(sections["Factory"])
    assert factory == {"Source control": ("GitHub, etl", None), "Entities (limit)": ("4,900 of 5,000 (98%)", CRITICAL),
                       "Size (limit)": ("0.5 of 2 GB (25%)", HEALTHY)}
