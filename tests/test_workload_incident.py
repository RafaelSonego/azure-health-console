"""A workload's What happened: its pods over a few hours, against the average its HPA scales on, and what each served."""
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

from healthconsole.core import config
from healthconsole.core.arm import ArmError
from healthconsole.core.explore import aks_checks, workload_detail, workload_export, workload_incident as wi
from healthconsole.core.integrations import nr_data
from healthconsole.web import create_blueprint
from tests.conftest import FakeClient
from tests.page import Page
from tests.test_workload_detail import FakeNr
from tests.test_workload_memory import CLUSTER, MIB, table

NOW = datetime(2026, 12, 26, 18, 0, 40, tzinfo=timezone.utc)
SPAN = wi.window(1, now=NOW)
WORKLOAD = {"cluster_id": CLUSTER, "namespace": "shop", "kind": "Deployment", "name": "api"}
NEAR = {"cpu": 0.8, "memory": 0.85}


def at(minute):
    return (SPAN[0] + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%SZ")


ROWS = [["mem", "api-hot", at(0), 0.5, 500 * MIB, None, None], ["mem", "api-hot", at(1), 1.9, 900 * MIB, None, None],
        ["mem", "api-calm", at(0), 0.1, 400 * MIB, None, None], ["mem", "api-calm", at(1), 0.1, 400 * MIB, None, None],
        ["mem", "api-gone", at(0), 0.1, 400 * MIB, None, None],
        ["life", "api-hot", at(0), None, None, 2, 0], ["life", "api-hot", at(1), None, None, 3, 1]]
LOGS = table(["part", "Name", "t", "cpu", "mem", "restarts", "oom"], ROWS)


def test_the_window_ends_now_or_when_asked_and_never_later():
    assert SPAN == (datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc), datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc), 1)
    start, end, step = wi.window(6, "2026-12-26T10:30:00-05:00", NOW)
    assert (start.hour, end.hour, end.minute, step) == (9, 15, 30, 5)
    assert wi.window(1, "2027-01-01T00:00:00Z", NOW) == SPAN
    for hours, bad in ((2, ""), (1, "yesterday"), (1, "2026-12-26T10:30:00")):  # not a choice, not a time, no zone
        with pytest.raises(ValueError):
            wi.window(hours, bad, NOW)


def test_each_pod_with_its_peak_the_average_the_pods_running_and_its_kills():
    client = FakeClient(posts={"/logs": LOGS})
    out = wi.read(client, WORKLOAD, SPAN, near=NEAR)
    assert out["found"] and out["source"] == "Container Insights" and out["step"] == 1 and out["near"] == NEAR
    hot = out["pods"][0]  # busiest first
    assert hot["pod"] == "api-hot" and hot["cpu_peak"] == {"value": 1900, "at": at(1)} and hot["memory_peak"]["value"] == 900
    assert hot["restarts"] == [[at(1), 1]] and hot["oom"] == [at(1)]
    assert out["average"]["cpu"] == [[at(0), 233.3], [at(1), 1000]]
    assert out["running"] == [[at(0), 3], [at(1), 2]]
    path, body, _ = client.posted[0]
    assert body["timespan"] == f"{at(0)}/{at(60)}" and f"datetime({at(0)})" in body["query"]
    # a pod's containers added up per minute before its highest minute is taken: the order that makes the peak a pod's own
    assert body["query"].index("sumif(v") < body["query"].index("max(cpu)") and "{" not in body["query"].replace("{5,10}", "")


def test_new_relic_counts_every_kill_even_two_in_one_step_or_from_an_older_integration():
    b = int(SPAN[0].timestamp())
    nr = nr_data.NewRelicProvider({"name": "NR kills", "type": "newrelic", "account_ids": [1], "tenant": "t"}, client=FakeNr([
        [[{"facet": ["api-1", "app"], "beginTimeSeconds": b, "cpu": 0.5, "memory": 500 * MIB}],
         [{"facet": "api-1", "beginTimeSeconds": b, "restarts": 2.0, "oom": 1, "kills": 2.0},
          {"facet": "api-1", "beginTimeSeconds": b + 60, "restarts": 0.0, "oom": 1, "kills": 0.0},  # seen dead, not restarted yet
          {"facet": "api-1", "beginTimeSeconds": b + 120, "restarts": 1.0, "oom": 0, "kills": None}]]]))
    [pod] = wi.read(FakeClient(posts={"/logs": table(["part"], [])}), WORKLOAD, SPAN, nr, nr.capabilities)["pods"]
    assert pod["oom"] == [at(0), at(0), at(1)] and sum(n for _, n in pod["restarts"]) == 3


def oom_rule(sample):
    """nr_data.OOM_KILLED applied to one sample, by reading the NRQL as Python."""
    code = nr_data.OOM_KILLED.replace(" IS NULL", " is None").replace(" = ", " == ").replace("AND", "and").replace("OR", "or")
    return bool(eval(code, {"__builtins__": {}}, sample))


@pytest.mark.parametrize("delta,last,reason,killed", [
    (2, "OOMKilled", None, True),                   # killed and running again before the sample
    (1, "OOMKilled", "CrashLoopBackOff", True),     # waiting to start again
    (0, "OOMKilled", "CrashLoopBackOff", False),    # the same kill, seen again
    (0, "None", "OOMKilled", False),                # not restarted yet: counted once, when it is
    (1, "Error", None, False),
    (0, None, "OOMKilled", True), (1, None, None, False)])  # an integration before 3.36
def test_what_new_relic_calls_a_kill(delta, last, reason, killed):
    assert oom_rule({"restartCountDelta": delta, "lastTerminatedExitReason": last, "reason": reason}) is killed


def test_every_new_relic_read_of_kills_uses_the_one_rule():
    client = FakeNr([[[], []] for _ in range(4)])
    nr = nr_data.NewRelicProvider({"name": "NR", "type": "newrelic", "account_ids": [1], "tenant": "t"}, client=client)
    nr.workload_memory("c", "shop", "Deployment", "api", refresh=True)
    nr.workload_incident("c", "shop", "Deployment", "api", *SPAN, refresh=True)
    nr.cluster_week("c", refresh=True)
    nr.cluster_span("c", *SPAN[:2], refresh=True)
    asked = [q for pair in client.sent for q in pair if "OOMKilled" in q]
    assert len(asked) == 4 and all(nr_data.OOM_KILLED in q for q in asked)


def test_the_monitoring_tool_answers_when_container_insights_has_nothing():
    b = int(SPAN[0].timestamp())
    nr = nr_data.NewRelicProvider({"name": "NR", "type": "newrelic", "account_ids": [1], "tenant": "t"}, client=FakeNr([
        [[{"facet": ["api-1", "app"], "beginTimeSeconds": b, "cpu": 0.5, "memory": 500 * MIB},
          {"facet": ["api-1", "proxy"], "beginTimeSeconds": b, "cpu": 0.25, "memory": None}],
         [{"facet": "api-1", "beginTimeSeconds": b, "restarts": 1.0, "oom": 0}]]]))
    out = wi.read(FakeClient(posts={"/logs": table(["part"], [])}), WORKLOAD, SPAN, nr, nr.capabilities)
    [pod] = out["pods"]
    assert pod["cpu"] == [[at(0), 750]] and pod["memory"] == [[at(0), 500]] and pod["restarts"] == [[at(0), 1]]
    [use, life] = nr.client.sent[0]
    assert f"TIMESERIES 1 minutes SINCE {b * 1000} UNTIL {(b + 3600) * 1000}" in use and "restartCountDelta" in life
    assert len(out["queries"]) == 3

    def broken(body):
        raise ArmError("throttled")
    none = wi.read(FakeClient(posts={"/logs": broken}), WORKLOAD, SPAN)
    assert not none["found"] and "throttled" in none["reason"]


COMPONENTS = [{"id": "/c/other", "name": "aaa"}, {"id": "/c/api", "name": "shop-api-appi"}]


def app_insights(answers):
    gets = {f"{c['id']}/query": table(["pod", "t", "requests", "failed", "ms"], answers.get(c["name"], [])) for c in COMPONENTS}
    return FakeClient(gets=gets, query_handlers=[("microsoft.insights/components", lambda kql: [dict(c) for c in COMPONENTS])])


def test_requests_come_from_the_component_that_knows_the_pods_whatever_its_name():
    client = app_insights({"aaa": [["api-hot", at(0), 300, 90, 100], ["api-hot", at(1), 600, 0, 130]]})
    out = wi.traffic(client, WORKLOAD, ["api-hot", "api-calm"], SPAN)
    assert out["source_link"]["resource"] == "/c/other/logs"  # that component's own logs
    assert out["source"] == "App Insights aaa" and out["pods"] == {
        "api-hot": {"requests": 900, "failed": 90, "ms": 120, "series": [[at(0), 300], [at(1), 600]]}}  # ms over the requests, not the steps
    assert f"bin_at(timestamp, 1m, datetime({at(0)}))" in out["queries"][0]["query"]
    assert len(out["queries"]) == 1 and "'api-hot', 'api-calm'" in out["queries"][0]["query"].replace('"', "'")


def test_without_requests_the_reason_is_said_and_the_tool_is_asked():
    none = wi.traffic(app_insights({}), WORKLOAD, ["api-hot"], SPAN)
    assert not none["found"] and none["reason"].startswith("None of the 2 App Insights components asked")
    nr = nr_data.NewRelicProvider({"name": "NR", "type": "newrelic", "account_ids": [1], "tenant": "t"},
                                  client=FakeNr([[[{"facet": "api-hot", "beginTimeSeconds": int(SPAN[0].timestamp()), "requests": 50, "failed": 5, "seconds": 0.2}]]]))
    out = wi.traffic(app_insights({}), WORKLOAD, ["api-hot"], SPAN, nr, nr.capabilities)
    assert out["found"] and out["pods"]["api-hot"] == {"requests": 50, "failed": 5, "ms": 200, "series": [[at(0), 50]]}
    assert "host IN ('api-hot')" in nr.client.sent[0][0] and "TIMESERIES 1 minutes" in nr.client.sent[0][0]


def test_the_routes_check_what_they_are_given_and_the_export_has_the_same_hours(monkeypatch):
    client = FakeClient(posts={"/logs": LOGS})
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, config.load("/nonexistent"), authorize=lambda: None))
    web, base = app.test_client(), {"cluster": CLUSTER, "namespace": "shop", "kind": "Deployment", "workload": "api"}
    good = web.get("/api/workload/incident", query_string={**base, "hours": 3}).get_json()
    assert good["step"] == 2 and good["near"] == NEAR
    for bad in ({"hours": 5}, {"hours": "x"}, {"end": "yesterday"}, {"kind": "Pod"}):
        assert web.get("/api/workload/incident", query_string={**base, **bad}).status_code == 400
    assert web.get("/api/workload/traffic", query_string={**base, "pods": "api-1"}).status_code == 200
    for pods in ("", "api-1,x') | take 1"):
        assert web.get("/api/workload/traffic", query_string={**base, "pods": pods}).status_code == 400
    monkeypatch.setattr(workload_detail, "read", lambda *a, **k: {"available": False, "reason": "off VPN"})
    monkeypatch.setattr(workload_detail, "history", lambda *a: {})
    text = web.get("/api/workload/export", query_string={**base, "hours": 3, "format": "md"}).get_data(as_text=True)
    assert "## What happened, pod by pod" in text and f"| api-hot | 1.90 cores at {at(1)} | 900 MiB at {at(1)} | 1 | 1 |" in text
    assert "2 min a step" in text


def test_the_export_says_why_there_is_nothing():
    section = workload_export._incident({"found": False, "reason": "no rows"})
    assert section["rows"] == [] and section["note"] == "no rows"


def test_a_pod_row_carries_how_busy_its_node_is():
    node = {"metadata": {"name": "n1"}, "status": {"allocatable": {"cpu": "4", "memory": "16Gi"}}}
    pod = {"metadata": {"namespace": "shop", "name": "api-hot"}, "spec": {"nodeName": "n1"}, "status": {}}
    rows, _ = workload_detail.pod_rows([pod], [node], [], [{"metadata": {"name": "n1"}, "usage": {"cpu": "3", "memory": "4Gi"}}])
    assert rows[0]["node_use"] == {"cpu": 75, "memory": 25}
    assert workload_detail.pod_rows([pod], [node])[0][0]["node_use"] == {"cpu": None, "memory": None}
    assert aks_checks.node_rows([{"metadata": {"name": "bare"}}], [], [])[0]["cpu"]["allocatable"] == 0


# ---- the page

DETAIL = {"overview": {"namespace": "shop"}, "containers": [],
          "hpa": {"min": 2, "max": 20, "metrics": [{"resource": "cpu", "type": "Utilization", "target": 70}]},
          "pods": [{"pod": "api-hot", "node": "n1", "pool": "user", "node_use": {"cpu": 75, "memory": 25}, "started": "2026-12-26T10:00:00Z",
                    "use": {"cpu": {"used": 1900, "request": 2000, "limit": 2000}, "memory": {"used": 900, "request": 512, "limit": 1024}}}]}


@pytest.fixture(scope="module")
def incident():
    return wi.read(FakeClient(posts={"/logs": LOGS}), WORKLOAD, SPAN, near=NEAR)


def test_the_facts_name_the_highest_pod_and_how_long_the_hpa_had_nothing_to_do(incident):
    page = Page()
    cpu = page.call("incidentFactsHtml", incident, DETAIL, "cpu")
    assert "api-hot, 1.90 cores at" in cpu and "95% of its limit" in cpu and "pill critical" in cpu
    assert "1.00 cores then, 50% of the request; its HPA adds pods when the average passes 70%" in cpu
    assert "about 1 minutes" not in cpu and "about 1 minute</strong>" in cpu and "the average was under its target" in cpu
    memory = page.call("incidentFactsHtml", incident, DETAIL, "memory")
    assert "its HPA doesn&#39;t scale on memory" in memory or "its HPA doesn't scale on memory" in memory
    over = {**DETAIL, "hpa": {**DETAIL["hpa"], "metrics": [{"resource": "cpu", "type": "Utilization", "target": 40}]}}
    assert "had no reason" not in page.call("incidentFactsHtml", incident, over, "cpu")  # the average was over it: the HPA acts
    assert "there's no HPA" in page.call("incidentFactsHtml", incident, {**DETAIL, "hpa": None}, "cpu")


def test_the_pods_side_by_side_with_what_they_served_and_where_they_run(incident):
    page = Page()
    assert "reading…" in page.call("incidentPodsHtml", incident, DETAIL, None)
    html = page.call("incidentPodsHtml", incident, DETAIL, {"found": True, "source": "App Insights x", "queries": [],
                                                            "pods": {"api-hot": {"requests": 900, "failed": 90, "ms": 120.5}}})
    assert "node now: CPU 75%, memory 25%" in html and "(10%)" in html and "(under 1%)" in page.call("incidentPodsHtml", incident, DETAIL, {"found": True, "source": "x", "pods": {"api-hot": {"requests": 900, "failed": 1, "ms": 1}}}) \
        and "121 ms" in html and "not running now" in html
    assert "No requests per pod: none &lt;b&gt;" in page.call("incidentPodsHtml", incident, DETAIL, {"found": False, "reason": "none <b>"})


def test_without_the_kubernetes_api_the_tab_still_shows_the_pods(incident):
    page, bare = Page(), {"overview": {"namespace": "shop"}, "containers": [], "pods": [], "findings": []}
    html = page.call("incidentHtml", incident, bare)
    assert html.startswith('<div class="src-line">') and "Source: Container Insights" in html and "/logs" in html
    assert "api-hot" in html and "of its limit" not in html and "k-limit" not in html
    assert "Try a longer time" in page.call("incidentHtml", {"found": False, "reason": "nothing", "queries": []}, bare)


def test_the_time_box_always_shows_the_time_it_ends_at():
    page = Page()
    assert '<input type="datetime-local" name="end" value=""' not in page.call("incidentBarHtml", {}) and "Up to now" in page.call("incidentBarHtml", {})
    picked = page.call("incidentBarHtml", {"window": {"hours": 6, "end": "2026-12-25T19:30:00Z"}})
    assert "data-inc-now" in picked and 'aria-pressed="true" data-inc-hours="6"' in picked and 'value="2026-12-25T' in picked
