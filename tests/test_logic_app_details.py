"""Logic Apps' Details: a workflow's failed runs with the inner action that failed (yellow while the newest run
failed), its connections (red when broken and the workflow is on), its trigger without inputs; an API connection's
status (red only when a running workflow uses it) with Azure's reason cleaned; a Standard app's runs by workflow."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import details_tab, facts_of, rid, timed_metrics

FLOW = rid("apps", "Microsoft.Logic/workflows", "orders-flow")
OFFICE = rid("apps", "Microsoft.Web/connections", "office365")
BLOB = rid("apps", "Microsoft.Web/connections", "azureblob")
EXPIRED = ("Failed to refresh access token for service: aadcertificate. Correlation Id=g-1, UTC TimeStamp=12/20/2026, Error: "
           "{\"error_description\":\"AADSTS700082: The refresh token has expired due to inactivity. Trace ID: 1\"}")


def when(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def flow(state="Enabled"):
    return {"id": FLOW, "name": "orders-flow", "type": "microsoft.logic/workflows", "location": "canadacentral", "properties": {
        "state": state,
        "parameters": {"$connections": {"value": {"office365": {"connectionId": OFFICE}, "azureblob": {"connectionId": BLOB}}}},
        "definition": {"triggers": {"Recurrence": {"type": "Recurrence", "recurrence": {"frequency": "Hour", "interval": 2},
                                                   "inputs": {"secret": "never shown"}}}}}}


def connection(cid, status, error=None):
    return {"id": cid.lower(), "name": cid.split("/")[-1], "properties": {
        "overallStatus": status, "statuses": [{"status": status, **({"error": {"message": error}} if error else {})}]}}


def run(name, status, hours):
    return {"id": f"{FLOW}/runs/{name}", "name": name, "properties": {"status": status, "startTime": when(hours=-hours)}}


ACTIONS = {"value": [{"name": "For_each", "properties": {"status": "Failed", "code": "ActionFailed", "error": {"message": "An action failed."}}},
                     {"name": "Send_email", "properties": {"status": "Failed", "code": "BadRequest", "retryHistory": [
                         {"code": "GatewayTimeout"},
                         {"code": "BadRequest", "error": {"error": {"message": "HTTP request failed: the server did not respond"}}}]}}]}


def flow_tab(row=None, runs=(), states=None, asked=None):
    def runs_answer(params):
        if asked is not None:
            asked.append(params)
        return {"value": list(runs)}
    states = states if states is not None else [connection(OFFICE, "Error", EXPIRED), connection(BLOB, "Connected")]
    return details_tab(row or flow(), {"/actions": ACTIONS, "/runs": runs_answer},
                       queries=[("microsoft.web/connections", lambda kql: states)])[0]


def test_failed_runs_name_the_inner_action_and_the_newest_failing_is_yellow():
    asked = []
    sections = flow_tab(runs=[run("3", "Failed", 1), run("2", "Succeeded", 2), run("1", "Failed", 3)], asked=asked)
    found = facts_of(sections["Runs, last 24 hours"])
    assert found["Failed runs"] == ("2 of 3, the last 60 min ago, and the newest run failed", WARNING)
    assert found["Run 60 min ago"] == ("action Send_email failed: HTTP request failed: the server did not respond", None)
    assert asked[0]["$filter"].startswith("startTime ge ") and asked[0]["$top"] == 50
    recovered = facts_of(flow_tab(runs=[run("2", "Succeeded", 1), run("1", "Failed", 3)])["Runs, last 24 hours"])
    assert recovered["Failed runs"] == ("1 of 2, the last 3 h ago, it worked since", None)
    fine = facts_of(flow_tab(runs=[run("1", "Succeeded", 1)])["Runs, last 24 hours"])
    assert fine == {"Runs": ("1 run, none failed", HEALTHY)}
    off = facts_of(flow_tab(flow("Disabled"))["Runs, last 24 hours"])
    assert off["State"] == ("turned off: its trigger doesn't fire and nothing runs", None)


def test_a_broken_connection_is_red_only_while_the_workflow_is_on_and_the_trigger_hides_inputs():
    found = facts_of(flow_tab()["Its connections (2)"])
    assert found["office365"] == ("Error: Failed to refresh access token for service: aadcertificate (AADSTS700082: The "
                                  "refresh token has expired due to inactivity)", CRITICAL)
    assert found["azureblob"] == ("Connected", HEALTHY)
    assert facts_of(flow_tab(flow("Disabled"))["Its connections (2)"])["office365"][1] is None
    gone = facts_of(flow_tab(states=[connection(BLOB, "Connected")])["Its connections (2)"])
    assert gone["office365"] == ("not found: deleted, or in a subscription you can't read", CRITICAL)
    starts = flow_tab()["How it starts"]
    assert facts_of(starts) == {"Recurrence": ("Recurrence, every 2 hours", None)}
    assert "never shown" not in str(starts)


def connection_tab(status, error, users):
    row = {"id": OFFICE, "name": "office365", "type": "microsoft.web/connections", "location": "canadacentral", "properties": {
        "overallStatus": status, "statuses": [{"status": status, **({"error": {"message": error}} if error else {})}],
        "api": {"displayName": "Office 365 Outlook"}, "changedTime": when(days=-3)}}
    return details_tab(row, {}, queries=[("microsoft.logic/workflows", lambda kql: users)])[0]


def test_an_api_connection_says_who_uses_it_and_is_red_only_when_a_running_workflow_does():
    used = connection_tab("Error", EXPIRED, [{"id": FLOW, "name": "orders-flow", "state": "Enabled"},
                                             {"id": FLOW + "2", "name": "old-flow", "state": "Disabled"}])
    status = facts_of(used["Connection"])["Status"]
    assert status[1] == CRITICAL and status[0].startswith("Error: Failed to refresh access token")
    assert "Correlation" not in status[0]
    assert facts_of(used["Used by (2)"]) == {"orders-flow": ("on", None), "old-flow": ("turned off", None)}
    leftover = connection_tab("Error", "This connection is not authenticated.", [])
    assert facts_of(leftover["Connection"])["Status"] == ("Error: This connection is not authenticated", None)
    assert facts_of(leftover["Used by (0)"])["Workflows"][0].endswith("which aren't read: if nothing uses it, it is left over")
    assert facts_of(connection_tab("Connected", None, [])["Connection"])["Status"] == ("Connected", HEALTHY)


def test_a_standard_logic_app_shows_its_workflows_runs_from_azure_monitor():
    row = {"id": rid("apps", "Microsoft.Web/sites", "orders-logic"), "name": "orders-logic", "type": "microsoft.web/sites",
           "kind": "functionapp,workflowapp", "location": "canadacentral", "properties": {"state": "Stopped"}}
    metrics = timed_metrics({("WorkflowRunsCompleted", "PT1H"): {
        ("intake", "Succeeded"): [5, 5, 0], ("intake", "Failed"): [0, 1, 2],
        ("nightly", "Succeeded"): [1, 0, 1], ("nightly", "Failed"): [1, 0, 0],
        ("quiet", "Succeeded"): [3, 3, 3]}}, dims=("workflowName", "status"))
    asked = []
    sections, _ = details_tab(row, {"/metrics": lambda params: asked.append(params["timespan"]) or metrics(params)})
    section = sections["Workflow runs, last 24 hours"]
    found = facts_of(section)
    assert found["intake"] == ("3 failed, 10 succeeded, failing in the last hour", WARNING)
    assert found["nightly"] == ("1 failed, 2 succeeded", None) and "quiet" not in found
    assert section["facts"][0]["label"] == "intake"
    start, end = (datetime.fromisoformat(t.replace("Z", "+00:00")) for t in asked[0].split("/"))
    assert end - start == timedelta(hours=24)
    quiet = timed_metrics({("WorkflowRunsCompleted", "PT1H"): {("quiet", "Succeeded"): [3, 3]}}, dims=("workflowName", "status"))
    assert facts_of(details_tab(row, {"/metrics": quiet})[0]["Workflow runs, last 24 hours"]) == {
        "Runs": ("6 across 1 workflow, none failed", HEALTHY)}


def test_a_schedule_set_by_parameters_reads_azures_evaluated_one():
    from healthconsole.core.explore.logic_app_details import _every
    defined = {"frequency": "@parameters('Frequency')", "interval": "@parameters('Interval')"}
    assert _every({"recurrence": defined, "evaluatedRecurrence": {"frequency": "Day", "interval": 1}}) == ", every 1 day"
    assert _every({"recurrence": defined}) == ", on a schedule set by the workflow's parameters"
    assert _every({"type": "Request"}) == ""
