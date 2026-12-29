"""Pods in trouble the HPA won't help: at their CPU or memory limit (red), or far over its target while the average is
under it (yellow). The console names them and says why no pod is added, on Workloads, Overview and Triage."""
import copy
import json
from datetime import datetime, timezone

import pytest

from healthconsole.core import checks, config
from healthconsole.core.model import CRITICAL, INFO, WARNING
from healthconsole.core.explore import aks, aks_checks, workload_problems
from tests.page import Page

NOW = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)
CFG = aks_checks.Thresholds()


def pod(name, ready=True, started="2026-12-25T10:00:00Z", requests=("500m", "1Gi")):
    return {"metadata": {"namespace": "shop", "name": f"api-7d9f8c6b5-{name}", "ownerReferences": [{"kind": "ReplicaSet", "name": "api-7d9f8c6b5"}]},
            "spec": {"nodeName": "n1", "containers": [{"name": "app", "resources": {"requests": dict(zip(("cpu", "memory"), requests))}}]},
            "status": {"phase": "Running", "startTime": started, "containerStatuses": [{"name": "app", "ready": ready, "restartCount": 0}]}}


def reading(p, cpu, memory="512Mi"):
    return {"metadata": dict(p["metadata"]), "containers": [{"name": "app", "usage": {"cpu": cpu, "memory": memory}}]}


def hpa(target=70, metric="cpu", current=10, desired=10, kind="Resource"):
    return {"metadata": {"namespace": "shop", "name": "api"},
            "spec": {"scaleTargetRef": {"kind": "Deployment", "name": "api"}, "minReplicas": 2, "maxReplicas": 20, "metrics": [
                {"type": kind, "resource": {"name": metric, "target": {"type": "Utilization", "averageUtilization": target}}}]},
            "status": {"currentReplicas": current, "desiredReplicas": desired}}


HOT, CALM = pod("hot00"), [pod(f"calm{i}") for i in range(9)]
PODS = [HOT, *CALM]
METRICS = [reading(HOT, "1900m")] + [reading(p, "100m") for p in CALM]


def found(h=None, pods=PODS, metrics=METRICS, cfg=CFG):
    return aks_checks.hot_pods(h or hpa(), pods, aks_checks.pod_use(pods, metrics), cfg, "Deployment/api", NOW)


def test_one_hot_pod_the_average_hides_is_named():
    [f] = found()  # 380% and nine at 20%: 56% on average, under 70%
    assert f["problem"] == "1 of 10 pods uses 380% of its CPU request while the average is 56%: api-7d9f8c6b5-hot00"
    assert "under its 70% target" in f["why"] and f["severity"] == "MEDIUM" and f["kind"] == "now"
    assert f["pods"] == [{"namespace": "shop", "pod": "api-7d9f8c6b5-hot00"}]
    assert f["rule"]["setting"] == "aks.hpa_overshoot_percent"


def test_memory_and_several_hot_pods():
    metrics = [reading(p, "10m", "1300Mi" if i < 4 else "100Mi") for i, p in enumerate(PODS)]
    [f] = found(hpa(metric="memory"), metrics=metrics)
    assert f["problem"].startswith("4 of 10 pods use up to 127% of their memory request while the average is 57%: ") and "and 1 more" in f["problem"]


def test_nothing_is_said_when_the_hpa_acts_or_the_reading_is_normal():
    assert not found(hpa(desired=12))  # it's adding pods, for this metric or another
    assert not found(hpa(target=50))  # the average is over the target: it will
    assert not found(hpa(kind="ContainerResource"))  # one container's share, not the pod's
    assert not found(metrics=[reading(HOT, "500m")] + METRICS[1:])  # 100%, under 1.5 × 70%
    assert not found(cfg=aks_checks.Thresholds.from_settings({**config.DEFAULTS["aks"], "hpa_overshoot_percent": 600}))
    for unlike in (pod("hot00", ready=False), pod("hot00", started="2026-12-26T17:58:00Z"), pod("hot00", requests=("0", "1Gi")), pod("hot00", requests=())):
        assert not found(pods=[unlike, *CALM])  # not serving, warming up, or nothing reserved to compare with
    assert not found(pods=[HOT], metrics=METRICS[:1]) and not found(metrics=[])


def test_workloads_lists_it_on_its_row_with_the_pod_to_open():
    deployment = {"metadata": {"namespace": "shop", "name": "api"}, "status": {"readyReplicas": 10},
                  "spec": {"replicas": 10, "template": {"metadata": {}, "spec": HOT["spec"]}}}
    replicaset = {"metadata": {"namespace": "shop", "name": "api-7d9f8c6b5", "ownerReferences": [{"kind": "Deployment", "name": "api"}]}}
    other = copy.deepcopy(HOT)
    other["metadata"].update(name="other-1", ownerReferences=[])
    result = aks_checks.analyze({"Deployment": [deployment]}, [*PODS, other], [replicaset], [], [hpa()], [], [], [*METRICS, reading(other, "4")], [])
    k = {"available": True, "findings": result["findings"], "events": [], "workload_rows": []}
    groups = workload_problems.problems([], {"available": False}, k)["groups"]
    [row] = [g for g in groups if g["workload"] == "Deployment/api"]
    assert row["pods"] == ["api-7d9f8c6b5-hot00"]
    assert any(s["text"].startswith("1 of 10 pods uses 380%") and s["severity"] == "MEDIUM" for s in row["signals"])


def test_overviews_read_finds_it_too_and_leaves_kubernetes_own_namespaces_out():
    [f] = aks.pod_trouble([hpa()], PODS, METRICS, CFG, NOW)
    assert (f["namespace"], f["workload"]) == ("shop", "Deployment/api")
    system = copy.deepcopy((hpa(), PODS, METRICS))
    for item in (system[0], *system[1], *system[2]):
        item["metadata"]["namespace"] = "kube-system"
    assert aks.pod_trouble([system[0]], system[1], system[2], CFG, NOW) == []


@pytest.mark.parametrize("count", [1, 7])
def test_overview_says_it_in_yellow_and_badges_workloads(count):
    page, one = Page(), found()[0]
    hot = [{**one, "workload": f"Deployment/api{i}"} for i in range(count)]
    data = {"available": True, "source": "kubernetes", "nodes": [], "pools": [], "unplaced": [], "pool_workloads": {}, "pod_trouble": hot}
    rows = page.call("clusterFindings", data)
    assert rows[0]["text"] == "shop / api0: " + one["problem"] and all(r["status"] == "warning" for r in rows)
    page = overview_page(data)
    page.wait("renderClusterAttention(state.exploreNode)")
    [badge] = [b for b in page.js("__badges") if b[0] == "workloads"]
    assert badge[:3] == ["workloads", count, "warning"]
    listed = page.js(LISTED_HTML)
    assert listed.count("attn-row") == min(count, 6) and ("2 more like these" in listed) == (count == 7)
    assert "pill warning" in listed and "pill critical" not in listed


# ---- pods at their limit, and why the HPA isn't reacting

def limited(p, cpu="2", memory="2Gi"):
    p = copy.deepcopy(p)
    p["spec"]["containers"][0]["resources"]["limits"] = {k: v for k, v in (("cpu", cpu), ("memory", memory)) if v}
    return p


LIMITED = [limited(p) for p in PODS]


def reds(h=None, pods=LIMITED, metrics=METRICS, failed=()):
    return [f for f in aks.pod_trouble([h] if h else [], pods, metrics, CFG, NOW, failed) if f["severity"] == "HIGH"]


def current(h, value, metric="cpu"):
    h["status"]["currentMetrics"] = [{"type": "Resource", "resource": {"name": metric, "current": {"averageUtilization": value}}}]
    return h


def test_pods_at_their_limit_are_named_once_in_red():
    found = aks.pod_trouble([current(hpa(), 56)], LIMITED, METRICS, CFG, NOW)
    [f] = found  # the yellow line would only repeat the same pod
    assert f["severity"] == "HIGH" and f["container"] == "app" and f["pods"] == [{"namespace": "shop", "pod": "api-7d9f8c6b5-hot00"}]
    assert f["problem"] == "CPU 1900m in its busiest pod is 95% of the limit 2000m; 1 of 10 pods over 80% of it: api-7d9f8c6b5-hot00"
    assert f["why"].endswith("its HPA scales on the average, 56% against a 70% target, so it adds no pod")


def test_why_no_pod_is_added_in_each_case():
    why = lambda h=None, **k: reds(h, **k)[0]["why"].partition("; ")[2].partition("; ")[2]  # noqa: E731
    memory = {"metrics": [reading(HOT, "10m", "2000Mi")] + METRICS[1:]}
    assert reds(hpa(), **memory)[0]["why"].endswith("; its HPA scales on CPU only, so memory never adds a pod")
    assert why() == "it has no HPA, so no pod is added"
    at_max = hpa(current=20, desired=20)
    assert why(at_max) == "its HPA is at its maximum of 20, so it adds no pod"
    for silent in (why(hpa(desired=12)), why(current(hpa(), 90)), why(failed=("hpas",))):
        assert silent == ""  # it's adding pods, it's about to, or the HPAs couldn't be read: nothing false is said


def test_a_pod_without_a_limit_or_under_it_is_not_red():
    assert not reds(hpa(), pods=PODS) and not reds(hpa(), metrics=[reading(HOT, "1500m")] + METRICS[1:])


def test_a_sidecar_added_as_the_pod_starts_counts_on_workloads_too():
    deployment = {"metadata": {"namespace": "shop", "name": "api"}, "status": {"readyReplicas": 1},
                  "spec": {"replicas": 1, "template": {"metadata": {}, "spec": HOT["spec"]}}}
    replicaset = {"metadata": {"namespace": "shop", "name": "api-7d9f8c6b5", "ownerReferences": [{"kind": "Deployment", "name": "api"}]}}
    p, m = copy.deepcopy(HOT), reading(HOT, "100m")
    p["spec"]["containers"].append({"name": "proxy", "resources": {"limits": {"memory": "100Mi"}}})
    m["containers"].append({"name": "proxy", "usage": {"cpu": "1m", "memory": "99Mi"}})
    result = aks_checks.analyze({"Deployment": [deployment]}, [p], [replicaset], [], [], [], [], [m], [])
    [f] = [f for f in result["findings"] if f["severity"] == "HIGH"]
    assert f["container"] == "proxy" and f["problem"].startswith("Memory 99Mi is 99% of the limit")
    assert result["workloads"][0]["severity"] == "HIGH"


def test_overview_puts_the_red_ones_first():
    page, red, yellow = Page(), reds(hpa())[0], found()[0]
    data = {"available": True, "source": "kubernetes", "nodes": [], "pools": [], "unplaced": [], "pool_workloads": {},
            "pod_trouble": [red, {**red, "problem": "another"}, {**yellow, "workload": "Deployment/web"}]}
    assert [r["status"] for r in page.call("clusterFindings", data)] == ["critical", "critical", "warning"]


# ---- across clusters: Triage's Check pods and detectors

def triage(monkeypatch, pods, metrics, failed=None):
    monkeypatch.setattr(aks, "_connect", lambda *a: (object(), ""))
    monkeypatch.setattr(aks, "read_lists", lambda k, names: ({"pods": pods, "pod_metrics": metrics, "hpas": [hpa()]}, failed or {}))
    row = {"problems": []}
    assert checks._pods_from_kubernetes(None, "/c/aks", row, 24, {**config.DEFAULTS["aks"]})
    return row["problems"]


def test_triage_names_the_workloads_in_red_and_yellow(monkeypatch):
    assert triage(monkeypatch, LIMITED, METRICS) == [(CRITICAL, "1 workload with pods at their CPU or memory limit: shop/api")]
    assert triage(monkeypatch, PODS, METRICS) == [(WARNING, "1 workload with a pod far busier than the rest, which the HPA won't act on: shop/api")]
    assert triage(monkeypatch, PODS, [reading(p, "100m") for p in PODS]) == []


def test_triage_says_when_the_use_could_not_be_read_without_losing_the_readiness_check(monkeypatch):
    [(status, text)] = triage(monkeypatch, LIMITED, [], {"pod_metrics": "no metrics-server"})
    assert status == INFO and text == "pods' CPU and memory not checked: no metrics-server"


# ---- the Workloads tab's count: workloads, on Overview and inside the tab

def pod_row(name, workload="Deployment/api", **over):
    return {"namespace": "shop", "pod": name, "workload": workload, "phase": "Running", "ready": 1, "containers": 1, "reason": "", **over}


def look_node(name, **over):
    return {"name": name, "pool": "web", "ready": True, "problems": [], "events": [], "status": "healthy", "pods": {"not_ready": 0}, "pod_list": [], **over}


AHEAD = {"title": "Degraded", "count": 1, "details": "", "last": "2026-12-26T00:00:00Z", "deadline": "2027-01-06T00:00:00Z", "deadline_passed": False}

LISTED_HTML = '$("ov-cluster").innerHTML'
FINE, NOTES = '$("ov-cluster-fine").innerHTML', '$("ov-cluster-notes").innerHTML'
QUIET_HOST = {"available": True, "days": 30, "failed": 0, "nodes": {}}


def overview_page(nodes_data, host=None):
    """A cluster's Overview with these answers; `signalsNoneNote` and the "Nothing needs attention" line are watched."""
    page = Page()
    page.run("""state.exploreNode = { id: "/C/aks", type: AKS_TYPE }; globalThis.__badges = []; globalThis.__notNothing = 0;
      setTabBadge = (...a) => __badges.push(a); signalsNoneNote = () => { __notNothing += 1; }; $("ov-ok").classList.add("hidden");""")
    page.run(f"exploreGet = (view) => Promise.resolve(view === 'nodes' ? {json.dumps(nodes_data)} : {json.dumps(host or {'available': False, 'reason': ''})});")
    return page


BROKEN = {"available": True, "source": "kubernetes", "nodes": [], "pools": [], "pool_workloads": {}, "pod_trouble": [], "unplaced": [
    pod_row("api-1", ready=0, reason="CrashLoopBackOff"), pod_row("api-2", ready=0), pod_row("fine", "Deployment/fine"),
    pod_row("old", "Deployment/old", phase="Failed", leftover=True), pod_row("alone", "", phase="Pending", ready=0)]}


def test_overview_badges_the_workloads_in_trouble_not_its_own_lines():
    page = overview_page(BROKEN)
    page.wait("renderClusterAttention(state.exploreNode)")
    assert page.js("__badges[0]")[:3] == ["workloads", 2, "critical"]  # api once, and the pod on its own
    assert "workloads with problems" not in page.js(LISTED_HTML)


def test_the_tab_s_own_count_replaces_overview_s_while_its_read_is_kept():
    page = overview_page(BROKEN)
    groups = [{"namespace": "shop", "workload": f"Deployment/w{i}", "severity": "HIGH"} for i in range(10)] + [{"namespace": "", "workload": "", "severity": "LOW"}]
    page.run(f"""verdictHtml = problemsTable = aksPart = () => ""; exploreCache.set("/c/aks|workloads|{{}}", 1);
      const box = {{ querySelector: () => ({{}}) }}; renderProblems({{ querySelector: () => box }}, {{ groups: {json.dumps(groups)}, verdict: {{}} }});""")
    assert page.js("__badges.filter((b) => b[0] === 'workloads')[0]")[:3] == ["workloads", 10, "critical"]
    page.wait("renderClusterAttention(state.exploreNode)")
    assert page.js("__badges.filter((b) => b[0] === 'workloads')[1]")[:3] == ["workloads", 10, "critical"] and "10 workloads with problems" in page.js(LISTED_HTML)
    page.run("clearExploreCache();")  # read again: Overview's own count until Workloads is opened
    page.wait("renderClusterAttention(state.exploreNode)")
    assert page.js("__badges.filter((b) => b[0] === 'workloads')[2]")[1] == 2


def test_the_workloads_toolbar_keeps_rare_actions_under_more():
    page = Page()
    html = page.js('wlToolbarHtml({ look_back_defaults: { restarts: 1, oomkilled: 24, events: 1 } }, { available: true }, { available: true }, false, null)')
    menu = html[html.index("data-tool-menu"):html.index('class="showing')]
    assert all(x in menu for x in ('data-aks-parts="open"', 'data-aks-parts="close"', 'data-all-export="csv"')) and "aks-filter" not in menu
    assert "restarts 1 h · OOM kills 24 h · warning events 1 h" in html and "the rest right now" not in html


@pytest.mark.parametrize("sections, buttons", [(1, 0), (2, 2)])
def test_a_jump_bar_shows_only_with_somewhere_else_to_go(sections, buttons):
    page = Page()
    page.run(f"""const bar = {{}}, tools = {{ dataset: {{}}, wired: true, querySelector: (s) => (s === ".jump-bar" ? bar : null) }};
      const parts = Array.from({{ length: {sections} }}, (_, i) => ({{ dataset: {{ jump: "S" + i }}, closest: () => null }}));
      renderTabTools({{ querySelector: (s) => (s === ".tab-tools" ? tools : null), querySelectorAll: (s) => (s === "[data-jump]" ? parts : []) }});
      globalThis.__bar = bar.innerHTML;""")
    assert page.js("__bar").count("data-jump-to") == buttons


def go_to(ns, listed, complete, answer=()):
    """Go to workload's box, clicked with a namespace picked: `__menu()` is what it lists."""
    page = Page()
    page.run(f"""$("aks-ns").value = {json.dumps(ns)}; $("aks-go").value = ""; $("aks-go-list").querySelectorAll = () => [];
      globalThis.__reads = []; globalThis.__opened = []; openWorkloadPage = (b, n, w) => __opened.push(w.workload);
      api = async (path, o) => {{ __reads.push(o.params.namespace); return {{ workloads: {json.dumps(list(answer))} }}; }};
      globalThis.__fire = (type, event = {{}}) => $("aks-go").listeners[type].forEach((f) => f({{ preventDefault() {{}}, ...event }}));
      globalThis.__menu = () => $("aks-go-list").innerHTML;
      wireGoTo({{}}, {{ id: "/c" }}, {json.dumps(listed)}, null, {json.dumps(complete)}); __fire("click");""")
    return page


LISTED = [{"namespace": n, "kind": "Deployment", "name": w} for n, w in
          [("shop", f"w{i:02}") for i in range(20, 0, -1)] + [("other", "api")]]


def test_go_to_workload_lists_every_workload_of_the_picked_namespace():
    page = go_to("shop", LISTED, True)
    menu = page.js("__menu()")
    assert menu.count("data-go=") == 20 and menu.index("w01") < menu.index("w20") and "api" not in menu and page.js("__reads") == []
    page.run('__fire("keydown", { key: "Enter" });')
    assert page.js("__opened") == []  # nothing picked yet
    page.run('__fire("keydown", { key: "ArrowDown" }); __fire("keydown", { key: "Enter" });')
    assert page.js("__opened") == ["w01"]
    page.run('$("aks-go").value = "api"; __fire("input");')
    assert "other" in page.js("__menu()")  # typing still finds any namespace's


def test_go_to_workload_asks_for_a_namespace_and_reads_one_the_list_lacks():
    assert "Pick a namespace to list its workloads" in go_to("", LISTED, True).js("__menu()")
    page = go_to("shop", LISTED[:1], False, [{"kind": "Deployment", "name": "found"}])  # only the ones in trouble were known
    assert page.js("__reads") == ["shop"]
    page.wait("Promise.resolve()")
    page.run('__fire("click");')
    assert "found" in page.js("__menu()") and "w20" in page.js("__menu()")
    assert go_to("new", LISTED, True).js("__reads") == ["new"]


# ---- one line per finding, one colour per workload, a flagged pool explained

def test_what_is_wrong_in_a_cluster_is_said_once_worst_first_then_nodes_pods_capacity():
    full = {**POOL, "can_grow": False, "shapes": [], "not_ready": 0}
    greedy = {"over_memory": [{"namespace": "shop", "workload": "Deployment/greedy", "memory": 2, "memory_request": 1}]}
    down = look_node("n2", ready=False, status="critical", problems=["NotReady"])
    nodes = [look_node("n1", events=[{}], pods={"not_ready": 2}, pod_list=[pod_row("web-1", ready=0, reason="ImagePullBackOff")]), down]
    page = overview_page({**BROKEN, "nodes": nodes, "pools": [full], "pool_workloads": {"web": greedy}, "pool_requests_warn": 0.8,
                          "pod_trouble": [{**found()[0]}]}, {**QUIET_HOST, "nodes": {"n1": {"gone": False, "events": [AHEAD]}, "n9": {"gone": False, "events": [{**AHEAD, "deadline": None}]}}})
    page.wait("renderClusterAttention(state.exploreNode)")
    rows = page.js(LISTED_HTML).split('<div class="attn-row">')[1:]
    want = [("critical", "1 of 2 nodes not ready"), ("critical", "Azure will move n1"), ("critical", "4 of 5 pods not ready"),
            ("warning", "1 node with warning events"), ("warning", "1 node Azure reported problems with"), ("warning", "shop / api: 1 of 10 pods"),
            ("warning", "1 pool over 80% reserved that can't grow"), ("warning", "1 workload using more memory than it reserves")]
    assert len(rows) == len(want)
    for row, (status, text) in zip(rows, want):
        assert f"pill {status}" in row and text in row.replace("&#39;", "'"), (text, row)
    # The pods' own kinds are part of their one line, and the nodes they're on are a click away.
    assert "2 crash-looping or unable to start · 1 Pending" in rows[2] and "on 1 node ›" in rows[2]


def test_what_is_fine_is_one_line_above_and_only_what_was_read():
    page, roomy = Page(), {**POOL, "req_cpu": 40, "shapes": [], "not_ready": 0}
    data = {"available": True, "source": "kubernetes", "pool_requests_warn": 0.8, "pools": [roomy], "nodes": [look_node("n1", pod_list=[
        pod_row("a"), pod_row("done", phase="Succeeded", ready=0)]), look_node("n2")]}
    assert page.call("clusterFineHtml", data, None) == '<p class="ok">✓ 2 nodes ready · ✓ 1 pod ready · ✓ 1 pool with room for new pods</p>'
    assert "✓ Azure reports no problem" in page.call("clusterFineHtml", data, QUIET_HOST)
    for host in ({**QUIET_HOST, "failed": 1}, {"available": False}, {**QUIET_HOST, "nodes": {"n1": {"gone": False, "events": [{}]}}}):
        assert "Azure" not in page.call("clusterFineHtml", data, host)
    broken = {**BROKEN, "nodes": [look_node("n1", ready=False)], "pools": [{**POOL, "can_grow": False}], "pool_requests_warn": 0.8}
    assert page.call("clusterFineHtml", broken, None) == "" == page.call("clusterFineHtml", {"available": False}, None)


FINE_CLUSTER = {"available": True, "source": "kubernetes", "nodes": [look_node("n1")], "pools": [], "pool_workloads": {}, "pod_trouble": [], "unplaced": []}


@pytest.mark.parametrize("data, host, clear", [
    (FINE_CLUSTER, QUIET_HOST, True), (FINE_CLUSTER, {**QUIET_HOST, "nodes": {"n1": {"gone": False, "recovered": True, "events": [{}]}}}, True),
    (FINE_CLUSTER, {**QUIET_HOST, "failed": 1}, False), (FINE_CLUSTER, {"available": False, "reason": "no role"}, False), (BROKEN, QUIET_HOST, False),
    ({**FINE_CLUSTER, "source": "container_insights"}, QUIET_HOST, False), ({"available": False, "reason": "off VPN"}, QUIET_HOST, False)])
def test_nothing_needs_attention_only_once_everything_was_read_and_is_fine(data, host, clear):
    page = overview_page(data, host)
    page.wait("renderClusterAttention(state.exploreNode)")
    assert (not page.js('$("ov-ok").classList.contains("hidden")'), page.js("__notNothing") == 0) == (clear, clear)


def test_nothing_needs_attention_waits_for_azure_s_events():
    page = overview_page(FINE_CLUSTER)
    page.run("const answer = exploreGet; exploreGet = (view) => (view === 'nodes' ? answer(view) : new Promise(() => {})); renderClusterAttention(state.exploreNode);")
    page.wait("Promise.resolve().then(() => 0).then(() => 0)")
    assert "Reading Azure" in page.js(LISTED_HTML) and page.js('$("ov-ok").classList.contains("hidden")')


def test_nodes_azure_will_move_are_named_up_to_the_cap_then_counted():
    page = Page()
    page.at("2026-12-27T12:00:00Z")
    event = {"deadline": "2026-12-30T00:00:00Z", "deadline_passed": False, "title": "failing", "at": "2026-12-27T00:00:00Z"}
    cap = page.js("FINDINGS_SHOWN")
    rows = page.call("hostFindings", {"nodes": {f"n{i}": {"gone": False, "events": [event]} for i in range(cap + 2)}})
    assert len(rows) == cap + 1 and rows[-1]["text"] == "Azure will move 2 more nodes" and rows[-1]["target"] == {"tab": "nodes", "problems": True}


def test_all_workloads_has_one_colour_a_row_and_the_broken_ones_first():
    page = Page()
    rows = [{"namespace": "shop", "workload": f"Deployment/{n}", "kind": "Deployment", "desired": 3, "ready": ready, "setup": setup, "severity": "HIGH"}
            for n, ready, setup in (("calm", 3, 4), ("slow", 3, 0), ("down", 1, 0))]
    groups = [{"namespace": "shop", "workload": "Deployment/slow", "severity": "MEDIUM", "signals": [{"severity": "MEDIUM", "text": "busy pod"}]},
              {"namespace": "shop", "workload": "Deployment/down", "severity": "HIGH", "signals": [
                  {"severity": "MEDIUM", "text": "restarts"}, {"severity": "HIGH", "text": "2 of 3 not <ready>"}]}]
    html = page.call("allWorkloadsTable", {"workload_rows": rows}, groups)
    drawn = html.split("<tr")[2:]
    assert [next(n for n in ("down", "slow", "calm") if f"Deployment/{n}" in r or f">{n}<" in r) for r in drawn] == ["down", "slow", "calm"]
    assert [r.count('class="pill') for r in drawn] == [1, 1, 0]
    assert 'class="worse">1/3' in drawn[0] and "2 of 3 not &lt;ready&gt;" in drawn[0] and "+1 more" in drawn[0]
    assert "worse" not in drawn[2] and "✓" in drawn[2] and '<span class="muted" data-v="4">4</span>' in drawn[2]


POOL = {"pool": "web", "nodes": 2, "max_nodes": 5, "can_grow": True, "profile": {"autoscale": True, "max": 5},
        "req_cpu": 82, "alloc_cpu": 100, "used_cpu": 16, "req_mem": 37, "alloc_mem": 100, "used_mem": 14}
POOL_NODES = [{"pool": "web", "status": "healthy", "problems": [], "cpu": {"requested_pct": p, "used_pct": 16}, "memory": {"requested_pct": 37, "used_pct": 14}} for p in (74, 93)]


def test_a_flagged_pool_says_why_while_its_nodes_look_fine():
    page = Page()
    html = page.call("poolStoryHtml", POOL, POOL_NODES, 0.8)
    assert "82% of its CPU</strong> (each node: 74% to 93%)" in html and "right now they use 16% of the CPU" in html
    assert "nodes themselves are healthy" in html and "from 2 to 5 nodes" in html and "memory" not in html
    assert "nothing to do now" in html and "yellow" not in html
    stuck = page.call("poolStoryHtml", {**POOL, "can_grow": False}, [{**POOL_NODES[0], "status": "warning"}], 0.8)
    assert "Why this pool is yellow" in stuck and "at its maximum" in stuck and "healthy" not in stuck and "can grow" not in stuck
    assert "pool-story" not in page.call("poolStoryHtml", {**POOL, "req_cpu": 80, "can_grow": False}, POOL_NODES, 0.8)
    unread = page.call("poolStoryHtml", {**POOL, "can_grow": None}, [{**n, "cpu": {"requested_pct": 82, "used_pct": None}} for n in POOL_NODES], 0.8)
    assert "right now" not in unread and "waits as Pending." in unread


# ---- a workload's page: the tab it opens on, and a running pod's YAML

FAKE_BODY = """const el = () => ({ innerHTML: "", classList: { add() {}, remove() {}, toggle() {} }, scrollTop: 0, dataset: {}, querySelector: () => el(), querySelectorAll: () => [], closest: () => null });
  globalThis.__body = el(); globalThis.__views = []; navRecord = () => {}; openWorkload = () => __views.push(stored.get("ahc.wlView") || "overview");
  globalThis.__open = (name) => openWorkloadPage(__body, { id: "/c/aks" }, { namespace: "shop", kind: "Deployment", workload: name });"""


@pytest.mark.parametrize("remember, last", [(False, "overview"), (True, "incident")])
def test_another_workload_opens_on_overview_and_the_same_one_keeps_its_tab(remember, last):
    page = Page()
    page.run(FAKE_BODY + f"""state.rememberViews = {json.dumps(remember)};
      __open("api"); stored.set("ahc.wlView", "incident"); __open("api"); __open("web");""")
    assert page.js("__views") == ["overview", "incident", last]


def test_a_running_pod_shows_the_first_pod_s_yaml_and_the_one_picked():
    page = Page()
    page.run("""const chip = (pod) => ({ dataset: { yamlPod: pod }, classList: { toggle(_c, on) { if (on) __on.push(pod); } }, setAttribute() {} });
      globalThis.__on = []; globalThis.__asked = []; const chips = [chip("a"), chip("b")], on = {}, picked = {};
      globalThis.__out = { dataset: {}, isConnected: true, innerHTML: "" };
      const shown = { innerHTML: "", addEventListener: (k, f) => { on[k] = f; }, querySelectorAll: () => chips,
        querySelector: (s) => (s === ".yaml-pod-out" ? __out : s === "[data-yaml-pod]" ? chips[0] : null) };
      const box = { querySelectorAll: () => [], querySelector: (s) => (s === ".yaml-shown" ? shown : { addEventListener: (_k, f) => { picked.f = f; } }) };
      api = (path, { params }) => { __asked.push([path, params.kind, params.name]); return Promise.resolve(params.name === "b" ? { available: false, reason: "no <role>" } : { available: true, name: params.name }); };
      yamlViewHtml = (y) => `YAML of ${y.name}`; yamlObjectHtml = () => "";
      wireWorkloadYaml(box, { objects: [{}], history: {} }, { overview: { namespace: "shop" }, pods: [{ pod: "a" }, { pod: "b" }] }, "/c/aks", {});
      globalThis.__pick = (key) => picked.f({ target: { closest: () => ({ dataset: { yamlPick: key } }) } });
      globalThis.__chip = (i) => on.click({ target: { closest: () => chips[i] } });""")
    page.wait("(__pick('pods'), Promise.resolve().then(() => 0).then(() => 0).then(() => 0))")
    assert page.js("__out.innerHTML") == "YAML of a" and page.js("__asked") == [["api/kube/yaml", "Pod", "a"]]
    page.wait("(__chip(1), Promise.resolve().then(() => 0).then(() => 0).then(() => 0))")
    assert "no &lt;role&gt;" in page.js("__out.innerHTML") and page.js("__on") == ["a", "b"]
    page.wait("(__chip(0), Promise.resolve().then(() => 0).then(() => 0).then(() => 0))")
    assert page.js("__out.innerHTML") == "YAML of a" and len(page.js("__asked")) == 2  # read once


def test_setup_advice_counts_configuration_findings_only():
    deployment = {"metadata": {"namespace": "shop", "name": "api"}, "spec": {"replicas": 10, "template": {"metadata": {}, "spec": HOT["spec"]}}}
    result = aks_checks.analyze({"Deployment": [deployment]}, PODS, [], [], [], [], [], METRICS, [])
    row, own = result["workloads"][0], result["findings"]
    advice = [f for f in own if f["workload"] == "Deployment/api" and f["kind"] == aks_checks.CONFIG and f["severity"] != "INFO"]
    assert row["setup"] == len(advice) > 0 and row["findings"] > row["setup"]


# ---- yellow only when something needs attention

@pytest.mark.parametrize("can_grow, yellow", [(True, False), (False, True), (None, True)])
def test_a_nearly_full_pool_is_yellow_only_when_no_node_can_be_added(can_grow, yellow):
    page, pool = Page(), {**POOL, "can_grow": can_grow, "shapes": [], "not_ready": 0}
    table = page.call("poolsTable", [pool], True, 0.8)
    fills = page.call("poolWhyHtml", [pool], {}, 0.8)
    capacity = " ".join(f["text"] for f in page.call("clusterFindings", {"available": True, "source": "kubernetes", "nodes": [], "pools": [pool], "pool_requests_warn": 0.8}))
    assert ("txt-warning" in table, "warning" in fills, "1 pool over 80% reserved" in capacity) == (yellow,) * 3
    assert "82% of its CPU" in fills and ("that can't grow" in capacity) == (can_grow is False)


def test_a_fixed_or_full_size_pool_with_room_isn_t_yellow():
    page, roomy = Page(), {**POOL, "req_cpu": 40, "can_grow": False, "nodes": 5, "shapes": [], "not_ready": 0}
    for profile in ({"autoscale": True, "max": 5}, {"autoscale": False}, {"autoscale": False, "stopped": True}):
        html = page.call("poolsTable", [{**roomy, "profile": profile}], True, 0.8)
        assert "warning" not in html and "near" not in html
    fine = page.call("clusterFineHtml", {"available": True, "source": "kubernetes", "nodes": [], "pools": [{**roomy, "profile": {"autoscale": True, "max": 5}}],
                                         "pool_requests_warn": 0.8}, None)
    assert "✓ 1 pool with room for new pods" in fine


def test_nodes_already_replaced_are_told_without_a_warning():
    host = {"available": True, "days": 30, "failed": 0, "nodes": {"n1": {"gone": True, "events": [{"title": "Degraded", "count": 1, "details": ""}]}}}
    page = Page()
    note, tab = page.call("clusterNotesHtml", {"available": True, "source": "kubernetes"}, host), page.call("hostSummaryHtml", host, [])
    assert page.call("hostFindings", host) == [] and "1 node replaced after Azure's events" in note and "pill" not in note
    assert "warning" not in tab and "gone now" in tab


@pytest.mark.parametrize("cpu, memory, amber", [(10, 50, False), (150, 50, False), (50, 150, True)])
def test_top_consumers_are_amber_only_for_memory_above_what_is_reserved(cpu, memory, amber):
    top = {"available": True, "cpu_idle": 0.3, "cpu_idle_rule": {"basis": "threshold", "setting": "", "value": ""}, "by_cpu": [
        {"namespace": "shop", "workload": "Deployment/api", "pod_count": 1, "pods": [], "cpu": cpu, "cpu_request": 100, "memory": memory, "memory_request": 100}]}
    html = Page().call("topConsumersHtml", top, [{"alloc_cpu": 1000, "alloc_mem": 1000}], "cpu")
    assert ('class="near"' in html) == amber


@pytest.mark.parametrize("restarts, amber", [(4, False), (5, True)])
def test_a_week_s_restarts_turn_amber_from_the_setting(restarts, amber):
    k = {"available": True, "restarts_warn": 5, "workload_rows": [{"namespace": "shop", "workload": "Deployment/api", "kind": "Deployment", "desired": 1, "ready": 1}]}
    html = Page().call("memoryScalingHtml", k, {"workloads": [{"namespace": "shop", "workload": "api", "restarts": restarts}]})
    assert (f'data-v="{restarts}" class="near"' in html) == amber


def test_a_completed_pod_s_page_isn_t_yellow():
    page = Page()
    done = {"missing": [], "summary": {"name": "job-1", "namespace": "shop", "phase": "Succeeded"}, "events": [], "volumes": [], "scheduling": {"node_selector": {}, "affinity": [], "tolerations": []},
            "conditions": [{"type": "Ready", "status": "False", "reason": "PodCompleted"}],
            "containers": [{"name": "job", "role": "app", "state": "terminated", "reason": "Completed", "ready": False, "cpu": {}, "memory": {}}]}
    draw = lambda d: page.call("podDetailHtml", d)  # noqa: E731
    html = draw(done)
    assert "pill warning" not in html
    stuck = {**done, "summary": {**done["summary"], "phase": "Running"}, "conditions": [{"type": "Ready", "status": "False", "reason": "ContainersNotReady"}]}
    assert draw(stuck).count("pill warning") >= 2


# ---- the Nodes tab's badge: what Overview says about nodes, the tab says too

def test_overview_badges_the_nodes_tab_and_azure_s_events_update_it():
    page = overview_page({"available": True, "source": "kubernetes", "pools": [], "nodes": [look_node("a", events=[{}]), look_node("B"), look_node("c")]})
    host = {"available": True, "days": 30, "failed": 0, "nodes": {"b": {"gone": False, "recovered": False, "events": [AHEAD]},
                                                                  "c": {"gone": False, "recovered": True, "events": [{**AHEAD, "deadline": None}]}}}
    page.run(f"const nodes = exploreGet; exploreGet = (view) => (view === 'nodes' ? nodes(view) : Promise.resolve({json.dumps(host)}));")
    page.wait("renderClusterAttention(state.exploreNode)")
    assert [b[:3] for b in page.js("__badges") if b[0] == "nodes"] == [["nodes", 1, "warning"], ["nodes", 2, "critical"]]


def test_a_healthy_cluster_s_nodes_tab_has_no_badge():
    page = overview_page({"available": True, "source": "kubernetes", "pools": [], "nodes": [look_node("a")]})
    page.wait("renderClusterAttention(state.exploreNode)")
    assert [b[1] for b in page.js("__badges") if b[0] == "nodes"][0] == 0


def test_the_nodes_tab_s_badge_and_heading_count_the_same_nodes():
    page = overview_page({"available": True, "source": "kubernetes", "pools": [], "nodes": [look_node("a", events=[{}]), look_node("b")]})
    host = {"available": True, "days": 30, "failed": 0, "nodes": {"b": {"gone": False, "recovered": False, "events": [AHEAD]}}}
    page.run(f"""const nodes = exploreGet; exploreGet = (view) => (view === 'nodes' ? nodes(view) : Promise.resolve({json.dumps(host)}));
      nodesTableHtml = () => ""; state.subPage = {{}}; globalThis.__body = {{ innerHTML: "", querySelector: () => ({{}}), querySelectorAll: () => [] }};""")
    page.wait("tabNodes(state.exploreNode, __body).then(() => 0).then(() => 0).then(() => 0)")
    assert [b[1:3] for b in page.js("__badges") if b[0] == "nodes"] == [[1, "warning"], [2, "critical"]]
    assert page.js('$("nodes-look").textContent') == "2"


def test_a_pool_counts_its_nodes_to_look_at_in_their_colour_and_comes_first():
    page = Page()
    roomy = {**POOL, "req_cpu": 40, "can_grow": True, "shapes": [], "not_ready": 0}
    pools = [{**roomy, "pool": p} for p in ("calm", "events", "web")]
    rows = [look_node("a", pool="calm"), look_node("b", pool="events", events=[{}]), look_node("c", pool="events", events=[{}]),
            look_node("d", host=[AHEAD]), look_node("e", host=[{**AHEAD, "deadline": None}], hostRecovered=True)]
    html = page.call("poolsTable", pools, True, 0.8, rows)
    web, events, calm = html.split("<tbody>")[1].split("</tr>")[:3]
    assert ">web<" in web and "pill critical" in web and ">d</button>" in web and ">e</button>" not in web
    assert ">events<" in events and "pill warning" in events and "2 nodes ›" in events
    assert ">calm<" in calm and "pill" not in calm and "To look at" in html
    assert "Not ready" in page.call("poolsTable", pools, True, 0.8)  # Workloads > Capacity has no node rows


@pytest.mark.parametrize("sub", [{}, {"pool": "web"}])
def test_azure_s_events_colour_the_pool_once_they_arrive(sub):
    pool = {**POOL, "pool": "web", "req_cpu": 40, "can_grow": True, "shapes": [], "not_ready": 0}
    page = overview_page({"available": True, "source": "kubernetes", "pools": [pool], "nodes": [look_node("b")]},
                         {**QUIET_HOST, "nodes": {"b": {"gone": False, "recovered": False, "events": [AHEAD]}}})
    page.run(f"""nodesTableHtml = () => ""; state.subPage = {json.dumps(sub)};
      globalThis.__body = {{ innerHTML: "", querySelector: () => ({{}}), querySelectorAll: () => [] }};""")
    page.wait("tabNodes(state.exploreNode, __body).then(() => 0).then(() => 0).then(() => 0)")
    assert "pill critical" not in page.js("__body.innerHTML").split('id="nodes-pools"')[1]
    assert "pill critical" in page.js('$("nodes-pools").innerHTML') and ">b</button>" in page.js('$("nodes-pools").innerHTML')


@pytest.mark.parametrize("over, tone", [
    ({}, "healthy"), ({"host": [AHEAD]}, "critical"), ({"pods": {"not_ready": 1}}, "warning"), ({"events": [{}]}, "warning"),
    ({"host": [{**AHEAD, "deadline": None}]}, "warning"), ({"host": [{**AHEAD, "deadline": None}], "hostRecovered": True}, "healthy"),
    ({"status": "critical", "ready": False, "problems": ["NotReady"]}, "critical")])
def test_a_node_s_label_is_the_worst_of_everything_on_its_row(over, tone):
    page, row = Page(), look_node("n", **over)
    html = page.call("nodesTableHtml", [row], {"pool_requests_warn": 0.8}, False)
    assert f'class="pill {tone}"' in html and html.count('class="pill ') == 1


def test_azure_s_events_colour_the_node_s_own_page_and_the_pool_s_story():
    pool = {**POOL, "pool": "web", "can_grow": True, "shapes": [], "not_ready": 0}
    host = {**QUIET_HOST, "nodes": {"b": {"gone": False, "recovered": False, "events": [AHEAD]}}}

    def opened(sub):
        page = overview_page({"available": True, "source": "kubernetes", "pools": [pool], "nodes": [look_node("b")], "pool_requests_warn": 0.8}, host)
        page.run(f"""state.subPage = {json.dumps(sub)}; nodeDetailHtml = () => "";
          globalThis.__body = {{ innerHTML: "", querySelector: () => ({{}}), querySelectorAll: () => [] }};""")
        page.wait("tabNodes(state.exploreNode, __body).then(() => 0).then(() => 0).then(() => 0)")
        return page
    node, story = opened({"node": "b"}), opened({"pool": "web"})
    assert "pill healthy" in node.js("__body.innerHTML") and "pill critical" in node.js('$("node-pill").innerHTML')
    assert "show green below" in story.js("__body.innerHTML") and "show green below" not in story.js('$("nodes-pools").innerHTML')
    assert "pool-story" in story.js('$("nodes-pools").innerHTML')
