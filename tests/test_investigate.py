import re
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

from tests.conftest import SUB, FakeClient
from healthconsole.core import config
from healthconsole.core.arm import AccessDenied, ArmError
from healthconsole.core.explore import activity, aks, kube
from healthconsole.core.investigate import gateway, pod, source
from healthconsole.core.investigate.appinsights import AppInsightsSource
from healthconsole.web import create_blueprint

APP = f"/subscriptions/{SUB}/resourceGroups/shop/providers/microsoft.insights/components/shop-appi"
APIM_AI = f"/subscriptions/{SUB}/resourceGroups/edge/providers/microsoft.insights/components/edge-appi"
APIM = f"/subscriptions/{SUB}/resourceGroups/edge/providers/Microsoft.ApiManagement/service/edge-apim"
AKS = f"/subscriptions/{SUB}/resourceGroups/shop/providers/Microsoft.ContainerService/managedClusters/shop-aks"
AKS2 = f"/subscriptions/{SUB}/resourceGroups/shop/providers/Microsoft.ContainerService/managedClusters/other-aks"
AT = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1)
AT_Z = AT.strftime("%Y-%m-%dT%H:%M:%SZ")
TRACE = "0af7651916cd43dd8448eb211c80319c"


def table(columns, rows):
    return {"tables": [{"columns": [{"name": c} for c in columns], "rows": rows}]}


SPAN_COLUMNS = ["time", "kind", "name", "role", "instance", "success", "duration_ms", "code", "target", "message",
                "stack", "severity", "id", "parent"]


class Insights(FakeClient):
    """Answers App Insights `/query` GETs per component."""

    def __init__(self, answers, deny=(), **kwargs):
        super().__init__(**kwargs)
        self.answers, self.deny, self.sent = answers, deny, []

    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        if path.endswith("/query"):
            component = path[: -len("/query")]
            self.sent.append((component, params["query"], params["timespan"]))
            if component in self.deny:
                raise AccessDenied(path)
            return self.answers(component, params["query"])
        return super().get(path, api_version, params, tolerate, timeout)


def test_a_trace_is_read_in_the_app_and_the_gateway_component_as_one_tree():
    def answers(component, kql):
        if component == APIM_AI:
            return table(SPAN_COLUMNS, [["2026-11-11T10:00:00.000Z", "request", "GET /shop/orders", "edge-apim", "gw-1",
                                         "False", 812.0, "500", "https://edge/shop/orders", "", "", None, "g1", TRACE]])
        return table(SPAN_COLUMNS, [
            ["2026-11-11T10:00:00.050Z", "request", "GET /orders", "orders", "orders-7d9f-abcde", "False", 760.0, "500",
             "http://orders/orders", "", "", None, "r1", "g1"],
            ["2026-11-11T10:00:00.300Z", "exception", "DbError", "orders", "orders-7d9f-abcde", "False", None, "", "",
             "timeout", "x" * 9000, 3, "e1", "r1"]])

    client = Insights(answers)
    data = AppInsightsSource(client, APP, also=[APIM_AI, APP]).trace(TRACE, AT)
    assert [c for c, _, _ in client.sent] == [APP, APIM_AI]  # the app itself isn't read twice
    assert all(f'operation_Id == "{TRACE}"' in kql for _, kql, _ in client.sent)
    spans = data["rows"]
    assert [s["kind"] for s in spans] == ["request", "request", "exception"]
    assert [s["depth"] for s in spans] == [0, 1, 2] and spans[0]["gateway"] and not spans[1]["gateway"]
    assert spans[1]["offset_ms"] == 50 and spans[2]["severity"] == "Error" and len(spans[2]["stack"]) == 8000
    start, end = client.sent[0][2].split("/")
    assert start < AT.strftime("%Y-%m-%dT%H:%M:%SZ") < end


def test_a_gateway_without_access_fails_alone():
    client = Insights(lambda c, q: table(SPAN_COLUMNS, []), deny=(APIM_AI,))
    data = AppInsightsSource(client, APP, also=[APIM_AI]).trace(TRACE)
    assert data["rows"] == [] and len(data["errors"]) == 1 and "edge-appi" in data["errors"][0]


def test_samples_quote_what_the_page_sends_and_failed_only_by_default():
    client = Insights(lambda c, q: table(["time", "trace_id"], []))
    ai = AppInsightsSource(client, APP)
    ai.samples('GET /x" | take 1 //', "orders", "1h")
    ai.samples("GET /x", "orders", "1h", failed=False)
    first, second = client.sent[0][1], client.sent[1][1]
    assert 'operation_Name == "GET /x\\" | take 1 //"' in first and "success == false" in first
    assert "success == false" not in second


def test_search_filters_text_and_severity_and_names_levels():
    client = Insights(lambda c, q: table(["time", "kind", "severity", "message"], [["t", "trace", 2, "slow db"]]))
    data = AppInsightsSource(client, APP).search("slow", "2", "6h")
    kql = client.sent[0][1]
    assert 'message contains "slow"' in kql and "severity >= 2" in kql and data["rows"][0]["severity"] == "Warning"
    assert "where" not in AppInsightsSource(client, APP).search_queries("", "", "1h")[0]["query"].split("|", 3)[-1]


def test_operations_add_the_failure_rate():
    client = Insights(lambda c, q: table(["operation", "role", "total", "failed", "codes", "last_seen"],
                                         [["GET /orders", "orders", 200, 50, '["500"]', "t"]]))
    row = AppInsightsSource(client, APP).operations("1h")["rows"][0]
    assert row["failed_pct"] == 25.0 and row["codes"] == ["500"]


def test_exceptions_are_grouped_by_type_with_the_latest_trace_and_a_short_message():
    client = Insights(lambda c, q: table(["type", "operation", "role", "total", "last_seen", "trace_id", "instance", "message"],
                                         [["System.TimeoutException", "SyncJob", "jobs", 240, "t", TRACE, "host-1", "x" * 900]]))
    data = AppInsightsSource(client, APP).exceptions("24h")
    row, kql = data["rows"][0], client.sent[0][1]
    assert kql.startswith("exceptions") and "arg_max(timestamp, operation_Id" in kql and "by type" in kql
    assert row["trace_id"] == TRACE and row["total"] == 240 and len(row["message"]) == 300
    assert data["queries"][0]["query"] == kql


def test_no_query_names_a_column_time_or_kind_which_the_endpoint_rejects():
    source = AppInsightsSource(Insights(lambda c, q: table([], [])), APP)
    queries = [*source.operations_queries("1h"), *source.exceptions_queries("1h"), *source.dependencies_queries("1h"),
               *source.samples_queries("GET /", "api", "1h"), *source.trace_queries(TRACE, AT),
               *source.search_queries("x", "2", "1h")]
    for query in queries:
        assert not re.search(r"\b(time|kind)\b", query["query"]), query["query"]


def test_rows_get_time_and_kind_back():
    client = Insights(lambda c, q: table(["timestamp", "span_kind", "message"], [["t", "trace", "hello"]]))
    row = AppInsightsSource(client, APP).search("", "", "1h")["rows"][0]
    assert row["time"] == "t" and row["kind"] == "trace" and "timestamp" not in row


@pytest.mark.parametrize("bad", ["", "short", "abc' or 1==1", "x" * 65])
def test_trace_ids_are_checked(bad):
    with pytest.raises(ValueError):
        AppInsightsSource(Insights(lambda c, q: {}), APP).trace_queries(bad)


def test_tree_survives_parent_loops():
    spans = source.tree([{"time": "2026-11-11T10:00:00Z", "id": "a", "parent": "b"},
                         {"time": "2026-11-11T10:00:01Z", "id": "b", "parent": "a"}])
    assert len(spans) == 2 and all(s["depth"] <= 8 for s in spans)


# ---------------------------------------------------------------- the gateway

def test_gateways_say_where_each_service_logs():
    client = FakeClient(
        query_handlers=[("apimanagement", lambda kql: [{"id": APIM, "name": "edge-apim", "resourceGroup": "edge",
                                                        "subscriptionId": SUB}])],
        gets={"/loggers": {"value": [
            {"properties": {"loggerType": "applicationInsights", "resourceId": APIM_AI}},
            {"properties": {"loggerType": "applicationInsights", "credentials": {"instrumentationKey": "{{k}}"}}},
            {"properties": {"loggerType": "azureEventHub"}}]},
              "/diagnosticSettings": {"value": [{"properties": {
                  "workspaceId": "/w", "logAnalyticsDestinationType": "Dedicated",
                  "logs": [{"category": "GatewayLogs", "enabled": True}]}}]}})
    found = gateway.gateways(client, [SUB])["gateways"][0]
    assert found["components"] == [APIM_AI] and found["unnamed_loggers"] == 1
    assert found["workspace"] and found["dedicated"]


def test_gateway_without_workspace_logs():
    client = FakeClient(gets={"/loggers": {"value": []}, "/diagnosticSettings": {"value": [{"properties": {
        "workspaceId": "/w", "logs": [{"category": "WebSocketConnectionLogs", "enabled": True}]}}]}})
    assert gateway._workspace_logs(client, APIM) == (False, False)


def test_the_audit_group_alone_is_not_gateway_logs():
    client = FakeClient(gets={"/diagnosticSettings": {"value": [{"properties": {
        "workspaceId": "/w", "logs": [{"categoryGroup": "audit", "enabled": True}]}}]}})
    assert gateway._workspace_logs(client, APIM) == (False, False)


def test_gateway_logs_fall_back_to_azure_diagnostics(monkeypatch):
    sent = []

    def resource_logs(client, rid, kql, timespan):
        sent.append(kql)
        if kql.startswith("ApiManagementGatewayLogs"):
            raise ArmError("Failed to resolve table")
        return [{"Url": "https://edge/shop/orders/7", "ResponseCode": 500}]

    monkeypatch.setattr(aks, "resource_logs", resource_logs)
    data = gateway.logs(FakeClient(), APIM, AT, "/orders/7")
    assert data["table"] == "AzureDiagnostics" and data["probable"] and len(data["rows"]) == 1
    assert all('contains "/orders/7"' in kql for kql in sent)
    with pytest.raises(ValueError):
        gateway.log_queries(APIM, AT, "orders\" | take 1")

    sent.clear()  # known to log to AzureDiagnostics: the empty dedicated table isn't asked
    assert gateway.logs(FakeClient(), APIM, AT, "/orders/7", dedicated=False)["table"] == "AzureDiagnostics"
    assert len(sent) == 1 and sent[0].startswith("AzureDiagnostics")


# ---------------------------------------------------------------- the pod

def test_the_pod_is_found_in_the_cluster_that_ran_it(monkeypatch):
    def resource_logs(client, rid, kql, timespan):
        if rid == AKS2:
            raise ArmError("no workspace")
        return [{"Name": "orders-7d9f-abcde", "Namespace": "shop", "PodStatus": "Running", "ContainerRestartCount": 3}]

    monkeypatch.setattr(aks, "resource_logs", resource_logs)
    client = FakeClient(query_handlers=[("managedclusters", lambda kql: [
        {"id": AKS2, "name": "other-aks"}, {"id": AKS, "name": "shop-aks"}])])
    data = pod.find(client, [SUB], "orders-7d9f-abcde", AT)
    assert data["found"]["cluster_id"] == AKS and data["found"]["namespace"] == "shop" and data["found"]["restarts"] == 3
    assert any("other-aks" in n for n in data["notes"]) and len(data["clusters"]) == 2
    with pytest.raises(ValueError):
        pod.find(client, [SUB], "Not A Pod!", AT)


def test_changes_keep_the_hours_before_the_request(monkeypatch):
    before, long_before = AT - timedelta(hours=1), AT - timedelta(hours=9)
    monkeypatch.setattr(activity, "activity", lambda client, rid, hours: {
        "changes": [{"at": before.isoformat()}, {"at": long_before.isoformat()}],
        "operations": [{"at": before.strftime("%Y-%m-%dT%H:%M:%S.1234567Z")}], "errors": []})
    monkeypatch.setattr(aks, "resource_logs", lambda *a: [{"Reason": "BackOff"}])
    data = pod.changes(FakeClient(), AKS, AT, "shop")
    assert len(data["changes"]) == 1 and len(data["operations"]) == 1 and data["events"] == [{"Reason": "BackOff"}]
    assert "Namespace == \"shop\"" in data["event_query"]


class Kube:
    def __init__(self, text):
        self.text, self.params = text, None

    def get(self, path, params=None, raw=False):
        self.params = params
        return self.text


def test_pod_logs_at_a_minute_from_the_api_keep_only_that_window(monkeypatch):
    inside = (AT + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")
    after = (AT + timedelta(minutes=9)).strftime("%Y-%m-%dT%H:%M:%S")
    k = Kube(f"{inside}.1Z boom\n{after}.1Z later")
    monkeypatch.setattr(kube, "client_for", lambda *a: k)
    data = aks.logs(FakeClient(), AKS, "shop", "orders-1", around=AT)
    assert data == {"source": "kubernetes", "lines": [f"{inside}.1Z boom"]}
    assert k.params["timestamps"] == "true" and "tailLines" not in k.params and k.params["sinceTime"] < inside


def test_pod_logs_at_a_minute_fall_back_to_container_insights(monkeypatch):
    monkeypatch.setattr(kube, "client_for", lambda *a: Kube(""))
    sent = []
    monkeypatch.setattr(aks, "resource_logs", lambda client, rid, kql, span: sent.append((kql, span)) or [])
    data = aks.logs(FakeClient(), AKS, "shop", "orders-1", around=AT)
    assert data["source"] == "container insights" and "within 2 minutes" in data["error"]
    assert "TimeGenerated between" in sent[0][0] and "ago(30m)" not in sent[0][0] and "/" in sent[0][1]


# ---------------------------------------------------------------- the web layer

@pytest.fixture
def web():
    client = Insights(lambda c, q: table(SPAN_COLUMNS, []), query_handlers=[
        ("microsoft.insights/components", lambda kql: [{"id": APP, "name": "shop-appi", "resourceGroup": "shop",
                                                       "subscriptionId": SUB}])])
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, config.load("/nonexistent"), authorize=lambda: None))
    return app.test_client(), client


def test_routes_check_their_inputs_and_say_why(web):
    http, _ = web
    cases = [("/api/investigate/trace?component=/subscriptions/x/evil&trace=" + TRACE, "component must be"),
             (f"/api/investigate/trace?component={APP}&trace=bad'", "trace must be"),
             (f"/api/investigate/trace?component={APP}&trace={TRACE}&at=yesterday", "ISO time"),
             (f"/api/investigate/operations?component={APP}&window=2d", "window must be"),
             (f"/api/investigate/exceptions?component={APP}&window=2d", "window must be"),
             (f"/api/investigate/dependencies?component={APP}&window=2d", "window must be"),
             ("/api/investigate/recent-changes?id=/subscriptions/x/evil", "resource IDs"),
             (f"/api/investigate/gateway-logs?id={AKS}&at={AT_Z}", "API Management"),
             ("/api/investigate/components", "subscription"),
             ("/api/investigate/measure", "component IDs"),
             ("/api/investigate/measure?id=/subscriptions/x/evil", "component IDs"),
             ("/api/investigate/measure?" + "&".join(f"id={APP}{i}" for i in range(26)), "component IDs")]
    for url, why in cases:
        reply = http.get(url)
        assert reply.status_code == 400 and why in reply.get_json()["error"], url


def test_api_management_finds_its_component_by_its_loggers():
    other = APIM_AI.replace("edge-appi", "edge-other-appi") if "edge-appi" in APIM_AI else APIM_AI + "x"
    loggers = {"value": [{"properties": {"loggerType": "applicationInsights", "resourceId": APIM_AI}},
                         {"properties": {"loggerType": "applicationInsights", "resourceId": other}}]}
    client = FakeClient(gets={"/loggers": loggers})
    found = gateway.link(client, APIM)
    assert found["how"] == "logger" and found["component_id"] == APIM_AI and len(found["candidates"]) == 2
    assert gateway.link(client, APIM, other)["how"] == "picked"
    assert gateway.link(client, APIM, APP)["how"] == "logger"  # a pick it doesn't log to is ignored
    assert gateway.link(FakeClient(gets={"/loggers": {"value": []}}), APIM)["gateway"] is True


def test_overview_line_reads_the_last_hour_of_a_gateway_component():
    loggers = {"value": [{"properties": {"loggerType": "applicationInsights", "resourceId": APIM_AI}}]}
    metrics = {"value": [{"name": {"value": "requests/failed"}, "timeseries": [{"data": [{"count": 1}, {"count": 7}]}]}]}
    client = FakeClient(gets={"/loggers": loggers, "/metrics": metrics})
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, config.load("/nonexistent"), authorize=lambda: None))
    data = app.test_client().get(f"/api/explore/appinsights-now?id={APIM}").get_json()
    assert data["available"] and data["component_id"] == APIM_AI and data["link"]["how"] == "logger"
    assert data["now"]["failed"] == 7 and data["now"]["trend"] == [1, 7] and "roles" not in data


def test_routes_answer_with_their_queries(web):
    http, client = web
    reply = http.get(f"/api/investigate/trace?component={APP}&also={APIM_AI}&trace={TRACE}&at={AT_Z}")
    assert reply.status_code == 200 and len(reply.get_json()["queries"]) == 2
    assert {c for c, _, _ in client.sent} == {APP, APIM_AI}
    found = http.get(f"/api/investigate/components?subscription={SUB}").get_json()
    assert found["components"][0]["name"] == "shop-appi"


def split_series(*code_counts):
    return {"value": [{"name": {"value": "requests/failed"}, "timeseries": [
        {"metadatavalues": [{"name": {"value": "request/resultCode"}, "value": code}], "data": [{"count": n}]}
        for code, n in code_counts]}]}


def test_server_errors_count_only_5xx_and_ask_for_the_result_code_split():
    from healthconsole.core.explore import appinsights as ai
    sent = []
    client = FakeClient(gets={"/metrics": lambda params: sent.append(params) or split_series(("500", 30), ("503", 12), ("404", 900))})
    assert ai.server_errors(client, [{"id": APP}]) == {APP: (42, None, {"500": 30, "503": 12, "404": 900})}
    assert sent[0]["$filter"] == "request/resultCode eq '*'" and sent[0]["metricnames"] == "requests/failed"


def test_buckets_keep_the_last_24_hours_as_a_trend():
    from healthconsole.core.explore import appinsights as ai
    counts = ai._buckets({"value": [{"name": {"value": "requests/failed"},
                                     "timeseries": [{"data": [{"count": n} for n in range(169)]}]}]})
    assert counts["requests/failed"] == (168, 0) and counts["trend"]["requests/failed"] == list(range(145, 169))


def test_quiet_components_sort_by_5xx_with_their_share_of_scope(monkeypatch):
    big, small = APP.replace("shop-appi", "edge-appi"), APP
    client = FakeClient(query_handlers=[("microsoft.insights/components", lambda kql: [
        {"id": small, "name": "shop-appi"}, {"id": big, "name": "edge-appi"}])])
    from healthconsole.core import investigate
    from healthconsole.core.explore import appinsights as ai
    steady = {"requests/count": (1000, 1000), "requests/failed": (3, 4), "exceptions/count": (0, 0),
              "trend": {"requests/failed": [4, 3]}}  # under failed_min: quiet
    monkeypatch.setattr(ai, "last_hour", lambda c, rows: [(r, steady, None) for r in rows])
    monkeypatch.setattr(ai, "server_errors", lambda c, rows: {small: (10, None, {"500": 10}), big: (30, None, {"502": 30})})
    found = investigate.components(client, [SUB])
    assert [c["name"] for c in found["components"]] == ["edge-appi", "shop-appi"]
    assert [c["share"] for c in found["components"]] == [75.0, 25.0] and found["components"][0]["status"] is None
    assert found["components"][0]["trend"] == [4, 3]


def test_an_unreadable_5xx_split_leaves_the_column_empty_and_says_so(monkeypatch):
    client = FakeClient(query_handlers=[("microsoft.insights/components", lambda kql: [{"id": APP, "name": "shop-appi"}])])
    from healthconsole.core import investigate
    from healthconsole.core.explore import appinsights as ai
    monkeypatch.setattr(ai, "last_hour", lambda c, rows: [(r, {}, None) for r in rows])
    monkeypatch.setattr(ai, "server_errors", lambda c, rows: {APP: (None, ArmError("400"), {})})
    found = investigate.components(client, [SUB])
    assert found["components"][0]["server_errors"] is None and "5xx count couldn't be read" in found["notes"][0]


def test_dependencies_keep_one_failed_trace_and_the_failure_rate():
    client = Insights(lambda c, q: table(["type", "target", "role", "total", "failed", "codes", "p95_ms", "last_seen", "trace_ids"],
                                         [["SQL", "db.example", "api", 200, 50, '["-2"]', 900, "t", f'["{TRACE}"]']]))
    data = AppInsightsSource(client, APP).dependencies("6h")
    row = data["rows"][0]
    assert row["trace_id"] == TRACE and row["failed_pct"] == 25.0 and row["codes"] == ["-2"] and "trace_ids" not in row
    assert client.sent[0][1].startswith("dependencies") and "where failed > 0" in client.sent[0][1]


def test_recent_changes_read_every_target_in_their_subscriptions():
    from datetime import datetime, timedelta, timezone
    other = f"/subscriptions/{'1' * 8}-1111-1111-1111-{'1' * 12}/resourceGroups/web/providers/Microsoft.Web/sites/shop-api"
    recent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    seen = {}
    client = FakeClient(query_handlers=[("resourcechanges", lambda kql: seen.update(kql=kql) or [
        {"at": recent, "target": other.lower(), "change": "Update", "by": "someone", "client": "portal",
         "changes": {"sku.capacity": {"previousValue": "3", "newValue": "4"}, "tags.x": {}}}])])
    from healthconsole.core import investigate
    found = investigate.recent_changes(client, [APP, other, APP.upper()], "6h")
    assert found["hours"] == 7 and "ago(336h)" in seen["kql"] and APP.lower() in seen["kql"] and other.lower() in seen["kql"]
    row = found["rows"][0]
    assert row["name"] == "shop-api" and found["before"] is None
    assert row["fields"] == [{"name": "sku.capacity", "before": "3", "after": "4"}, {"name": "tags.x", "before": "", "after": ""}]


def test_an_empty_window_says_when_the_last_change_was():
    from datetime import datetime, timedelta, timezone
    from healthconsole.core import investigate
    old = lambda hours: (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()  # noqa: E731
    client = FakeClient(query_handlers=[("resourcechanges", lambda kql: [
        {"at": old(7), "target": APP.lower(), "change": "Update", "changes": {"sku.capacity": {"previousValue": 4, "newValue": 3}}},
        {"at": old(30), "target": APP.lower(), "change": "Update", "changes": {}}])])
    found = investigate.recent_changes(client, [APP], "1h")
    assert found["rows"] == [] and found["before"]["fields"] == [{"name": "sku.capacity", "before": "4", "after": "3"}]
    day = investigate.recent_changes(client, [APP], "24h")
    assert len(day["rows"]) == 1 and day["rows"][0]["fields"][0]["after"] == "3" and day["before"]["fields"] == []


@pytest.mark.parametrize("ids,window", [([], "1h"), (["/subscriptions/x/evil"], "1h"), ([APP], "2d")])
def test_recent_changes_check_their_inputs(ids, window):
    from healthconsole.core import investigate
    with pytest.raises(ValueError):
        investigate.recent_changes(FakeClient(), ids, window)


def test_the_start_list_puts_the_failing_app_first_with_its_last_hour(monkeypatch):
    quiet = APP.replace("shop-appi", "a-quiet-appi")
    client = FakeClient(query_handlers=[
        ("microsoft.web/sites", lambda kql: [{"name": "shop-api", "tags": {f"hidden-link:{APP}": "Resource"}}]),
        ("microsoft.insights/components", lambda kql: [{"id": quiet, "name": "a-quiet-appi"}, {"id": APP, "name": "shop-appi"}])])
    from healthconsole.core import investigate
    from healthconsole.core.explore import appinsights as ai
    counts = {APP: {"requests/count": (400, 380), "requests/failed": (40, 2), "exceptions/count": (50, 5)},
              quiet: {"requests/count": (10, 10), "requests/failed": (0, 0), "exceptions/count": (0, 0)}}
    monkeypatch.setattr(ai, "last_hour", lambda c, rows: [(r, counts[r["id"]], None) for r in rows])
    found = investigate.components(client, [SUB])["components"]
    assert [c["name"] for c in found] == ["shop-appi", "a-quiet-appi"]
    first = found[0]
    assert first["status"] == "critical" and first["failed_pct"] == 10.0 and first["week"]["failed_pct"] == 0.5
    assert first["causes"] == ["failed", "exceptions", "up", "exceptions_up"]
    assert first["apps"] == ["shop-api"] and found[1]["status"] is None and found[1]["causes"] == []


def test_each_component_keeps_its_failed_requests_by_code_with_cut_short_ones(monkeypatch):
    from healthconsole.core.explore import appinsights as ai
    cut = "0 [not sent in full (see exception telemetries)]"
    client = FakeClient(gets={"/metrics": lambda params: split_series(("502", 8), (cut, 3), ("404", 90))})
    fives, error, codes = ai.server_errors(client, [{"id": APP}])[APP]
    assert (fives, error, codes) == (8, None, {"502": 8, cut: 3, "404": 90})  # code 0 isn't counted as 5xx

    from healthconsole import core
    found_client = FakeClient(query_handlers=[("microsoft.insights/components", lambda kql: [{"id": APP, "name": "shop-appi"}])])
    monkeypatch.setattr(core.investigate, "_apps", lambda c, s: {})
    monkeypatch.setattr(ai, "last_hour", lambda c, rows: [(r, {}, None) for r in rows])
    monkeypatch.setattr(ai, "server_errors", lambda c, rows: {APP: (8, None, {"502": 8, cut: 3})})
    assert core.investigate.components(found_client, [SUB])["components"][0]["codes"] == {"502": 8, cut: 3}


def test_codes_give_each_code_its_share_and_its_own_busiest_endpoints():
    from healthconsole.core.explore import appinsights as ai
    from healthconsole.core.investigate.appinsights import CODES, CUT_REASONS
    cut = "0 [not sent in full (see exception telemetries)]"
    cols = ["code", "operation", "role", "failed", "last_seen", "code_failed", "trace_id", "endpoints"]

    def answer(c, q):
        if q == CODES:  # one pass: totals rows carry code_failed, endpoint rows don't
            assert "materialize(" in q and "row_number(1, prev(code) != code)" in q
            return table(cols, [["404", "GET /a", "api", 60, "x", None, None, None], ["404", "GET /b", "api", 20, "y", None, None, None],
                                ["502", "POST /pay", "api", 10, "z", None, None, None],
                                ["404", None, None, None, "t1", 80, "t404", 7], ["502", None, None, None, "t2", 10, "t502", 1],
                                [cut, None, None, None, "t3", 10, "tcut", 1]])
        assert q == CUT_REASONS and "resultCode has 'not sent in full' or resultCode == '0'" in q
        return table(["code", "type", "problem", "requests", "message", "trace_id", "last_seen"],
                     [[cut, "ClientConnectionFailure", "ClientConnectionFailure at forward-request", 9, "closed", "tc", "x"]])

    sent = []
    client = Insights(answer)
    real_get = client.get
    client.get = lambda path, v, params=None, tolerate=(), timeout=None: sent.append(timeout) or real_get(path, v, params)
    out = AppInsightsSource(client, APP).codes("24h")
    rows = {r["code"]: r for r in out["rows"]}
    assert [r["code"] for r in out["rows"]] == ["404", "502", cut]  # most first
    assert rows["502"]["failed_pct"] == 10.0 and rows["502"]["trace_id"] == "t502" and rows["404"]["endpoints"] == 7
    assert [e["operation"] for e in rows["404"]["top"]] == ["GET /a", "GET /b"] and rows["502"]["top"][0]["role"] == "api"
    assert rows[cut]["reasons"][0]["problem"].endswith("forward-request") and rows["404"]["reasons"] == []
    assert [q["label"] for q in out["queries"]] == ["by code", "why: no usable status"] and out["errors"] == []
    assert sent == [ai.QUERY_TIMEOUT_SECONDS] * 2  # KQL gets the longer limit


def test_samples_can_be_only_one_http_code():
    src = AppInsightsSource(Insights(lambda c, q: table(["timestamp"], [])), APP)
    assert 'resultCode == "502"' in src.samples_queries("GET /a", "api", "1h", code="502")[0]["query"]
    assert "resultCode ==" not in src.samples_queries("GET /a", "api", "1h")[0]["query"]


def test_measure_reads_the_5xx_split_while_the_counts_are_read(monkeypatch):
    import threading
    from healthconsole.core import investigate
    from healthconsole.core.explore import appinsights as ai
    split_started = threading.Event()
    counts = {"requests/count": (400, 380), "requests/failed": (40, 2), "exceptions/count": (0, 0)}

    def last_hour(c, rows):
        assert split_started.wait(2), "the 5xx split waited for the counts"
        return [(r, counts, None) for r in rows]
    monkeypatch.setattr(ai, "last_hour", last_hour)
    monkeypatch.setattr(ai, "server_errors", lambda c, rows: split_started.set() or {r["id"]: (3, None, {"502": 3}) for r in rows})
    assert investigate.measure(FakeClient(), [{"id": APP}])[APP]["server_errors"] == 3


def test_an_unread_component_shows_no_5xx_even_when_its_split_answered(monkeypatch):
    from healthconsole.core import investigate
    from healthconsole.core.explore import appinsights as ai
    monkeypatch.setattr(ai, "last_hour", lambda c, rows: [(r, None, ArmError("refused", 403)) for r in rows])
    monkeypatch.setattr(ai, "server_errors", lambda c, rows: {r["id"]: (3, None, {"502": 3}) for r in rows})
    got = investigate.measure(FakeClient(), [{"id": APP}])[APP]
    assert got["unread"] and got["server_errors"] is None and got["codes"] == {}


@pytest.mark.parametrize("read", ["last_hour", "server_errors"])
def test_component_metrics_are_read_up_to_the_connection_limit_at_once(read):
    import threading
    from healthconsole.core.explore import appinsights as ai
    together = threading.Barrier(ai.METRICS_PARALLEL, timeout=2)  # fewer at once: the barrier breaks
    rows = [{"id": APP.replace("shop-appi", f"appi-{n}")} for n in range(ai.METRICS_PARALLEL)]
    client = FakeClient(gets={"/metrics": lambda params: together.wait() and None or {"value": []}})
    found = getattr(ai, read)(client, rows)
    assert len(found) == ai.METRICS_PARALLEL and ai.METRICS_PARALLEL >= 32


def test_the_start_list_comes_at_once_and_each_batch_is_measured_on_its_own(monkeypatch):
    """424 components took 21 s to measure: the list shows A–Z first, then the page measures it a batch at a time."""
    quiet = APP.replace("shop-appi", "a-quiet-appi")
    client = FakeClient(query_handlers=[("microsoft.insights/components", lambda kql: [
        {"id": quiet, "name": "a-quiet-appi"}, {"id": APP, "name": "shop-appi"}])])
    from healthconsole.core import investigate
    from healthconsole.core.explore import appinsights as ai
    measured = []
    counts = {"requests/count": (400, 380), "requests/failed": (40, 2), "exceptions/count": (0, 0)}
    monkeypatch.setattr(ai, "last_hour", lambda c, rows: measured.extend(r["id"] for r in rows) or [(r, counts, None) for r in rows])
    monkeypatch.setattr(ai, "server_errors", lambda c, rows: {r["id"]: (3, None, {"502": 3}) for r in rows})
    listed = investigate.components(client, [SUB], measure_now=False)
    assert [c["name"] for c in listed["components"]] == ["a-quiet-appi", "shop-appi"] and not measured
    assert all(c["pending"] and not c["measured"] for c in listed["components"]) and listed["batch"] == investigate.MEASURE_BATCH
    one = investigate.measure(client, [{"id": APP}])
    assert measured == [APP] and one[APP]["measured"] and one[APP]["failed"] == 40 and one[APP]["server_errors"] == 3
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, config.load("/nonexistent"), authorize=lambda: None))
    reply = app.test_client().get(f"/api/investigate/measure?id={APP}&id={quiet}").get_json()["components"]
    assert set(reply) == {APP, quiet} and reply[quiet]["status"] == "critical"


def test_request_counts_weigh_each_sampled_row_by_its_item_count():
    import re
    from healthconsole.core.explore import appinsights as explore_ai
    from healthconsole.core.investigate import appinsights as inv_ai
    queries = {name: getattr(inv_ai, name) for name in ("OPERATIONS", "CODES", "CUT_REASONS", "EXCEPTIONS", "DEPENDENCIES", "DETAILS")}
    queries["roles"] = explore_ai.QUERIES["roles"]
    for name, kql in queries.items():  # a sampled row stands for itemCount calls
        counted = re.findall(r"\w+=(?:count|countif|dcount)\(", kql)
        assert counted in ([], ["endpoints=count("], ["backends=dcount("]), f"{name} counts rows: {counted}"
        assert "itemCount" in kql, name


DETAIL_COLUMNS = ["part", "operation", "role", "code", "failed", "with_backend", "backends", "backend", "backend_code",
                  "requests", "caller"]
APIM_OP = "product;rev=1 - GetPrice"


def test_endpoint_details_name_each_endpoint_s_failing_backends_and_callers():
    def answer(c, q):
        assert "datatable(operation:string, role:string, code:string)" in q and '"product;rev=1 - GetPrice", "edge-apim", "500"' in q
        assert "distinct operation_Id, backend=target, backend_code=resultCode" in q  # a request counts once per backend
        return table(DETAIL_COLUMNS, [
            ["total", APIM_OP, "edge-apim", "500", 300, 100, 5, None, None, None, None],
            ["backend", APIM_OP, "edge-apim", "500", None, None, None, "https://prices.internal", "502", 90, None],
            ["backend", APIM_OP, "edge-apim", "500", None, None, None, "https://cache.internal", "", 10, None],
            ["caller", APIM_OP, "edge-apim", "500", None, None, None, None, None, 250, "web-shop"],
            ["caller", "GET /other", "edge-apim", "500", None, None, None, None, None, 9, "not asked"]])
    out = AppInsightsSource(Insights(answer), APIM_AI).endpoint_details(
        [{"operation": APIM_OP, "role": "edge-apim", "code": "500"}], "30d")
    [row] = out["rows"]
    assert (row["failed"], row["with_backend"], row["backend_count"]) == (300, 100, 5)
    assert row["backends"] == [{"backend": "https://prices.internal", "code": "502", "requests": 90},
                               {"backend": "https://cache.internal", "code": "", "requests": 10}]
    assert row["callers"] == [{"caller": "web-shop", "requests": 250}] and out["queries"][0]["label"] == "backends and callers"


def test_endpoint_details_escape_names_and_limit_how_many_are_asked():
    src = AppInsightsSource(Insights(lambda c, q: table(DETAIL_COLUMNS, [])), APP)
    kql = src.endpoint_details_queries([{"operation": 'GET /a"] | take 1 //', "role": "r", "code": ""}], "1h")[0]["query"]
    assert '["GET /a\\"] | take 1 //", "r", ""]' in kql  # the quote is escaped: the name can't close the literal
    with pytest.raises(ValueError):
        src.endpoint_details_queries([], "1h")
    with pytest.raises(ValueError):
        src.endpoint_details_queries([{"operation": "x", "role": "r"}] * 101, "1h")


def test_the_endpoint_details_route_checks_what_it_is_given():
    client = Insights(lambda c, q: table(DETAIL_COLUMNS, [["total", "GET /a", "api", "", 4, 0, 0, None, None, None, None]]))
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, config.load("/nonexistent"), authorize=lambda: None))
    web = app.test_client()
    ok = web.get("/api/investigate/endpoint-details", query_string={
        "component": APP, "window": "1h", "endpoints": '[{"operation": "GET /a", "role": "api", "code": ""}]'})
    assert ok.status_code == 200 and ok.get_json()["rows"][0]["failed"] == 4
    for bad in ("not json", '{"operation": "x"}', '[{"operation": 5}]', "[]"):
        reply = web.get("/api/investigate/endpoint-details", query_string={"component": APP, "endpoints": bad})
        assert reply.status_code == 400, bad


def test_listed_endpoints_carry_a_recent_failed_request_s_method_and_path():
    from healthconsole.core.investigate.appinsights import CODES, OPERATIONS
    assert "path=take_anyif(name, success == false)" in OPERATIONS
    assert "arg_max(timestamp, operation_Id, name)" in CODES and "path=name" in CODES


def test_an_exception_leads_with_its_innermost_cause_and_a_readable_stack():
    import json as _json
    from healthconsole.core.investigate.appinsights import exception_parts
    details = [{"type": "Microsoft.Azure.WebJobs.Script.Workers.Rpc.RpcException", "message": "Result: Failure",
                "parsedStack": [{"method": "Host.Run", "fileName": "/src/Host.cs", "line": 361, "level": 0}]},
               {"type": "System.TimeoutException", "message": "The operation timed out", "rawStack": "at Worker.Call()"}]
    parts = exception_parts({"exc_details": _json.dumps(details), "stack": "{\"assembly\": ...}"})
    assert parts["cause"] == "System.TimeoutException: The operation timed out"
    assert parts["chain"][0].startswith("Microsoft.Azure.WebJobs") and len(parts["chain"]) == 2
    assert "  at Host.Run (/src/Host.cs:361)" in parts["stack"] and "at Worker.Call()" in parts["stack"]
    assert "assembly" not in parts["stack"]  # parsedStack JSON is never shown as is
    assert exception_parts({"stack": "x" * 9000}) == {"stack": "x" * 8000}  # other spans, and old rows
