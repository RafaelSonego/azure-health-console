import json

import pytest
from flask import Flask

from healthconsole.core import config, readiness
from healthconsole.core.explore import capacity_advice, capacity_fit, capacity_fix, capacity_plan, capacity_pool, capacity_practices
from healthconsole.web import create_blueprint
from tests.conftest import SUB, FakeClient
from tests.page import Page

CLUSTER = f"/subscriptions/{SUB}/resourceGroups/aks/providers/Microsoft.ContainerService/managedClusters/shop-aks"
SETTINGS = {"aks": {**config.DEFAULTS["aks"]}, "network": {**config.DEFAULTS["network"]}}


def node(name, pool="user", cpu="4000m", memory="16Gi", size="Standard_D4s_v5", cordoned=False):
    return {"metadata": {"name": name, "labels": {"kubernetes.azure.com/agentpool": pool,
                                                  "node.kubernetes.io/instance-type": size}},
            "spec": {"unschedulable": cordoned},
            "status": {"conditions": [{"type": "Ready", "status": "True"}],
                       "allocatable": {"cpu": cpu, "memory": memory, "pods": "30"},
                       "capacity": {"cpu": "4", "memory": "16Gi", "pods": "30"}}}


def pod(name, node_name, owner, ns="shop", containers=(("app", "1000m", "2Gi", "", ""),), phase="Running"):
    return {"metadata": {"name": name, "namespace": ns, "ownerReferences": [{"kind": owner[0], "name": owner[1]}]},
            "spec": {"nodeName": node_name, "containers": [
                {"name": c, "resources": {"requests": {"cpu": rc, "memory": rm},
                                          "limits": {k: v for k, v in (("cpu", lc), ("memory", lm)) if v}}}
                for c, rc, rm, lc, lm in containers]},
            "status": {"phase": phase, "containerStatuses": [{"name": c[0], "restartCount": 0, "state": {"running": {}}}
                                                             for c in containers]}}


def deployment(name="web", replicas=3, ns="shop", containers=(("app", "1000m", "2Gi", "", "4Gi"),)):
    return {"metadata": {"name": name, "namespace": ns}, "status": {"readyReplicas": replicas},
            "spec": {"replicas": replicas, "strategy": {"rollingUpdate": {"maxSurge": "25%", "maxUnavailable": "0"}},
                     "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [
                         {"name": c, "resources": {"requests": {"cpu": rc, "memory": rm}, "limits": {"memory": lm}}}
                         for c, rc, rm, _lc, lm in containers]}}}}


def cluster(extra_pods=(), quotas=(), pool_rows=None):
    web = [pod(f"web-{i}", "n1" if i < 2 else "n2", ("ReplicaSet", "web-abc"), containers=(("app", "1000m", "2Gi", "", "4Gi"),))
           for i in range(3)]
    ds = [pod(f"agent-{n}", n, ("DaemonSet", "agent"), ns="kube-system", containers=(("agent", "100m", "128Mi", "", ""),))
          for n in ("n1", "n2")]
    data = {"nodes": [node("n1"), node("n2")], "pods": web + ds + list(extra_pods),
            "pod_metrics": [{"metadata": {"name": f"web-{i}", "namespace": "shop"},
                             "containers": [{"name": "app", "usage": {"cpu": "900m", "memory": "3000Mi"}}]} for i in range(3)],
            "node_metrics": [], "pdbs": [], "jobs": [], "cronjobs": [], "statefulsets": [],
            "deployments": [deployment()],
            "daemonsets": [{"metadata": {"name": "agent", "namespace": "kube-system"}, "status": {},
                            "spec": {"template": {"spec": {"containers": [{"name": "agent"}]}}}}],
            "replicasets": [{"metadata": {"name": "web-abc", "namespace": "shop", "ownerReferences": [{"kind": "Deployment", "name": "web"}]}}],
            "hpas": [{"metadata": {"name": "web", "namespace": "shop"},
                      "spec": {"scaleTargetRef": {"kind": "Deployment", "name": "web"}, "minReplicas": 2, "maxReplicas": 3,
                               "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": 70}}}]},
                      "status": {"currentReplicas": 3, "desiredReplicas": 3,
                                 "currentMetrics": [{"type": "Resource", "resource": {"name": "cpu", "current": {"averageUtilization": 90}}}],
                                 "conditions": [{"type": "ScalingLimited", "status": "True", "reason": "TooManyReplicas",
                                                 "lastTransitionTime": "2026-12-20T00:00:00Z"}]}}]}
    rows = pool_rows if pool_rows is not None else [
        {"pool": "user", "mode": "User", "vmSize": "Standard_D4s_v5", "autoscale": True, "nodes": 2, "minCount": 1,
         "maxCount": 4, "maxPods": 30, "priority": "", "plugin": "azure", "pluginMode": "", "subnetId": "sub-1",
         "podSubnetId": "", "location": "canadacentral"}]
    gathered = {"available": True, "data": data, "pools": rows, "quotas": list(quotas), "notes": [], "location": "canadacentral",
                "usages": {"standarddsv5family": {"name": {"localizedValue": "Standard DSv5 Family vCPUs"}, "limit": 20, "currentValue": 16},
                           "cores": {"limit": 100, "currentValue": 40}},
                "sizes": {"standard_d4s_v5": readiness.VmSize("standardDSv5Family", 4, 16.0),
                          "standard_d8s_v5": readiness.VmSize("standardDSv5Family", 8, 32.0)},
                "subnets": {"sub-1": {"name": "aks", "used": 200, "usable": 251, "row": {"vnet": "hub"}}},
                "prices": {"Standard_D4s_v5": {"hourly": 0.2, "currency": "USD"}}, "kube_settings": SETTINGS["aks"]}
    return capacity_plan.build(gathered)


def inputs(**over):
    base = {"namespace": "shop", "pool": "user", "replicas": {"mode": "fixed", "count": 4},
            "containers": [{"name": "app", "cpu_request": "1000m", "memory_request": "1Gi"}],
            "rollout": {"max_surge": "25%", "max_unavailable": "0"}}
    return capacity_fit.parse_inputs({**base, **over})


def test_each_node_counts_what_its_pods_reserve_with_daemonsets_apart():
    model = cluster()
    n1, n2 = model["nodes"]
    assert (n1["req_cpu"], n1["ds_cpu"], n1["free_cpu"]) == (2100, 100, 1900)
    assert (n2["free_cpu"], n2["free_pods"]) == (2900, 28)
    room = capacity_plan.room(model)[0]
    assert room["can_add"] == 2 and room["daemonsets"]["cpu"] == 100 and room["subnet"]["free"] == 51
    assert room["most_free"]["node"] == "n2"


def test_pods_go_to_the_node_with_most_room_and_what_is_left_needs_new_nodes():
    placed, left = capacity_fit.place(cluster()["nodes"], 1000, 1024, 4)
    assert placed == {"n2": 2, "n1": 1} and left == 1
    result = capacity_fit.plan(cluster(), inputs())
    s = result["scenarios"][0]
    assert result["per_new_node"] == 3 and (s["left"], s["new_nodes"], s["within_autoscaler"]) == (1, 1, True)
    big = capacity_fit.plan(cluster(), inputs(replicas={"mode": "fixed", "count": 12}))["scenarios"][0]
    assert big["new_nodes"] == 3 and big["within_autoscaler"] is False


def test_changing_a_workload_frees_its_own_pods_first():
    change = inputs(workload={"namespace": "shop", "kind": "Deployment", "name": "web"}, replicas={"mode": "fixed", "count": 5},
                    containers=[{"name": "app", "cpu_request": "1000m", "memory_request": "2Gi"}])
    assert capacity_fit.plan(cluster(), change)["scenarios"][0]["left"] == 0  # 3 of its own pods freed, then 5 fit
    assert capacity_fit.plan(cluster(), inputs(replicas={"mode": "fixed", "count": 5}))["scenarios"][0]["left"] == 2


def test_hpa_min_and_max_and_twice_today_are_each_placed():
    spec = inputs(replicas={"mode": "hpa", "min": 1, "max": 6}, double=True,
                  workload={"namespace": "shop", "kind": "Deployment", "name": "web"})
    labels = [(s["label"], s["replicas"]) for s in capacity_fit.plan(cluster(), spec)["scenarios"]]
    assert labels == [("At its minimum", 1), ("At its maximum", 6), ("Twice today's 3", 6)]


def test_a_sidecar_the_namespace_adds_is_counted_in_every_pod():
    mesh = pod("web-9", "n2", ("ReplicaSet", "web-abc"), containers=(("app", "1000m", "2Gi", "", ""), ("istio-proxy", "100m", "128Mi", "", "")))
    model = cluster(extra_pods=[mesh])
    assert [c["name"] for c in model["sidecars"]["shop"]] == ["istio-proxy"]
    result = capacity_fit.plan(model, inputs())
    assert result["sidecars"] == ["istio-proxy"] and result["pod"]["cpu_request"] == 1100
    assert capacity_fit.plan(model, inputs(sidecars=False))["pod"]["cpu_request"] == 1000


def test_what_runs_out_first_quota_subnet_and_namespace_quota():
    quota = {"metadata": {"name": "shop-quota", "namespace": "shop"},
             "status": {"hard": {"requests.cpu": "4", "pods": "10"}, "used": {"requests.cpu": "3", "pods": "3"}}}
    limits = {x["what"]: x for x in capacity_fit.plan(cluster(quotas=[quota]), inputs(replicas={"mode": "fixed", "count": 12}))["limits"]}
    assert (limits["vCPU quota"]["need"], limits["vCPU quota"]["free"]) == (12, 4)
    assert (limits["Subnet IPs"]["need"], limits["Subnet IPs"]["free"]) == (93, 51)  # Azure CNI: 30 pods + 1 per node
    assert (limits["Quota shop-quota: requests.cpu"]["need"], limits["Quota shop-quota: requests.cpu"]["free"]) == (12000, 1000)
    assert limits["Quota shop-quota: pods"]["free"] == 7


def test_rollout_surge_qos_overcommit_and_cost():
    result = capacity_fit.plan(cluster(), inputs(replicas={"mode": "fixed", "count": 4}))
    assert result["rollout"]["surge"] == 1 and result["rollout"]["extra_nodes"] == 1 and "waits for them" in result["rollout"]["text"]
    assert result["qos"]["class"] == "Burstable"
    guaranteed = inputs(containers=[{"name": "a", "cpu_request": "1", "cpu_limit": "1", "memory_request": "1Gi", "memory_limit": "1Gi"}])
    assert capacity_fit.plan(cluster(), guaranteed)["qos"]["class"] == "Guaranteed"
    assert capacity_fit.qos([{"cpu_request": 0, "memory_request": 0, "cpu_limit": 0, "memory_limit": 0}])[0] == "BestEffort"
    assert result["cost"] == {"nodes": 1, "hourly": 0.2, "currency": "USD", "monthly": 146.0, "vm_size": "Standard_D4s_v5"}
    assert "web" not in result["yaml"] and "cpu: 1000m" in result["yaml"]
    snippet = capacity_fit.plan(cluster(), inputs(rollout={"max_surge": "25%", "max_unavailable": "0"}))["yaml"]
    assert "maxUnavailable: 0\n" in snippet and "maxSurge: 25%" in snippet


@pytest.mark.parametrize("bad, says", [
    ({"containers": [{"name": "a", "cpu_request": "lots"}]}, "isn't a Kubernetes quantity"),
    ({"containers": [{"name": "a", "memory_request": "2Gi", "memory_limit": "1Gi"}]}, "request is above its limit"),
    ({"replicas": {"mode": "hpa", "min": 5, "max": 2}}, "minimum is above"),
    ({"replicas": {"mode": "fixed", "count": 5000}}, "between 0 and 1000"),
    ({"namespace": "Shop_1"}, "isn't a Kubernetes name"),
    ({"containers": []}, "between 1 and"),
])
def test_the_form_says_which_value_is_wrong(bad, says):
    with pytest.raises(ValueError, match=says):
        inputs(**bad)


def test_pasted_yaml_fills_the_form():
    text = """apiVersion: apps/v1
kind: Deployment
metadata: {name: orders, namespace: shop}
spec:
  replicas: 2
  strategy: {rollingUpdate: {maxSurge: 1, maxUnavailable: 0}}
  template:
    spec:
      nodeSelector: {kubernetes.azure.com/agentpool: apps}
      containers:
      - name: api
        resources: {requests: {cpu: 250m, memory: 512Mi}, limits: {memory: 1Gi}}
---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: orders}
spec:
  scaleTargetRef: {kind: Deployment, name: orders}
  minReplicas: 2
  maxReplicas: 8
  metrics: [{type: Resource, resource: {name: cpu, target: {type: Utilization, averageUtilization: 65}}}]
"""
    found = capacity_fit.from_yaml(text)
    assert found["pool"] == "apps" and found["replicas"] == {"mode": "hpa", "min": 2, "max": 8, "target_cpu": 65}
    as_json = '{"kind": "Deployment", "metadata": {"name": "a"}, "spec": {"replicas": 3, "template": {"spec": {"containers": [{"name": "a"}]}}}}'
    assert capacity_fit.from_yaml(as_json)["replicas"] == {"mode": "fixed", "count": 3}
    assert found["containers"] == [{"name": "api", "cpu_request": "250m", "memory_request": "512Mi", "memory_limit": "1Gi"}]
    assert found["rollout"] == {"max_surge": "1", "max_unavailable": "0"}
    with pytest.raises(ValueError, match="No Deployment"):
        capacity_fit.from_yaml("kind: Service\n")
    with pytest.raises(ValueError, match="isn't YAML"):
        capacity_fit.from_yaml("a: [b\n")


def test_workloads_flagged_on_workloads_get_suggestions_from_their_own_numbers():
    rows = capacity_advice.attention(cluster(), 0.15)
    web = next(r for r in rows if r["name"] == "web")
    titles = [s["title"] for s in web["suggestions"]]
    assert "At its maximum of 3 replicas: room for 9 more pods" in titles  # 1 on n1, 2 on n2, 3 on each of 2 new nodes
    scale = next(s for s in web["suggestions"] if s["change"] and s["change"]["field"] == "max_replicas")
    assert scale["change"] == {"field": "max_replicas", "from": 3, "to": 12}
    memory = next(s for s in web["suggestions"] if s["change"] and s["change"]["field"] == "memory_request")
    assert memory["change"]["to"] == 3456  # 3000 MiB now + 15%, to the next 16 MiB
    assert web["prefill"]["replicas"] == {"mode": "hpa", "min": 2, "max": 3, "target_cpu": 70, "target_memory": None}
    assert web["prefill"]["containers"][0]["memory_request"] == "2048Mi"


def test_a_cpu_request_change_says_what_its_hpa_would_then_read():
    c = {"name": "app", "cpu_now": 100.0, "cpu_request": 1000.0, "cpu_limit": 0.0}
    cfg = capacity_advice.aks_checks.Thresholds.from_settings(SETTINGS["aks"])
    [s] = capacity_advice.cpu_suggestions(c, 0.15, cfg, {"target_cpu": 70, "current_cpu": 10})
    assert s["change"]["to"] == 120 and "read 83% instead of 10%" in s["text"] and "more pods" in s["text"]


def test_a_pool_on_another_size_packs_todays_pods():
    found = capacity_pool.what_if(cluster(), "user", "Standard_D8s_v5", 3)
    assert found["shape"]["estimate"] is True and found["pods"] == 3 and found["nodes_needed"] == 1
    assert found["vcpus_at_max"] == {"then": 24, "now": 16}
    with pytest.raises(ValueError, match="isn't a VM size"):
        capacity_pool.what_if(cluster(), "user", "Standard_Nope", None)
    assert capacity_pool.pack([(5000, 100)], {"free_cpu": 3900, "free_mem": 10000, "free_pods": 29}) is None


def test_routes_check_their_input(monkeypatch, tmp_path):
    monkeypatch.setattr(capacity_pool, "load", lambda client, cluster_id, settings: cluster())
    app = Flask("test", static_folder=None)
    file = tmp_path / "c.yaml"
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), config.load(file), config_file=file, authorize=lambda: None))
    http = app.test_client()
    assert http.get("/api/explore/capacity", query_string={"id": "/not/a/cluster"}).status_code == 400
    tab = http.get("/api/explore/capacity", query_string={"id": CLUSTER}).get_json()
    assert tab["pools"][0]["pool"] == "user" and tab["attention"][0]["name"] == "web"
    body = {"cluster": CLUSTER, "inputs": {"namespace": "shop", "containers": [{"name": "a", "cpu_request": "x"}]}}
    assert http.post("/api/capacity/plan", json=body).status_code == 400
    body["inputs"]["containers"][0]["cpu_request"] = "500m"
    assert http.post("/api/capacity/plan", json=body).get_json()["pool"] == "user"
    assert http.post("/api/capacity/pool", json={"cluster": CLUSTER, "pool": "user", "vm_size": "D8; rm"}).status_code == 400
    assert http.post("/api/capacity/yaml", json={"text": "kind: Service"}).status_code == 400
    export = http.get("/api/capacity/export", query_string={"cluster": CLUSTER, "format": "md",
                                                            "plan": '{"namespace": "shop", "containers": [{"name": "a", "cpu_request": "1"}]}'})
    assert export.status_code == 200 and b"Capacity plan for a new workload in shop" in export.data
    picked = http.get("/api/capacity/workload", query_string={"cluster": CLUSTER, "namespace": "shop", "kind": "Deployment", "workload": "web"})
    assert picked.get_json()["prefill"]["workload"]["name"] == "web" and picked.get_json()["suggestions"]
    gone = {"cluster": CLUSTER, "namespace": "shop", "kind": "Deployment", "workload": "nope"}
    assert http.get("/api/capacity/workload", query_string=gone).status_code == 404


# ------------------------------------------------------------------ the page (aks-capacity.js on the server's answers)

def test_the_page_draws_the_server_answer_and_try_applies_each_change():
    model, page = cluster(), Page()
    data = capacity_pool.overview(model, capacity_advice.attention(model, 0.15), capacity_plan.room(model), capacity_plan.quota_view(model), 0.15)
    room = page.call("capRoomHtml", data)
    assert 'data-cap-pool="user"' in room and "Standard DSv5 Family vCPUs 4 free" in room and "146 USD" in room
    web = next(r for r in data["attention"] if r["name"] == "web")
    tried = page.call("capWithChanges", web["prefill"], web["suggestions"])
    assert tried["replicas"]["max"] == 12 and tried["containers"][0]["memory_request"] == "3456Mi"
    assert web["prefill"]["replicas"]["max"] == 3  # the row itself is left as it runs now
    assert "No workload is flagged" in page.call("capAttentionHtml", {**data, "attention": []})
    quiet = {"namespace": "a", "kind": "Deployment", "name": "idle", "findings": [{"severity": "LOW", "problem": "CPU unused"}]}
    html = page.call("capAttentionHtml", {**data, "attention": [web, quiet]})
    assert html.index('data-cap-look="0"') < html.index("1 more with only notes") < html.index('data-cap-look="1"')


def test_the_answer_says_when_the_autoscaler_cant_add_enough():
    page, plan = Page(), capacity_fit.plan(cluster(), inputs(replicas={"mode": "fixed", "count": 40}))
    [scenario] = plan["scenarios"]
    assert scenario["within_autoscaler"] is False
    assert "raise the pool's maximum" in page.call("capScenarioText", scenario, plan)[1]
    assert "Fits on the nodes running now" in page.call("capScenarioText", {"new_nodes": 0}, plan)[1]
    assert "doesn't autoscale" in page.call("capScenarioText", {"new_nodes": 2}, {**plan, "autoscale": False})[1]


def test_capacity_is_a_tools_tab_that_overview_never_badges():
    page = Page()
    assert page.js("TOOL_TAB('capacity')") and ["capacity", "Capacity planning"] in [t[:2] for t in page.js("TABS.map((t) => [t[0], t[1]])")]
    assert "capacity" not in [k for k, *_ in page.js("FINDING_TABS.map((t) => [t[0]])")]


# ------------------------------------------------------------------ fix an API, practices, size it like, compare

WEB = {"cluster": CLUSTER, "namespace": "shop", "kind": "Deployment", "workload": "web"}
HISTORY = {"usage": {"found": True, "source": "Container Insights",
                     "containers": [{"container": "app", "cpu": {"p99": 1.6}, "memory": {"max_30d": 3200 * 2**20}}]}}


def diagnosis(history=HISTORY):
    model = cluster()
    return capacity_fix.diagnose(model, capacity_advice.workload(model, "shop", "Deployment", "web"), history, 0.15)


def test_an_api_at_its_maximum_is_explained_and_each_fix_worked_out():
    found = diagnosis()
    assert found["headline"] == "web runs 3 pods, its maximum: its pods use more CPU than they reserve."
    facts = {row[0]: row for row in found["facts"]}
    assert facts["CPU at the busy hour, all pods"][1:] == ["4800m", "one pod's 7-day p99 (1600m) × 3 pods"]
    assert facts["The HPA's CPU"][2] == "pods it asks for = ⌈3 × 90% ÷ 70%⌉ = 4, capped at its maximum 3"
    options = {o["key"]: o for o in found["options"]}
    assert (options["today"]["wanted"], options["today"]["busy_pods"], options["today"]["capped"], options["today"]["reads"]) == (7, 3, True, 160)
    # request = 4800m ÷ (70% × 3 × 80%) = 2857m → 2860m; then 3 pods read 56%
    assert options["request"]["changes"][0] == {"container": "app", "field": "cpu_request", "from": 1000.0, "to": 2860}
    assert (options["request"]["busy_pods"], options["request"]["reads"]) == (3, 56)
    # maximum = 4800m ÷ (1000m × 70%) ÷ 80% = 8.6 → 9; the busy hour wants 7 of them, one new node
    assert options["max"]["changes"] == [{"field": "max_replicas", "from": 3, "to": 9}]
    assert (options["max"]["busy_pods"], options["max"]["new_nodes"], options["max"]["cost"]["monthly"]) == (7, 1, 146.0)
    assert found["recommended"] == "request" and "6857m" in found["reserved"]
    # more pods hold more memory: 7 × 3200 MiB against 3 × 3200 MiB now
    assert options["max"]["risk"] == "7 pods each hold about 3.1 GiB: 21.9 GiB in all at the busy hour, against 9.4 GiB for 3 pods now."
    assert options["request"]["risk"] == "Each pod is bigger: a new node of user holds 1 of them."
    assert all(o["inputs"]["busy_now"] == 3 for o in found["options"])  # today's busy hour, for Check a change
    [memory] = found["also"]
    assert memory["title"] == "app: memory request 2048Mi → 3680Mi" and "3200Mi at its busiest" in memory["text"]  # 3200 + 15%


def test_without_usage_history_it_says_the_numbers_are_this_minutes():
    found = diagnosis(history={"usage": {"found": False, "reason": "Container Insights isn't on."}})
    assert found["source"] is None and found["history_note"] == "Container Insights isn't on."
    assert {row[0]: row for row in found["facts"]}["CPU at the busy hour, all pods"][2].endswith("(no usage history: this minute only)")
    # 90% of the request now (under the 120% bar), but 2700m at 70% takes ⌈3.86⌉ = 4 pods against a maximum of 3
    assert [c["key"] for c in found["causes"]] == ["pods"] and found["recommended"] == "max"


def test_practices_say_what_to_change_and_stay_quiet_on_good_values():
    model = cluster()
    bad = capacity_fit.parse_inputs({"namespace": "shop", "replicas": {"mode": "hpa", "min": 1, "max": 2, "target_cpu": 40},
                                     "containers": [{"name": "x", "cpu_request": "3", "cpu_limit": "3500m", "memory_request": "1Gi"}],
                                     "rollout": {"max_surge": "0", "max_unavailable": "0"}})
    found = {p["key"]: p for p in capacity_practices.check(model, bad, capacity_fit.plan(model, bad))}
    assert list(found) == ["memory-limit", "cpu-limit", "replicas", "hpa-target", "hpa-range", "rollout", "pdb"]
    assert found["cpu-limit"]["changes"] == [{"container": "x", "field": "cpu_limit", "from": 3500.0, "to": None}]
    good = capacity_fit.parse_inputs({"namespace": "shop", "replicas": {"mode": "hpa", "min": 2, "max": 6, "target_cpu": 70},
                                      "containers": [{"name": "x", "cpu_request": "500m", "memory_request": "512Mi", "memory_limit": "512Mi"}],
                                      "rollout": {"max_surge": "25%", "max_unavailable": "25%"}})
    assert [p["key"] for p in capacity_practices.check(model, good, capacity_fit.plan(model, good))] == ["pdb"]
    huge = capacity_fit.parse_inputs({"namespace": "shop", "containers": [{"name": "x", "cpu_request": "6", "memory_request": "1Gi"}]})
    too_big = next(p for p in capacity_practices.check(model, huge, capacity_fit.plan(model, huge)) if p["key"] == "too-big")
    assert "No pool here has nodes that big." in too_big["why"]


def test_a_new_api_sized_like_a_running_one_starts_from_its_busy_hour():
    model = cluster()
    found = capacity_fix.sized_like(capacity_advice.workload(model, "shop", "Deployment", "web"), HISTORY, 0.15)
    assert found["inputs"]["workload"] is None
    assert found["inputs"]["containers"] == [{"name": "app", "cpu_request": "1840m", "memory_request": "3680Mi", "memory_limit": "3680Mi"}]
    assert "busy hour from Container Insights" in found["note"]


def test_applying_changes_is_the_same_on_the_page_and_the_server():
    prefill = capacity_advice.prefill(capacity_advice.workload(cluster(), "shop", "Deployment", "web"))
    changes = [{"container": "app", "field": "cpu_request", "to": 1500}, {"container": "app", "field": "memory_limit", "to": None},
               {"field": "max_replicas", "to": 9}, {"field": "target_cpu", "to": 75}, {"field": "max_surge", "to": "1"},
               {"field": "pool", "to": "big"}]
    assert Page().call("capWithChanges", prefill, changes) == capacity_fix.apply_changes(prefill, changes)


def test_fix_and_like_routes_read_the_history_and_a_change_compares(monkeypatch, tmp_path):
    from healthconsole.core.explore import workload_detail
    monkeypatch.setattr(capacity_pool, "load", lambda client, cluster_id, settings: cluster())
    monkeypatch.setattr(workload_detail, "history", lambda *a, **k: HISTORY)
    app = Flask("test", static_folder=None)
    file = tmp_path / "c.yaml"
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), config.load(file), config_file=file, authorize=lambda: None))
    http = app.test_client()
    found = http.get("/api/capacity/diagnose", query_string=WEB).get_json()
    assert found["recommended"] == "request" and found["findings"]
    export = http.get("/api/capacity/diagnose", query_string={**WEB, "format": "md"})
    assert export.status_code == 200 and b"Fixes, worked out" in export.data and b"2860m" in export.data
    assert http.get("/api/capacity/like", query_string=WEB).get_json()["inputs"]["containers"][0]["cpu_request"] == "1840m"
    assert http.get("/api/capacity/diagnose", query_string={**WEB, "workload": "nope"}).status_code == 404
    tried = next(o for o in found["options"] if o["key"] == "request")["inputs"]
    plan = http.post("/api/capacity/plan", json={"cluster": CLUSTER, "inputs": tried}).get_json()
    compare = {row[0]: row[1:] for row in plan["compare"]}
    assert compare["One pod reserves"] == ["1000m CPU, 2048Mi", "2860m CPU, 2048Mi"]
    assert compare["Pods (each case)"] == ["2 – 3 – 3", "2 – 3 – 3"]  # today capped at 3 at the busy hour; the fix needs 3
    assert any(p["key"] == "pdb" for p in plan["practices"])


def test_the_page_shows_the_suggested_fix_and_a_capped_hpa():
    found, page = diagnosis(), Page()
    html = page.call("capDxOptionsHtml", found)
    assert "Suggested" in html and "3 (wants 7, capped)" in html and "160%" in html and 'data-cap-try="1"' in html
    assert "Apply all 2" in page.call("capPracticesHtml", {"practices": [
        {"title": "a", "why": "", "changes": [{"field": "count", "to": 2}]}, {"title": "b", "why": "", "changes": [{"field": "count", "to": 3}]},
        {"title": "c", "why": "", "changes": None}]})


@pytest.mark.parametrize("answer", [{"ok": True}, {"ok": False}])
def test_a_click_on_why_brings_the_answer_into_view(answer):
    page = Page()
    page.run(f"""globalThis.scrolled = [];
        $("cap-dx").scrollIntoView = () => scrolled.push($("cap-dx").innerHTML);
        globalThis.api = async () => {{ if (!{json.dumps(answer["ok"])}) throw new Error("no access"); return {json.dumps(diagnosis())}; }};
        globalThis.look = {{ node: {{ id: "c" }}, form: {{ path: "fix" }}, data: {{ attention: [{{ namespace: "shop", kind: "Deployment", name: "web" }}] }} }};
        globalThis.click = {{ target: {{ closest: (s) => (s === "[data-cap-look]" ? {{ dataset: {{ capLook: "0" }} }} : null) }} }};""")
    page.wait("capClick(click, look).then(() => 1)")
    [seen] = page.js("scrolled")  # once, as soon as it starts reading: the answer replaces the message in place
    assert "Reading web" in seen
    assert ("web runs 3 pods, its maximum" if answer["ok"] else "no access") in page.element("cap-dx")["innerHTML"]


@pytest.mark.parametrize("surge, down, pods, expected", [
    ("25%", "25%", 25, (7, 6)), ("25%", "25%", 2, (1, 0)), ("0", "25%", 2, (0, 1)), ("0", "0", 2, (0, 0)), ("1", "0", 4, (1, 0))])
def test_a_rollout_s_percentages_round_as_kubernetes_does(surge, down, pods, expected):
    assert capacity_fit.rollout_pods({"max_surge": surge, "max_unavailable": down}, pods) == expected


def test_most_pods_down_isn_t_said_to_be_every_pod():
    model, spec = cluster(), capacity_fit.parse_inputs({"namespace": "shop", "replicas": {"mode": "fixed", "count": 2}, "containers": [
        {"name": "x", "cpu_request": "500m", "memory_request": "512Mi"}], "rollout": {"max_surge": "1", "max_unavailable": "75%"}})
    assert "rollout" not in [p["key"] for p in capacity_practices.check(model, spec, capacity_fit.plan(model, spec))]
