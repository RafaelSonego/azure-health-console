"""A Stream Analytics job's and an AI Search service's Details: state, what's failing now, what they point at, and
what Azure guarantees."""
from healthconsole.core.explore import details
from healthconsole.core.model import CRITICAL, HEALTHY, INFO, WARNING
from tests.conftest import FakeClient, monitor
from tests.test_appconfig_details import facts, hourly
from tests.test_monitoring_details import rid

JOB = rid("Microsoft.StreamAnalytics/streamingjobs", "orders")
SEARCH = rid("Microsoft.Search/searchServices", "shop-search")
EVENT_HUB = {"name": "in", "properties": {"type": "Stream", "datasource": {"type": "Microsoft.ServiceBus/EventHub",
             "properties": {"serviceBusNamespace": "ns", "eventHubName": "orders", "sharedAccessPolicyName": "secret-policy"}}}}
SQL = {"name": "out", "properties": {"datasource": {"type": "Microsoft.Sql/Server/Database", "properties": {
    "server": "sql1", "database": "db", "table": "t", "user": "admin-user"}}}}


def shown(row, gets):
    client = FakeClient([row], gets, query_handlers=[("tolower(id) ==", lambda kql: [row])])
    out = details.details(client, row["id"])
    return {s["title"]: s for s in out["sections"]}


def job(state, inputs=(EVENT_HUB,), outputs=(SQL,), metrics=None):
    row = {"id": JOB, "name": "orders", "type": "microsoft.streamanalytics/streamingjobs", "properties": {"jobState": state}}
    expanded = {"properties": {"jobState": state, "inputs": list(inputs), "outputs": list(outputs),
                               "transformation": {"properties": {"streamingUnits": 3, "query": "SELECT secret-query"}}}}
    return shown(row, {"/providers/Microsoft.Insights/metrics": monitor(metrics or {}), JOB: expanded})


def test_a_job_failed_or_degraded_is_red_and_one_stopped_with_somewhere_to_write_is_a_yellow_setting():
    assert facts(job("Failed")["Job"])["State"][1] == CRITICAL
    assert facts(job("Degraded")["Job"])["State"][1] == CRITICAL
    assert facts(job("Running")["Job"])["State"] == ("running", HEALTHY)
    stopped = job("Stopped")["Job"]["facts"][0]
    assert stopped["status"] == WARNING and stopped.get("setting") is True
    assert facts(job("Stopped", outputs=())["Job"])["State"] == (
        "stopped: it processes nothing (it has nowhere to read or write)", None)
    never = job("Created", outputs=())
    assert facts(never["Job"])["State"] == ("created, never started", INFO) and "Last 24 hours" not in never
    assert facts(never["Outputs"])["Outputs"] == ("none: the job has nothing to write to", INFO)


def test_inputs_and_outputs_name_only_what_they_point_at():
    found = job("Running")
    assert facts(found["Inputs (1)"])["in"][0] == "Event Hub: ns, orders (stream)"
    assert facts(found["Outputs (1)"])["out"][0] == "SQL database: sql1, db, t"
    assert "secret-policy" not in str(found) and "admin-user" not in str(found) and "secret-query" not in str(found)


def test_errors_and_a_backlog_are_yellow_only_in_the_last_hour():
    metrics = {("Errors", None): hourly(({}, [0] * 23 + [4])),
               ("ConversionErrors", None): hourly(({}, [6] + [0] * 23)),
               ("InputEventsSourcesBacklogged", None): hourly(({}, [0] * 23 + [1])),
               ("ResourceUtilization", None): hourly(({}, [50] * 23 + [97]))}
    day = facts(job("Running", metrics=metrics)["Last 24 hours"])
    assert day["Runtime errors"] == ("4 in 24 h, 4 in the last hour: events it failed to process", WARNING)
    assert day["Events it couldn't convert"][1] is None and day["Input it couldn't read"] == ("none", HEALTHY)
    assert day["Inputs falling behind"][1] == WARNING
    assert day["Streaming units used, highest"] == ("97% in 24 h, 97% in the last hour", CRITICAL)


def search(replicas=1, tier="standard", status="running", links=(), metrics=None, **props):
    row = {"id": SEARCH, "name": "shop-search", "type": "microsoft.search/searchservices", "sku": {"name": tier},
           "properties": {"status": status, "replicaCount": replicas, "partitionCount": 1, **props}}
    return shown(row, {"/providers/Microsoft.Insights/metrics": monitor(metrics or {}),
                       "/sharedPrivateLinkResources": {"value": list(links)}})


def test_search_replicas_say_what_azure_guarantees_and_one_replica_is_a_yellow_setting():
    one = search(1)["Service"]["facts"]
    replicas = next(f for f in one if f["label"] == "Replicas and partitions")
    assert replicas["status"] == WARNING and replicas.get("setting") is True
    assert facts(search(2)["Service"])["Replicas and partitions"] == (
        "2 replica(s), 1 partition(s): queries have an SLA, updates don't: Azure guarantees updates from 3 replicas", None)
    assert facts(search(3)["Service"])["Replicas and partitions"][0].endswith("queries and updates have an SLA")
    assert facts(search(tier="free")["Service"])["Replicas and partitions"][0] == "shared: the Free tier has no SLA"
    assert facts(search(status="degraded", statusDetails="a partition is offline")["Service"])["Status"] == (
        "degraded: some queries or updates may fail (a partition is offline)", CRITICAL)


def test_throttled_queries_are_yellow_in_the_last_hour_and_red_from_five_percent():
    def throttled(values):
        return facts(search(metrics={("ThrottledSearchQueriesPercentage", None): hourly(({}, values))})[
            "Queries, last 24 hours"])["Throttled queries"]
    assert throttled([0] * 23 + [2])[1] == WARNING
    assert throttled([0] * 23 + [6])[1] == CRITICAL
    assert throttled([9] + [0] * 23)[1] is None
    assert throttled([0] * 24) == ("none", HEALTHY)


def test_a_shared_private_link_not_approved_is_red():
    links = [{"name": "ok", "properties": {"status": "Approved", "groupId": "blob", "privateLinkResourceId": "/x/store"}},
             {"name": "waiting", "properties": {"status": "Pending", "groupId": "sqlServer", "privateLinkResourceId": "/x/sql"}}]
    found = facts(search(links=links)["Shared private links (2)"])
    assert found["ok"] == ("Approved: to store (blob)", HEALTHY)
    assert found["waiting"] == ("Pending: to sql (sqlServer): indexers can't reach that data source through it", CRITICAL)
    assert "Shared private links" not in " ".join(search())


def test_streaming_units_are_coloured_by_the_last_hour_not_an_earlier_peak():
    earlier = {("ResourceUtilization", None): hourly(({}, [99] + [40] * 23))}
    assert facts(job("Running", metrics=earlier)["Last 24 hours"])["Streaming units used, highest"] == (
        "99% in 24 h, 40% in the last hour", HEALTHY)
