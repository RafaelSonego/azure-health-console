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
    rows = page.call("aksCriticalRows", data)
    assert rows[0][0] == "shop / api0: " + one["problem"] and all(r[3] == "warning" for r in rows)
    assert len(rows) == count
    strip = page.call("aksGlanceHtml", data)
    assert f"{count} workload{'' if count == 1 else 's'} with a pod far busier than the rest" in strip
    page.run("""const node = { id: "/c/aks", type: AKS_TYPE }; state.exploreNode = node; globalThis.__badges = []; globalThis.__attn = [];
      setTabBadge = (...a) => __badges.push(a); $("ov-cluster").insertAdjacentHTML = (where, html) => __attn.push(html);""")
    page.run(f"exploreGet = (view) => Promise.resolve(view === 'nodes' ? {json.dumps(data)} : {{ available: false, reason: '' }});"
             "globalThis.__done = renderAksGlance(state.exploreNode);")
    page.wait("__done")
    [badge] = page.js("__badges")
    assert badge[:3] == ["workloads", count, "warning"]
    assert page.js("__attn[0]").count("attn-row") == min(count, 6) and ("2 more like these" in page.js("__attn[0]")) == (count == 7)
    assert "pill warning" in page.js("__attn[0]") and "pill critical" not in page.js("__attn[0]")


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


def test_overview_puts_the_red_ones_first_and_counts_them_apart():
    page, red, yellow = Page(), reds(hpa())[0], found()[0]
    data = {"available": True, "source": "kubernetes", "nodes": [], "pools": [], "unplaced": [], "pool_workloads": {},
            "pod_trouble": [red, {**red, "problem": "another"}, {**yellow, "workload": "Deployment/web"}]}
    assert [r[3] for r in page.call("aksCriticalRows", data)] == ["critical", "critical", "warning"]
    strip = page.call("aksGlanceHtml", data)
    assert "1 workload with pods at their CPU or memory limit" in strip and "1 workload with a pod far busier" in strip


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
