"""Two times side by side: a workload's What happened against another time, its HPA over it, and a cluster's What changed."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

from healthconsole.core import config
from healthconsole.core.arm import ArmError
from healthconsole.core.explore import cluster_changes as cc, time_compare as tc, workload_detail, workload_export, workload_incident as wi
from healthconsole.core.integrations import nr_data
from healthconsole.core.integrations.provider import pod_served
from healthconsole.web import create_blueprint
from tests.conftest import FakeClient
from tests.page import Page
from tests.test_workload_detail import FakeNr
from tests.test_workload_incident import DETAIL, WORKLOAD
from tests.test_workload_memory import CLUSTER, MIB, table

NOW = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)
SPAN = wi.window(1, now=NOW)
WEEK = tc.other_span(1, SPAN, "week", NOW)
COLUMNS = ["part", "Name", "t", "cpu", "mem", "restarts", "oom"]


def iso(start, minute=0):
    return (start + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%SZ")


def by_time(now, then, other=WEEK):
    """The answer for whichever of the two times a logs query asks about."""
    return lambda body: then if body["timespan"].startswith(iso(other[0])) else now


def new_relic(answers):
    return nr_data.NewRelicProvider({"name": "NR", "type": "newrelic", "account_ids": [1], "tenant": "t"}, client=FakeNr(answers))


def test_the_other_time_is_as_long_and_never_the_same_one():
    start, end, step = SPAN
    assert WEEK == (start - timedelta(days=7), end - timedelta(days=7), step)
    assert tc.other_span(1, SPAN, "day") == (start - timedelta(days=1), end - timedelta(days=1), step)
    assert tc.other_span(1, SPAN, "before") == (start - timedelta(hours=1), start, step)
    assert tc.other_span(1, SPAN, "2026-12-20T10:00:00-05:00", NOW)[1] == datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)
    for bad in ("", "month", "2026-12-20T10:00:00", "2026-12-26T18:00:00Z"):  # none, unknown, no zone, the time shown
        with pytest.raises(ValueError):
            tc.other_span(1, SPAN, bad, NOW)


def pods(start, name, cpu, memory):
    return [["mem", name, iso(start, m), c, mib * MIB, None, None] for m, (c, mib) in enumerate(zip(cpu, memory))]


def test_a_workload_against_a_week_earlier():
    now = table(COLUMNS, pods(SPAN[0], "api-new", [0.2, 0.4], [400, 500]) + pods(SPAN[0], "api-kept", [0.4, 0.6], [600, 700]))
    then = table(COLUMNS, pods(WEEK[0], "api-kept", [1, 1], [900, 1000])
                 + [["life", "api-kept", iso(WEEK[0]), None, None, 1, 0], ["life", "api-kept", iso(WEEK[0], 1), None, None, 4, 1]])
    out = tc.pods(FakeClient(posts={"/logs": by_time(now, then)}), WORKLOAD, SPAN, WEEK)
    assert len(out["pods"]) == 2 and out["then"]["both"] == 1  # one was replaced since
    assert out["then"]["peaks"] == {"api-kept": {"cpu": 1000, "memory": 1000}} and len(out["then"]["average"]["cpu"]) == 2
    row = {r["key"]: r for r in out["then"]["rows"]}
    assert (row["cpu"]["now"], row["cpu"]["then"], row["cpu"]["change"]) == (400, 1000, -60)
    assert (row["memory_top"]["now"], row["memory_top"]["then"], row["memory_top"]["change"]) == (700, 1000, -30)
    assert (row["restarts"]["now"], row["restarts"]["then"], row["oom"]["then"], row["pods"]["now"]) == (0, 3, 1, 2)
    assert [q["label"].endswith("(compared with)") for q in out["queries"]] == [False, True]


def test_no_data_in_the_other_time_is_said_and_this_one_still_shows():
    now = table(COLUMNS, pods(SPAN[0], "api-new", [0.2], [400]))
    out = tc.pods(FakeClient(posts={"/logs": by_time(now, table(COLUMNS, []))}), WORKLOAD, SPAN, WEEK)
    assert out["found"] and not out["then"]["found"] and "no CPU or memory rows" in out["then"]["reason"] and "rows" not in out["then"]
    assert "then" not in tc.pods(FakeClient(posts={"/logs": now}), WORKLOAD, SPAN)


def test_requests_are_a_pods_own_rate_and_the_busiest_pods_highest():
    served = pod_served([("a", "1", 100, 10, 100), ("a", "2", 300, 0, 200), ("b", "2", 50, 5, None)], 2)
    assert served["a"] == {"requests": 400, "failed": 10, "ms": 175, "series": [["1", 50], ["2", 150]]} and served["b"]["ms"] is None
    facts = tc.traffic_facts({"pods": served}, 10)
    assert facts == {"requests": 45, "requests_pod": 75, "requests_top": 150, "failed": 3.33, "ms": 175}
    assert tc.traffic_facts({"pods": served}, 10, every_pod=False)["requests"] is None  # a total of some pods would mislead
    assert tc.traffic_facts({"pods": {}}, 10) == {"requests": 0, "requests_pod": None, "requests_top": None, "failed": None, "ms": None}
    assert tc.rows({"ms": 5}, {"ms": 0})[0]["change"] is None and tc.rows({"ms": None}, {"ms": None}) == []


def test_requests_of_both_times_come_back_together():
    def answer(params):
        return [["api-1", iso(WEEK[0]), 600, 0, 50]] if params["timespan"].startswith(iso(WEEK[0])) else [["api-2", iso(SPAN[0]), 1200, 12, 100]]

    class Asked(FakeClient):
        def get(self, path, api_version, params=None, **more):
            return table(["pod", "t", "requests", "failed", "ms"], answer(params))
    client = Asked(query_handlers=[("microsoft.insights/components", lambda kql: [{"id": "/c/api", "name": "api"}])])
    out = tc.traffic(client, WORKLOAD, (SPAN, ["api-2"]), (WEEK, ["api-1"]))
    row = {r["key"]: r for r in out["rows"]}
    assert list(out["pods"]) == ["api-2"] and (row["requests_pod"]["now"], row["requests_pod"]["then"], row["requests_pod"]["change"]) == (1200, 600, 100)
    assert row["failed"]["now"] == 1 and out["every_pod"]
    many = [f"api-{n}" for n in range(wi.MAX_PODS + 1)]
    assert not tc.traffic(client, WORKLOAD, (SPAN, many), (WEEK, ["api-1"]))["every_pod"]
    assert "rows" not in tc.traffic(client, WORKLOAD, (SPAN, ["api-2"]), (None, []))


# ---- its HPA

def test_the_hpa_over_time_says_when_it_was_full_and_who_was_changed():
    b = int(SPAN[0].timestamp())
    steps = [(25, 25, 25, 32), (32, 40, 25, 32), (32, 32, 25, 32), (40, 40, 40, 50)]
    nr = new_relic([[[{"beginTimeSeconds": b + 60 * n, "pods": p, "asked": a, "low": low, "high": high} for n, (p, a, low, high) in enumerate(steps)]]])
    out = wi.hpa(WORKLOAD, "api-hpa", SPAN, nr, nr.capabilities)
    assert out["found"] and out["at_max_minutes"] == 2 and out["waiting_minutes"] == 1
    assert out["changes"] == [{"at": iso(SPAN[0], 3), "what": "minimum", "before": 25, "after": 40}, {"at": iso(SPAN[0], 3), "what": "maximum", "before": 32, "after": 50}]
    assert "displayName = 'api-hpa'" in nr.client.sent[0][0] and "namespaceName = 'shop'" in nr.client.sent[0][0]
    assert wi.hpa_facts([[iso(SPAN[0]), 4, None, 4, 4]], 1)["at_max_minutes"] == 0  # a fixed size isn't "at its maximum"


def test_without_a_tool_the_hpas_history_says_where_it_would_come_from():
    assert "none is picked in the Scope bar" in wi.hpa(WORKLOAD, "api-hpa", SPAN)["reason"]

    class Down:
        label = "Tool"

        def hpa_history(self, *a):
            raise ArmError("throttled")
    assert wi.hpa(WORKLOAD, "api-hpa", SPAN, Down(), ("hpa history",))["reason"] == "Tool: throttled"


# ---- the whole cluster

def work(name, **facts):
    return {"namespace": "shop", "kind": "Deployment", "workload": name, "pods": 10, "cpu": 0.5, "memory": 500 * MIB, "restarts": 0,
            "restarted_pods": 0, "oom_pods": 0, "first_restart": None, "last_restart": None, **facts}


def test_what_moved_comes_first_and_the_worst_of_it_before_that():
    then = [work("oom"), work("restarts"), work("busy"), work("calm"), work("gone"), work("idle", cpu=0.002, memory=9 * MIB), work("better", restarts=9)]
    now = [work("oom", oom_pods=1, restarts=1), work("restarts", restarts=40), work("busy", cpu=1.0), work("calm", cpu=0.7), work("new"),
           work("idle", cpu=0.02, memory=9 * MIB), work("better")]
    rows = cc.compare(now, then, 2)
    assert [r["workload"] for r in rows] == ["oom", "restarts", "gone", "new", "better", "busy", "calm", "idle"]
    by = {r["workload"]: r for r in rows}
    assert by["busy"]["moved"] == {"cpu": "up"} and by["better"]["moved"] == {"restarts": "down"} and by["oom"]["moved"] == {"oom_pods": "up", "restarts": "up"}
    assert by["calm"]["moved"] == {} == by["idle"]["moved"]  # 0.7 of 0.5 isn't double; 2m to 20m is noise
    assert (by["new"]["state"], by["gone"]["state"], by["gone"]["now"]) == ("new", "gone", None)
    assert {r["workload"]: r for r in cc.compare(now, then, 1.4)}["calm"]["moved"] == {"cpu": "up"}  # the setting decides


CI_COLUMNS = ["Namespace", "ControllerKind", "Workload", "pods", "restarts", "restarted_pods", "oom_pods", "first_restart", "last_restart", "cpu", "memory"]
CI_NOW = table(CI_COLUMNS, [["shop", "ReplicaSet", "api", 15, 41, 15, 0, iso(SPAN[0], 5), iso(SPAN[0], 50), 0.4, 400 * MIB]])
CI_THEN = table(CI_COLUMNS, [["shop", "ReplicaSet", "api", 15, 0, 0, 0, None, None, 0.4, 400 * MIB]])


def test_container_insights_answers_for_both_times_or_for_neither():
    out = cc.read(FakeClient(posts={"/logs": by_time(CI_NOW, CI_THEN)}), CLUSTER, SPAN, WEEK, 2)
    [row] = out["rows"]
    assert out["found"] and out["source"] == "Container Insights" and row["kind"] == "Deployment" and row["moved"] == {"restarts": "up"}
    assert (row["now"]["restarted_pods"], row["now"]["first_restart"]) == (15, iso(SPAN[0], 5)) and len(out["queries"]) == 2
    # one of the two times missing: both come from the tool, never one from each
    b = {"facet": ["shop", "api", None, None], "pods": 15, "containers": 2, "cpu": 0.2, "memory": 400 * MIB}
    nr = new_relic([[[b], []], [[b], []]])
    both = cc.read(FakeClient(posts={"/logs": by_time(CI_NOW, table(CI_COLUMNS, []))}), CLUSTER, SPAN, WEEK, 2, nr, nr.capabilities)
    assert both["found"] and both["source"] == "New Relic" and len(nr.client.sent) == 2 and both["rows"][0]["now"]["cpu"] == 0.4
    assert both["source_link"] == {"url": "https://one.newrelic.com", "label": "Open New Relic"}
    alone = cc.read(FakeClient(posts={"/logs": by_time(CI_NOW, table(CI_COLUMNS, []))}), CLUSTER, SPAN, WEEK, 2)
    assert not alone["found"] and "only one of the two times" in alone["reason"]


def test_new_relic_gives_every_workload_with_when_its_pods_restarted():
    first, last = (int(t.timestamp() * 1000) for t in (SPAN[0], SPAN[0] + timedelta(minutes=50)))
    nr = new_relic([[[{"facet": ["shop", "api", None, None], "pods": 15, "containers": 2, "cpu": 0.2, "memory": 400 * MIB},
                      {"facet": ["shop", None, "db", None], "pods": 3, "containers": 1, "cpu": None, "memory": None},
                      {"facet": ["shop", None, None, None], "pods": 9}],
                     [{"facet": ["shop", "api", None, None], "restarts": 41, "pods": 15, "oomPods": 0, "firstAt": first, "lastAt": last}]]])
    out = nr.cluster_span("shop-aks", *SPAN[:2], refresh=True)
    api, db = out["workloads"]  # pods nobody owns (jobs) aren't workloads here
    assert (api["kind"], api["restarts"], api["restarted_pods"], api["cpu"]) == ("Deployment", 41, 15, 0.4)
    assert api["first_restart"].startswith("2026-12-26T17:00:00") and api["last_restart"].startswith("2026-12-26T17:50:00")
    assert (db["kind"], db["restarts"], db["cpu"]) == ("StatefulSet", 0, None)
    use, life = nr.client.sent[0]
    assert "restartCountDelta > 0" in life and "restartCountDelta" not in use and f"UNTIL {int(SPAN[1].timestamp() * 1000)}" in use


# ---- routes and export

def test_the_routes_check_the_other_time_and_the_export_carries_the_comparison(monkeypatch):
    now, then = table(COLUMNS, pods(SPAN[0], "api-1", [0.2], [400])), table(COLUMNS, pods(WEEK[0], "api-1", [0.4], [400]))
    client = FakeClient(posts={"/logs": lambda body: (CI_NOW if "ControllerKind in" in body["query"] else by_time(now, then)(body))})
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, config.load("/nonexistent"), authorize=lambda: None))
    web, base = app.test_client(), {"cluster": CLUSTER, "namespace": "shop", "kind": "Deployment", "workload": "api", "end": iso(SPAN[1])}
    assert web.get("/api/workload/incident", query_string={**base, "with": "week"}).get_json()["then"]["found"]
    assert "then" not in web.get("/api/workload/incident", query_string=base).get_json()
    for path, bad in (("workload/incident", {"with": "month"}), ("workload/traffic", {"pods": "a", "then_pods": "b') | x"}), ("workload/traffic", {}),
                      ("workload/hpa-history", {"hpa": "x' OR '1"}), ("explore/cluster-changes", {"id": CLUSTER}), ("explore/cluster-changes", {"id": "x", "with": "week"})):
        assert web.get(f"/api/{path}", query_string={**base, **bad}).status_code == 400, (path, bad)
    changes = web.get("/api/explore/cluster-changes", query_string={"id": CLUSTER, "with": "day"}).get_json()
    assert changes["found"] and changes["factor"] == 2
    monkeypatch.setattr(workload_detail, "read", lambda *a, **k: {"available": False, "reason": "off VPN"})
    monkeypatch.setattr(workload_detail, "history", lambda *a: {})
    text = web.get("/api/workload/export", query_string={**base, "with": "week", "format": "md"}).get_data(as_text=True)
    assert "## Compared with another time" in text and "| CPU, a pod's average | 200m | 400m | -50.0% |" in text and "Requests not compared: " in text


def test_the_export_says_when_there_was_nothing_to_compare_and_what_the_hpa_did():
    then = {"found": False, "reason": "nothing kept", "start": "a", "end": "b"}
    [none] = workload_export._compared({"then": then}, None)
    assert none["rows"] == [] and none["note"] == "a to b: nothing kept" and workload_export._compared({}, None) == []
    [hpa] = workload_export._scaled({"found": True, "source": "NR", "at_max_minutes": 9, "waiting_minutes": 2,
                                     "changes": [{"at": "t", "what": "minimum", "before": 25, "after": 40}]})
    assert hpa["rows"] == [["t", "minimum", "25", "40"]] and "about 9 minutes" in hpa["note"] and workload_export._scaled(None) == []
    assert workload_export.WRITE["number"](1234567.8) == "1,234,568" and workload_export.WRITE["number"](1.5) == "1.5"


# ---- the page

@pytest.fixture(scope="module")
def against():
    now = table(COLUMNS, pods(SPAN[0], "api-hot", [1.5, 1.9], [800, 900]) + pods(SPAN[0], "api-new", [0.1, 0.1], [400, 400]))
    then = table(COLUMNS, pods(WEEK[0], "api-hot", [0.5, 0.5], [400, 450]))
    return tc.pods(FakeClient(posts={"/logs": by_time(now, then)}), WORKLOAD, SPAN, WEEK, near={"cpu": 0.8, "memory": 0.85})


SERVED = {"found": True, "source": "App Insights x", "queries": [], "every_pod": True, "then_reason": "",
          "pods": {"api-hot": {"requests": 900, "failed": 0, "ms": 100, "series": [[iso(SPAN[0]), 300], [iso(SPAN[0], 1), 600]]}},
          "rows": [{"key": "requests_pod", "label": "Requests a minute, a pod's average", "unit": "number", "now": 450, "then": 150, "change": 200},
                   {"key": "failed", "label": "Failed requests", "unit": "percent", "now": 5, "then": 4.4, "change": 13.6}]}


def test_the_comparison_is_one_table_with_what_moved_most_first_in_words(against):
    page = Page()
    reading = page.call("compareHtml", against, None, "a week earlier")
    assert "Reading the requests of both times" in reading and "1 of 2 pods ran in both" in reading
    html = page.call("compareHtml", against, SERVED, "a week earlier")
    assert "<strong>requests a minute, a pod" in html and "+200%" in html
    assert "+0.6 points" in html and "A week earlier" in html and "critical" not in html
    none = page.call("compareHtml", {**against, "then": {"found": False, "reason": "gone <b>", "start": iso(WEEK[0]), "end": iso(WEEK[1])}}, None, "a week earlier")
    assert "gone &lt;b&gt;" in none and "Pick another time" in none and page.call("compareHtml", {**against, "then": None}, None, "") == ""
    assert "a week earlier: 500m" in page.call("incidentPodsHtml", against, DETAIL, SERVED, "a week earlier")


def test_requests_name_the_busiest_pod_and_its_time(against):
    page = Page()
    html = page.call("requestsHtml", against, SERVED)
    assert "Busiest: api-hot, 600 requests a minute" in html and "450 a minute on average" in html and 'data-inc-chart="requests"' in html
    assert html.startswith('<div class="src-line">')  # the requests can come from another source than CPU and memory
    asked = page.call("requestsHtml", against, {"found": False, "reason": "none", "queries": [{"query": "requests | take 1"}]})
    assert "No requests per pod: none" in asked and "requests | take 1" in asked


def test_the_hpa_in_words(against):
    page = Page()
    html = page.call("hpaFactsHtml", {"found": True, "source": "NR", "at_max_minutes": 34, "waiting_minutes": 0,
                                      "changes": [{"at": iso(SPAN[0]), "what": "minimum", "before": 25, "after": 40}]})
    assert "about 34 minutes" in html and "minimum was changed from 25 to <strong>40</strong>" in html and "never asked for more" in html
    assert "Source: NR" in html
    assert "HPA history: no tool" in page.call("hpaFactsHtml", {"found": False, "reason": "no tool"}) and page.call("hpaFactsHtml", None) == ""


def test_the_time_bar_keeps_what_was_picked():
    page = Page()
    assert page.call("incidentWindow", {}) == {"hours": 1, "end": "", "with": "week"}
    picked = {"window": {"hours": 6, "with": "pick", "other": "2026-12-19T15:00:00Z"}}
    assert page.call("incidentWindow", picked)["with"] == "2026-12-19T15:00:00Z"
    bar = page.call("incidentBarHtml", picked)
    assert '<option value="pick" selected>' in bar and '<label class="" data-inc-other>' in bar
    assert '<option value="">' in page.call("incidentBarHtml", {}) and '<option value="">' not in page.call("incidentBarHtml", {}, False)


@pytest.mark.parametrize("draw,opened", [
    ("wlToolbarHtml({}, { available: true }, { available: true }, false, null)", []),  # its own controls only
    ("changesHtml(__answer, 'a week earlier')", ["api"])])
def test_a_click_opens_a_workload_from_what_changed_and_never_from_the_toolbar(draw, opened):
    """The click lands inside the drawn HTML, so `closest` finds any attribute that HTML has."""
    page = Page()
    answer = {"found": True, "source": "NR", "factor": 2, "start": iso(SPAN[0]), "end": iso(SPAN[1]), "queries": [],
              "then": {"start": iso(WEEK[0]), "end": iso(WEEK[1])}, "rows": cc.compare([work("api", restarts=4)], [work("api")], 2)}
    page.run(f"globalThis.__answer = {json.dumps(answer)}; globalThis.__opened = [];"
             "openWorkloadPage = (body, node, target) => __opened.push(target.workload ?? target);")
    page.run(f"""const html = {draw};
      const closest = (selector) => {{
        const name = (/^\\[([a-z-]+)\\]$/.exec(selector) || [])[1], found = name && new RegExp(`[ ]${{name}}=(?:"([^"]*)"|'([^']*)')`).exec(html);
        if (!found) return null;
        const key = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        const value = (found[1] ?? found[2]).replaceAll("&quot;", '"');
        return {{ dataset: {{ [key]: value }}, closest: () => null }}; }};
      exportFrom = () => {{}};
      const click = workloadsClick({{ querySelector: () => null }}, {{ id: "c" }}, {{}}, false, null);
      click({{ target: {{ closest: (s) => (s === "[data-all-export]" ? null : closest(s)) }} }});""")
    assert [str(o).rsplit("/", 1)[-1] for o in page.js("__opened")] == opened


def test_what_changed_lists_what_moved_and_folds_the_rest():
    page = Page()
    rows = cc.compare([work("api", restarts=41, restarted_pods=10, first_restart=iso(SPAN[0], 5), last_restart=iso(SPAN[0], 50)), work("calm")], [work("api"), work("calm")], 2)
    answer = {"found": True, "source": "NR", "factor": 2, "start": iso(SPAN[0]), "end": iso(SPAN[1]), "then": {"start": iso(WEEK[0]), "end": iso(WEEK[1])}, "rows": rows, "queries": []}
    html = page.call("changesHtml", answer, "a week earlier")
    assert html.startswith('<div class="src-line">') and "Source: NR" in html
    assert "1 of 2 workloads changed" in html and "More restarts" in html and "10 of 10 pods, " in html and "1 about the same" in html
    assert "data-changed-workload=" in html and "data-workload=" not in html and "200% of what they were" in html
    apart = page.call("changesHtml", {**answer, "rows": cc.compare([work("new")], [work("old")], 2)}, "a week earlier")
    assert "Runs now, didn't then" in apart.replace("&#39;", "'") and "Ran then, doesn't now" in apart.replace("&#39;", "'")
    assert "Nothing moved" in page.call("changesHtml", {**answer, "rows": rows[1:]}, "a week earlier")
    assert "no &lt;b&gt;" in page.call("changesHtml", {"found": False, "reason": "no <b>"}, "a week earlier")


def test_what_changed_offers_the_hours_before_when_only_the_other_time_is_empty():
    assert cc.read(FakeClient(posts={"/logs": by_time(table(["Namespace"], []), table(["Namespace"], []))}), CLUSTER, SPAN, WEEK, 2)["missing"] == "now"
    page, none = Page(), {"found": False, "reason": "Nothing for the time to compare with: x", "queries": []}
    offered = lambda **answer: "data-inc-before" in page.call("changesHtml", {**none, **answer}, "a week earlier")
    assert offered(missing="then", **{"with": "week"})
    assert not offered(missing="then", **{"with": "before"}) and not offered(missing="now", **{"with": "week"}) and not offered(**{"with": "week"})
