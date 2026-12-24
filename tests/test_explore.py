import types
import base64
from datetime import datetime, timezone

import pytest

from healthconsole.core.arm import AccessDenied, WriteBlocked, check_read_only
from healthconsole.core import yamlio
from healthconsole.core.explore import aks_checks, detectors, kube, scaling
from healthconsole.core.explore import details as details_module
from healthconsole.core.explore.details import _generic
from healthconsole.core.model import CRITICAL, HEALTHY, INFO, WARNING

ARM = "https://management.azure.com"
AKS = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/c"


@pytest.mark.parametrize("path", [
    f"{AKS}/listClusterUserCredential",
    f"{AKS}/providers/microsoft.insights/logs",
    "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Sql/servers/x/databases/d/providers/Microsoft.Insights/logs",
])
def test_new_read_posts_allowed(path):
    check_read_only("POST", f"{ARM}{path}")


@pytest.mark.parametrize("path", [
    f"{AKS}/listClusterAdminCredential",
    f"{AKS}/runCommand",
    f"{AKS}/resetServicePrincipalProfile",
    "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/sites/a/listsecrets",
    # a logs-shaped path Azure would decode or resolve into another action
    "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/sites/a/%2E%2E/%2E%2E/providers/microsoft.insights/logs",
    "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/sites/a/../../providers/microsoft.insights/logs",
    "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/providers/microsoft.insights/logs",
])
def test_other_posts_still_blocked(path):
    with pytest.raises(WriteBlocked):
        check_read_only("POST", f"{ARM}{path}")


@pytest.mark.parametrize("method,path,ok", [
    ("GET", "/api/v1/pods", True),
    ("GET", "/apis/autoscaling/v2/horizontalpodautoscalers", True),
    ("GET", "/api/v1/namespaces/shop/pods/web-1/log", True),
    ("GET", "/api/v1/secrets", False),
    ("GET", "/api/v1/namespaces/shop/secrets", False),
    ("GET", "/api/v1/namespaces/shop/pods/web-1/exec", False),
    ("DELETE", "/api/v1/pods", False),
    ("POST", "/api/v1/pods", False),
])
def test_kube_guard(method, path, ok):
    if ok:
        kube.check_kube_read(method, path)
    else:
        with pytest.raises(WriteBlocked):
            kube.check_kube_read(method, path)


def deployment(name, replicas, cpu_req="100m", cpu_lim="200m", mem_req="128Mi", mem_lim="256Mi", ready=None):
    return {"metadata": {"namespace": "shop", "name": name},
            "spec": {"replicas": replicas, "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [
                {"name": "app", "resources": {"requests": {"cpu": cpu_req, "memory": mem_req},
                                              "limits": {"cpu": cpu_lim, "memory": mem_lim}}}]}}},
            "status": {"readyReplicas": replicas if ready is None else ready}}


def pod(name, owner_rs, phase="Running", oom=False):
    status = {"phase": phase, "containerStatuses": [{"name": "app", "restartCount": 1 if oom else 0,
              "lastState": {"terminated": {"reason": "OOMKilled"}} if oom else {}}]}
    return {"metadata": {"namespace": "shop", "name": name, "ownerReferences": [{"kind": "ReplicaSet", "name": owner_rs}]},
            "spec": {"nodeName": "n1", "containers": [{"name": "app", "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}}}]},
            "status": status}


def rs(name, deploy):
    return {"metadata": {"namespace": "shop", "name": name, "ownerReferences": [{"kind": "Deployment", "name": deploy}]}}


def hpa(target, current, maximum, minimum=2):
    return {"metadata": {"namespace": "shop", "name": f"{target}-hpa"},
            "spec": {"scaleTargetRef": {"kind": "Deployment", "name": target}, "minReplicas": minimum, "maxReplicas": maximum,
                     "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": 70}}}]},
            "status": {"currentReplicas": current, "currentMetrics": [{"type": "Resource", "resource": {"name": "cpu", "current": {"averageUtilization": 95}}}],
                       "conditions": [{"type": "ScalingActive", "status": "True"}]
                       + ([{"type": "ScalingLimited", "status": "True", "reason": "TooManyReplicas"}] if current >= maximum else [])}}


NODE = {"metadata": {"name": "n1", "labels": {"kubernetes.azure.com/agentpool": "user"}},
        "status": {"allocatable": {"cpu": "2", "memory": "4Gi"}, "conditions": [{"type": "Ready", "status": "True"}]}}


def test_aks_checks_current_status():
    objs = {"Deployment": [deployment("web", 4), deployment("solo", 1), deployment("cart", 3, ready=1)]}
    pods = [pod("web-1", "web-rs", oom=True), pod("solo-1", "solo-rs"), pod("pending-1", "web-rs", phase="Pending")]
    metrics = [{"metadata": {"namespace": "shop", "name": "web-1"}, "containers": [{"name": "app", "usage": {"cpu": "190m", "memory": "240Mi"}}]}]
    result = aks_checks.analyze(objs, pods, [rs("web-rs", "web"), rs("solo-rs", "solo")], [], [hpa("web", 4, 4)],
                                [], [NODE], metrics, [{"metadata": {"name": "n1"}, "usage": {"cpu": "500m", "memory": "1Gi"}}])
    problems = {(f["workload"], f["problem"]) for f in result["findings"]}
    text = " | ".join(p for _, p in problems)
    assert "At the maximum 4 replicas" in text
    assert "1 pod(s) were OOMKilled" in text
    assert "of the limit 200m" in text  # CPU throttling
    assert "1 replica and no HPA" in text
    assert "1 of 3 replicas ready" in text
    assert "1 pod(s) are Pending" in text
    assert result["hpas"][0]["current"] == 4
    assert result["pools"][0]["pool"] == "user"


def test_aks_findings_split_now_from_configuration_risks():
    objs = {"Deployment": [deployment("web", 4), deployment("solo", 1), deployment("cart", 3, ready=1)]}
    pods = [pod("web-1", "web-rs", oom=True), pod("solo-1", "solo-rs")]
    result = aks_checks.analyze(objs, pods, [rs("web-rs", "web"), rs("solo-rs", "solo")], [], [hpa("web", 4, 4)],
                                [], [NODE], [], [])
    by_problem = {f["problem"]: f for f in result["findings"]}
    assert by_problem["1 replica and no HPA"]["kind"] == "config"
    assert by_problem["1 replica and no HPA"]["severity"] == "MEDIUM"  # a setup risk is yellow at most
    assert by_problem["At the maximum 4 replicas"]["kind"] == "now"
    assert by_problem["At the maximum 4 replicas"]["severity"] == "HIGH"
    assert by_problem["1 of 3 replicas ready"]["kind"] == "now"
    kinds = [f["kind"] for f in result["findings"]]
    assert kinds == sorted(kinds, key=lambda k: k != "now")  # what's happening now comes first
    assert result["counts_by_kind"]["config"]["HIGH"] == 0


def test_unreadable_kubernetes_lists_are_reported(monkeypatch):
    from healthconsole.core.explore import aks

    class Partial:
        server, source = "https://api", "kubeconfig"

        def get(self, path, params=None, raw=False):
            return {"gitVersion": "v1.30"}

        def items(self, path, params=None):
            if path == "/api/v1/nodes":
                raise kube.KubeUnavailable("No access to the Kubernetes API (/api/v1/nodes, HTTP 403).\nRequired: a role.\nhint")
            return []

    monkeypatch.setattr(kube, "client_for", lambda *a, **k: Partial())
    result = aks.kubernetes(None, "/subscriptions/s/resourceGroups/r/providers/Microsoft.ContainerService/managedClusters/c")
    assert result["available"]
    notes = {n["list"]: n for n in result["unreadable"]}
    assert set(notes) == {"nodes"}
    assert "NotReady" in notes["nodes"]["effect"] and "HTTP 403" in notes["nodes"]["reason"]


def test_kubernetes_carries_each_pool_s_workloads_for_workloads_capacity(monkeypatch):
    """Workloads → Capacity says why a pool is flagged from the same read as the rest of Workloads."""
    from healthconsole.core.explore import aks

    class Lists:
        server, source = "https://api", "kubeconfig"

        def get(self, path, params=None, raw=False):
            return {"gitVersion": "v1.30"}

        def items(self, path, params=None):
            return []

    seen = []
    monkeypatch.setattr(kube, "client_for", lambda *a, **k: Lists())
    monkeypatch.setattr(aks, "pool_workloads", lambda nodes, pods, metrics: seen.append((nodes, pods, metrics)) or {"user": "x"})
    result = aks.kubernetes(None, "/subscriptions/s/resourceGroups/r/providers/Microsoft.ContainerService/managedClusters/c")
    assert result["pool_workloads"] == {"user": "x"} and seen == [([], [], [])]


def test_kubernetes_lists_workload_names_for_the_dependencies_picker(monkeypatch):
    from healthconsole.core.explore import aks

    def obj(ns, name):
        return {"metadata": {"namespace": ns, "name": name}}

    lists = {"/apis/apps/v1/deployments": [obj("shop", "web"), obj("kube-system", "coredns")],
             "/apis/apps/v1/statefulsets": [obj("shop", "db")], "/apis/apps/v1/daemonsets": [obj("shop", "agent")]}

    class Lists:
        server, source = "https://api", "kubeconfig"

        def get(self, path, params=None, raw=False):
            return {"gitVersion": "v1.30"}

        def items(self, path, params=None):
            return lists.get(path, [])

    monkeypatch.setattr(kube, "client_for", lambda *a, **k: Lists())
    monkeypatch.setattr(aks.aks_checks, "analyze", lambda *a, **k: {})
    result = aks.kubernetes(None, "/subscriptions/s/resourceGroups/r/providers/Microsoft.ContainerService/managedClusters/c")
    assert result["workloads"] == [
        {"namespace": "kube-system", "kind": "Deployment", "name": "coredns"},
        {"namespace": "shop", "kind": "DaemonSet", "name": "agent"},
        {"namespace": "shop", "kind": "Deployment", "name": "web"},
        {"namespace": "shop", "kind": "StatefulSet", "name": "db"}]


def test_kubernetes_with_nothing_readable_is_unavailable(monkeypatch):
    from healthconsole.core.explore import aks

    class Nothing:
        server, source = "https://api", "kubeconfig"

        def get(self, path, params=None, raw=False):
            return {}

        def items(self, path, params=None):
            raise kube.KubeUnavailable("No access to the Kubernetes API (HTTP 403).")

    monkeypatch.setattr(kube, "client_for", lambda *a, **k: Nothing())
    result = aks.kubernetes(None, "/subscriptions/s/resourceGroups/r/providers/Microsoft.ContainerService/managedClusters/c")
    assert result == {"available": False, "reason": "No access to the Kubernetes API (HTTP 403)."}


def test_aks_checks_skip_system_namespaces():
    sys_dep = deployment("coredns", 1)
    sys_dep["metadata"]["namespace"] = "kube-system"
    result = aks_checks.analyze({"Deployment": [sys_dep]}, [], [], [], [], [], [], [], [])
    assert result["workloads"] == []


def test_failed_and_pending_pods_are_listed_with_their_reason():
    evicted = pod("web-1", "web-rs", phase="Failed")
    evicted["status"].update(reason="Evicted", message="The node was low on resource: memory.")
    crashing = pod("web-2", "web-rs", phase="Pending")
    crashing["status"]["containerStatuses"][0]["state"] = {"waiting": {"reason": "ImagePullBackOff", "message": "not found"}}
    system = pod("dns-1", "dns-rs", phase="Failed")
    system["metadata"]["namespace"] = "kube-system"
    rows = aks_checks.analyze({}, [pod("ok", "web-rs"), crashing, evicted, system], [], [], [], [], [], [], [])["not_running"]
    assert [(r["pod"], r["phase"], r["reason"]) for r in rows] == [("web-1", "Failed", "Evicted"), ("web-2", "Pending", "ImagePullBackOff")]
    assert rows[0]["owner"] == "ReplicaSet/web-rs" and "low on resource" in rows[0]["message"]


def test_a_failed_pod_is_dated_by_when_it_stopped_not_when_it_started():
    done = pod("job-1", "job-rs", phase="Failed")
    done["metadata"]["creationTimestamp"] = "2026-11-01T00:00:00Z"
    done["status"]["startTime"] = "2026-11-01T00:00:05Z"
    done["status"]["containerStatuses"][0]["state"] = {"terminated": {"reason": "Error", "finishedAt": "2026-11-03T10:00:00Z"}}
    evicted = pod("web-1", "web-rs", phase="Failed")
    evicted["status"].update(reason="Evicted", startTime="2026-11-02T00:00:00Z",
                             conditions=[{"type": "Ready", "status": "False", "lastTransitionTime": "2026-11-04T08:00:00Z"}])
    waiting = pod("web-2", "web-rs", phase="Pending")
    waiting["metadata"]["creationTimestamp"] = "2026-11-05T00:00:00Z"
    rows = {r["pod"]: r for r in aks_checks.not_running([done, evicted, waiting], lambda ns: True)}
    assert rows["job-1"]["since"] == "2026-11-03T10:00:00Z" and rows["job-1"]["started"] == "2026-11-01T00:00:05Z"
    assert rows["web-1"]["since"] == "2026-11-04T08:00:00Z"
    assert rows["web-2"]["since"] == "2026-11-05T00:00:00Z"


def test_quantities():
    assert aks_checks.parse_cpu("250m") == 250 and aks_checks.parse_cpu("1") == 1000
    assert aks_checks.parse_mem("1Gi") == 1024 and round(aks_checks.parse_mem("1G")) == 954


def test_scaling_items():
    row = {"sku": {"capacity": 5}, "properties": {"agentPoolProfiles": [
        {"name": "user", "enableAutoScaling": True, "count": 10, "minCount": 2, "maxCount": 10, "mode": "User"},
        {"name": "fixed", "enableAutoScaling": False, "count": 3, "mode": "User"},
        {"name": "sys", "enableAutoScaling": False, "count": 3, "mode": "System"}]}}
    settings = [{"name": "as", "enabled": True, "profiles": [{"capacity": {"minimum": "1", "maximum": "5"}}]}]
    items = {i["name"]: i["status"] for i in scaling.items_for(row, settings)}
    assert items == {"as": CRITICAL, "user": CRITICAL, "fixed": WARNING, "sys": INFO}


AGW = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/applicationGateways/gw"


def _gateway(props):
    return {"id": AGW, "type": "microsoft.network/applicationgateways", "sku": None, "properties": props}


def _units(values):
    points = [{"timeStamp": f"t{i}", "maximum": v} for i, v in enumerate(values)]
    return {"value": [{"unit": "Count", "timeseries": [{"data": points}]}]}


def test_a_gateway_s_own_autoscale_range_is_its_scaling(monkeypatch):
    from tests.conftest import FakeClient
    row = _gateway({"sku": {"tier": "WAF_v2"}, "autoscaleConfiguration": {"minCapacity": 8, "maxCapacity": 125}})
    client = FakeClient(query_handlers=[("autoscalesettings", lambda q: []), ("tolower(id) ==", lambda q: [row])],
                        gets={"/providers/Microsoft.Insights/metrics": _units([400, 1250, 88])})
    [item] = scaling.scaling(client, AGW)["items"]
    assert (item["min"], item["max"], item["current"]) == (8, 125, 9)  # 88 units now -> 9 instances
    assert item["status"] == CRITICAL and "125 at most" in item["detail"]  # 1250 units = the maximum reached


def test_a_gateway_without_capacity_units_still_shows_its_range():
    from tests.conftest import FakeClient
    row = _gateway({"autoscaleConfiguration": {"minCapacity": 1, "maxCapacity": 4}})
    client = FakeClient(query_handlers=[("autoscalesettings", lambda q: []), ("tolower(id) ==", lambda q: [row])])
    [item] = scaling.scaling(client, AGW)["items"]
    assert (item["min"], item["max"], item["current"], item["status"]) == (1, 4, None, INFO)


def test_a_fixed_size_gateway_shows_its_instance_count():
    [item] = scaling.items_for(_gateway({"sku": {"tier": "Standard_v2", "capacity": 3}}), [])
    assert (item["kind"], item["current"]) == ("fixed", 3)


def test_detector_categories():
    assert detectors._wanted("Availability and Performance")
    assert detectors._wanted("Node Health")
    assert not detectors._wanted("Child Detector Demo")
    assert not detectors._wanted("Sample Detectors")
    assert not detectors._wanted("Configuration and Management")


def test_detector_insights_parse():
    dataset = [
        {"renderingProperties": {"type": 7}, "table": {
            "columns": [{"columnName": c} for c in ("Status", "Message", "Data.Name", "Data.Value")],
            "rows": [["Critical", "Memory pressure on 2 nodes", "Summary", "<markdown>`2` nodes</markdown>"],
                     ["Critical", "Memory pressure on 2 nodes", "Troubleshooting", "Run `kubectl top nodes`"],
                     ["Success", "fine", "", ""]]}},
        {"renderingProperties": {"type": 26}, "table": {
            "columns": [{"columnName": c} for c in ("Status", "Title", "Description", "Solution")],
            "rows": [["Warning", "Free tier control plane", "No SLA", "Use Standard tier"]]}},
        {"renderingProperties": {"type": 2, "title": "Node NotReady events"}, "table": {
            "columns": [{"columnName": c} for c in ("Timestamp", "Metric", "Events")],
            "rows": [["2026-11-02T05:40:00Z", "pool (00000C)", 4]]}},
        {"renderingProperties": {"type": 23}, "table": {"columns": [], "rows": [["search config"]]}},
    ]
    insights = detectors._insights(dataset)
    memory = insights[0]
    assert memory["status"] == CRITICAL and memory["text"] == "Memory pressure on 2 nodes"
    assert [d["name"] for d in memory["details"]] == ["Summary", "Troubleshooting"]
    assert insights[1] == {"status": HEALTHY, "text": "fine", "details": []}
    risk = insights[2]
    assert risk["status"] == WARNING and [d["name"] for d in risk["details"]] == ["Description", "Solution"]
    tables, notes = detectors._extras(dataset)
    assert tables == [{"title": "Node NotReady events", "columns": ["Timestamp", "Metric", "Events"],
                       "rows": [["2026-11-02T05:40:00Z", "pool (00000C)", "4"]], "total": 1}]
    assert notes == []


def test_private_endpoint_connection_states():
    row = {"location": "canadacentral", "properties": {"privateEndpointConnections": [
        {"properties": {"privateLinkServiceConnectionState": {"status": "Approved"}, "privateEndpoint": {"id": "/x/pe-ok"}}},
        {"properties": {"privateLinkServiceConnectionState": {"status": "Pending"}, "privateEndpoint": {"id": "/x/pe-new"}}}]}}
    facts = {f["label"]: f["status"] for s in _generic(row) for f in s["facts"] if s["title"].startswith("Private")}
    assert facts == {"pe-ok": HEALTHY, "pe-new": WARNING}


SB = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.ServiceBus/namespaces/bus"
SB_NOW = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
SB_OPTIONS = {"full_warning_percent": 80, "full_critical_percent": 95, "idle_minutes": 60}


def _sb(name, accessed="2026-12-10T14:55:00Z", status="Active", active=0, dead=0, transfer_dead=0, **props):
    return {"name": name, "properties": {"status": status, "accessedAt": accessed, "countDetails": {
        "activeMessageCount": active, "deadLetterMessageCount": dead, "transferDeadLetterMessageCount": transfer_dead,
        "scheduledMessageCount": 0}, "maxDeliveryCount": 10, "lockDuration": "PT30S",
        "defaultMessageTimeToLive": "P10675199DT2H48M5.4775807S", **props}}


class ServiceBusArm:
    """Lists a namespace's queues, topics and each topic's subscriptions; a 403 on one topic's subscriptions."""
    def __init__(self, lists):
        self.lists, self.read = lists, []

    def api_version(self, resource_id):
        return "2021-11-01"

    def get_paged(self, path, version):
        self.read.append(path.removeprefix(SB))
        if path.endswith("/topics/locked/subscriptions"):
            raise AccessDenied("403 on locked: needs Reader on the namespace")
        return self.lists.get(path.removeprefix(SB), [])


def _service_bus(lists):
    client = ServiceBusArm(lists)
    token = details_module._errors.set(errors := [])
    try:
        sections = details_module._service_bus(client, {"id": SB}, SB_OPTIONS, now=SB_NOW)
    finally:
        details_module._errors.reset(token)
    return {s["title"]: s for s in sections}, errors, client.read


def test_service_bus_reads_topic_subscriptions_and_says_what_needs_attention():
    sections, errors, read = _service_bus({
        "/queues": [_sb("orders", active=40, accessed="2026-12-10T11:00:00Z", sizeInBytes=0, maxSizeInMegabytes=1024),
                    _sb("payments", dead=7, sizeInBytes=1020 * 2**20, maxSizeInMegabytes=1024,
                        forwardDeadLetteredMessagesTo="payments-dlq"),
                    _sb("idle", accessed="0001-01-01T00:00:00", status="SendDisabled"),
                    _sb("unused", accessed="1970-01-01T00:00:00Z"), _sb("old", accessed="2026-03-02T09:00:00Z")],
        "/topics": [_sb("events", subscriptionCount=2, sizeInBytes=850 * 2**20, maxSizeInMegabytes=1024),
                    _sb("locked", subscriptionCount=1)],
        "/topics/events/subscriptions": [_sb("billing", dead=3, transfer_dead=2, forwardTo="ledger",
                                             deadLetteringOnMessageExpiration=True, defaultMessageTimeToLive="P14D"),
                                         _sb("audit")]})
    assert {"/topics/events/subscriptions", "/topics/locked/subscriptions"} <= set(read)
    assert len(errors) == 1 and "Reader" in errors[0]  # the 403 is reported, the rest still shown
    needs = sections["Needs attention"]
    rows = [(f["kind"], f["label"], f["status"], f["value"]) for f in needs["facts"]]
    assert rows == [  # one row each: red first, then the most urgent problem, then the most dead-lettered
        ("Queue", "payments", CRITICAL, "100% of 1 GB full: senders are refused once it's full · 7 dead-lettered"),
        ("Queue", "idle", WARNING, "SendDisabled: senders are refused"),
        ("Topic", "events", WARNING, "83% of 1 GB full: senders are refused once it's full"),
        ("Queue", "orders", WARNING, "40 waiting, nothing sent or read for 4 h: is its reader running?"),
        ("Subscription", "events / billing", WARNING, "2 couldn't be forwarded · 3 dead-lettered")]
    assert needs["note"].startswith("Couldn't be forwarded:") and "so a count can be old" in needs["note"]  # said once
    queues = {r[0]: r[-1] for r in sections["Queues (5)"]["table"]["rows"]}
    assert sections["Queues (5)"]["table"]["rows"][0][0] == "payments"  # most dead-lettered first
    assert queues["idle"] == queues["unused"] == "never"  # both of Azure's "never" placeholders
    assert queues["old"] == "on 2026-03-02" and queues["orders"] == "4 h ago"
    subs = sections["Topic subscriptions (2)"]["table"]["rows"]
    assert subs[0] == ["events / billing", "Active", 0, 3, 2, "5 min ago"]
    queue_rules = sections["Delivery rules: queues (5)"]["table"]  # queues and subscriptions each their own table
    sub_rules = sections["Delivery rules: topic subscriptions (2)"]["table"]
    assert queue_rules["columns"][0] == "Queue" and sub_rules["columns"][0] == "Topic / subscription"
    rules = {r[0]: r[1:] for r in sub_rules["rows"]}
    assert rules["events / billing"] == ["10 tries", "30 s", "dead-lettered after 14 days", "ledger",
                                         "its own dead-letter queue"]
    rules = {r[0]: r[1:] for r in queue_rules["rows"]}
    assert set(rules) == {"payments", "orders", "idle", "unused", "old"}
    assert rules["payments"][2:] == ["never expire", None, "payments-dlq"]


def test_service_bus_with_nothing_wrong_says_so_and_idle_check_can_be_off():
    sections, _, _ = _service_bus({"/queues": [_sb("quiet", active=5, accessed="2026-12-09T15:00:00Z")]})
    needs = sections["Needs attention"]
    assert [f["status"] for f in needs["facts"]] == [WARNING] and needs["note"] == ""  # 5 waiting a day; no dead letters
    client = ServiceBusArm({"/queues": [_sb("quiet", active=5, accessed="2026-12-09T15:00:00Z")]})
    quiet = details_module._service_bus(client, {"id": SB}, {**SB_OPTIONS, "idle_minutes": 0}, now=SB_NOW)
    assert quiet[0]["facts"][0]["status"] == HEALTHY and "nothing full" in quiet[0]["facts"][0]["value"]
    assert not any(t.startswith("Delivery rules: topic") for t in sections)  # no subscriptions, no empty table
    assert _service_bus({})[0] == {}  # an empty namespace adds no sections


@pytest.mark.parametrize("path,role_fragment", [
    (f"{AKS}/listClusterUserCredential", "Cluster User Role"),
    (f"{AKS}/providers/microsoft.insights/logs", "Log Analytics Reader"),
    (f"{AKS}/providers/Microsoft.Insights/metrics", "Monitoring Reader"),
    (f"{AKS}/providers/Microsoft.ResourceHealth/availabilityStatuses/current", "Reader on the resource"),
    ("/subscriptions/s/providers/Microsoft.Insights/eventtypes/management/values", "on the subscription"),
    (f"{AKS}/detectors/NodeMemoryPressure", "Reader on the resource"),
    (AKS, "Reader on the resource, its resource group or subscription"),
])
def test_access_denied_names_the_role(path, role_fragment):
    from healthconsole.core.arm import AccessDenied
    error = AccessDenied(path, "The client 'x' does not have authorization")
    assert role_fragment in error.role
    text = str(error)
    assert "Required:" in text and "PIM" in text and "Azure said: The client 'x'" in text
    assert error.short.startswith("No access to")
    assert error.status == 403


def test_kube_403_names_kubernetes_role(monkeypatch):
    class Response:
        status_code = 403
        def json(self):
            return {"message": "pods is forbidden"}
    client = kube.KubeClient.__new__(kube.KubeClient)
    client.server = "https://api"
    client._token_source = lambda: "t"
    client._session = type("S", (), {"request": lambda *a, **k: Response()})()
    with pytest.raises(kube.KubeUnavailable) as caught:
        client.get("/api/v1/pods")
    assert "RBAC Reader" in str(caught.value) and "pods is forbidden" in str(caught.value)


def test_kube_lists_use_watch_cache():
    seen = {}
    client = kube.KubeClient.__new__(kube.KubeClient)
    client.get = lambda path, params=None, raw=False: seen.setdefault(path, params) and {"items": []}
    client.items("/api/v1/pods")
    client.items("/apis/metrics.k8s.io/v1beta1/pods")
    assert seen["/api/v1/pods"] == {"resourceVersion": "0"}
    assert seen["/apis/metrics.k8s.io/v1beta1/pods"] is None


CA = base64.b64encode(b"-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n").decode()


class _KubeArm:
    def __init__(self, posts=None):
        self.posts = posts or []
        self.identity = type("I", (), {"tenant_id": "t", "object_id": "o"})()
        self.token_provider = type("T", (), {"get_token": lambda self, scope: f"token-for-{scope}"})()

    def query(self, kql, subscriptions=None):
        return [{"fqdn": "c-abc.hcp.canadacentral.azmk8s.io", "private": "c-abc.privatelink.canadacentral.azmk8s.io", "portal": ""}]

    def api_version(self, resource_id):
        return "2024-10-01"

    def post(self, path, version, body=None, cache=True):
        self.posts.append(path)
        config = {"clusters": [{"name": "c", "cluster": {"server": "https://c-abc.privatelink.canadacentral.azmk8s.io:443",
                                                         "certificate-authority-data": CA}}],
                  "users": [{"name": "u", "user": {"exec": {"command": "kubelogin"}}}]}
        return {"kubeconfigs": [{"value": base64.b64encode(yamlio.dump(config).encode()).decode()}]}


def _kubeconfig(tmp_path, server, user, insecure=False):
    cluster = {"server": server, "certificate-authority-data": CA}
    if insecure:
        cluster["insecure-skip-tls-verify"] = True
    path = tmp_path / "config"
    path.write_text(yamlio.dump({
        "clusters": [{"name": "c", "cluster": cluster}], "users": [{"name": "u", "user": user}],
        "contexts": [{"name": "my-aks", "context": {"cluster": "c", "user": "u"}}], "current-context": "my-aks"}))
    return path


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(kube, "_desktop_dirs", lambda: [])
    kube._clients.clear()
    monkeypatch.setattr(kube, "KubeClient", lambda server, ca, tokens: types.SimpleNamespace(server=server, tokens=tokens))
    return tmp_path


def test_local_context_is_used_and_exec_is_never_run(isolated, monkeypatch):
    path = _kubeconfig(isolated, "https://c-abc.hcp.canadacentral.azmk8s.io:443",
                       {"exec": {"command": "/bin/rm", "args": ["-rf", "/"]}})
    monkeypatch.setenv("KUBECONFIG", str(path))
    arm = _KubeArm()
    client = kube.client_for(arm, AKS)
    assert "my-aks" in client.source and arm.posts == []
    assert client.tokens() == f"token-for-{kube.AKS_AAD_SERVER_APP}"


def test_falls_back_to_azure_credential(isolated, monkeypatch):
    monkeypatch.setenv("KUBECONFIG", str(_kubeconfig(isolated, "https://other.azmk8s.io", {"token": "x"})))
    arm = _KubeArm()
    client = kube.client_for(arm, AKS)
    assert arm.posts == [f"{AKS}/listClusterUserCredential"]
    assert "fetched from Azure" in client.source


def test_no_fetch_gives_get_credentials_hint(isolated, monkeypatch):
    monkeypatch.setenv("KUBECONFIG", str(_kubeconfig(isolated, "https://c-abc.hcp.canadacentral.azmk8s.io", {"token": "x"},
                                                     insecure=True)))
    with pytest.raises(kube.KubeUnavailable) as caught:
        kube.client_for(_KubeArm(), AKS, {"fetch_credentials": False})
    text = str(caught.value)
    assert "az aks get-credentials -g rg -n c" in text and "skips TLS verification" in text


def test_a_context_whose_server_isnt_https_is_never_used(isolated, monkeypatch):
    monkeypatch.setenv("KUBECONFIG", str(_kubeconfig(isolated, "http://c-abc.hcp.canadacentral.azmk8s.io", {"token": "x"})))
    with pytest.raises(kube.KubeUnavailable) as caught:
        kube.client_for(_KubeArm(), AKS, {"fetch_credentials": False})
    assert "server isn't https" in str(caught.value)


def _secret(name, days=None, enabled=True, content_type=None):
    import time as _time
    attributes = {"enabled": enabled}
    if days is not None:
        attributes["exp"] = int(_time.time() + days * 86400 + 3600)
    props = {"attributes": attributes, "secretUri": "https://v.vault.azure.net/secrets/" + name}
    if content_type:
        props["contentType"] = content_type
    return {"name": name, "properties": props}


def test_secret_expiry_colours():
    from healthconsole.core.explore import keyvault
    from tests.conftest import FakeClient
    vault = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/v"
    client = FakeClient(gets={"/secrets": {"value": [_secret("old", -3), _secret("urgent", 3), _secret("soon", 10),
                                                     _secret("fine", 200), _secret("forever"),
                                                     _secret("off", -50, enabled=False)]},
                              "/keys": {"value": []}})
    result = keyvault.expiry(client, vault, warn_days=30, critical_days=7)
    statuses = {i["name"]: i["status"] for i in result["secrets"]}
    assert statuses == {"old": CRITICAL, "urgent": CRITICAL, "soon": WARNING, "fine": HEALTHY,
                        "forever": INFO, "off": INFO}
    assert [i["name"] for i in result["secrets"]][:3] == ["old", "urgent", "soon"]
    signals = {s.name: s for s in keyvault.signals(result)}
    assert signals["secrets expired"].status == CRITICAL and "old" in signals["secrets expired"].detail
    assert signals["secrets expiring"].status == CRITICAL and "urgent" in signals["secrets expiring"].detail
    assert signals["secrets expiring soon"].status == WARNING and "soon" in signals["secrets expiring soon"].detail


def test_certificates_reported_once_from_their_backing_secret():
    from healthconsole.core.explore import keyvault
    from tests.conftest import FakeClient
    vault = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/v"
    client = FakeClient(gets={"/secrets": {"value": [_secret("tls", 5, content_type="application/x-pkcs12"),
                                                     _secret("db-password", 100)]},
                              "/keys": {"value": [_secret("tls", 5), _secret("signing", 100)]}})
    result = keyvault.expiry(client, vault, warn_days=30, critical_days=7)
    assert [i["name"] for i in result["certificates"]] == ["tls"]
    assert result["certificates"][0]["status"] == CRITICAL
    assert [i["name"] for i in result["secrets"]] == ["db-password"]
    assert [i["name"] for i in result["keys"]] == ["signing"]


def test_vault_scan_adds_app_service_certificates():
    from healthconsole.core import checks
    from tests.conftest import FakeClient, SUB
    vault = f"/subscriptions/{SUB}/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/v"
    vault_row = {"id": vault, "name": "v", "resourceGroup": "rg", "subscriptionId": SUB, "properties": {}}
    cert_row = {"id": "/subscriptions/x/resourceGroups/web/providers/Microsoft.Web/certificates/site",
                "name": "site", "resourceGroup": "web", "subscriptionId": SUB,
                "expires": "2000-01-01T00:00:00Z", "keyVault": ""}
    client = FakeClient(gets={"/secrets": {"value": [_secret("soon", 10)]}, "/keys": {"value": []}},
                        query_handlers=[("microsoft.keyvault/vaults", lambda q: [vault_row]),
                                        ("microsoft.web/certificates", lambda q: [cert_row])])
    result = checks.keyvault_scan(client, [SUB], 30, critical_days=7)
    by_name = {r["name"]: r for r in result["rows"]}
    assert by_name["site"]["source"] == "App Service" and by_name["site"]["status"] == CRITICAL
    assert by_name["soon"]["subscription_id"] == SUB.lower() and by_name["soon"]["kind"] == "secret"
    assert result["counts"]["expired"] == 1 and result["counts"]["warning"] == 1


def test_secret_metadata_access_message():
    from healthconsole.core.arm import AccessDenied
    error = AccessDenied("/subscriptions/s/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/v/secrets")
    assert "never values" in error.what and "Reader on the vault" in error.role


def test_recommendations_include_what_is_inside_the_resource():
    from healthconsole.core.explore import advice
    from tests.conftest import FakeClient

    service = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.ApiManagement/service/gw"
    queries = []

    def advisor(kql):
        queries.append(kql)
        return [{"own": False, "n": 288, "parts": ["apis/a", "apis/b"], "category": "Security", "impact": "High",
                 "problem": "p2", "solution": "s2"},
                {"own": True, "n": 1, "parts": [""], "category": "Security", "impact": "Low", "problem": "p1",
                 "solution": "s1"}]

    out = advice.recommendations(FakeClient(query_handlers=[("AdvisorResources", advisor),
                                                            ("securityresources", lambda kql: [])]), service)
    assert [(r["on"], r["count"]) for r in out["advisor"]] == [("", 1), (["apis/a", "apis/b"], 288)]
    assert f'startswith "{service.lower()}/"' in queries[0] and "summarize n = count()" in queries[0]


def test_advisor_text_and_links_from_either_format():
    from healthconsole.core.explore import advice
    from tests.conftest import FakeClient

    site = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/sites/fn"
    queries = []

    def advisor(kql):
        queries.append(kql)
        own = {"own": True, "n": 1, "parts": [""]}
        return [{**own, "category": "Security", "impact": "High", "problem": "Enable auth", "solution": "Enable auth", "link": ""},
                {**own, "category": "HighAvailability", "impact": "Medium", "problem": "Separate web apps from web APIs",
                 "solution": "Separate web apps from web APIs", "link": "https://learn.microsoft.com/x"},
                {**own, "category": "Cost", "impact": "Low", "problem": "Right-size", "solution": "Use a smaller plan", "link": ""}]

    out = advice.recommendations(FakeClient(query_handlers=[("AdvisorResources", advisor),
                                                            ("securityresources", lambda kql: [])]), site)
    by = {r["category"]: r for r in out["advisor"]}
    assert "coalesce(tostring(properties.shortDescription.problem), tostring(properties.label))" in queries[0]
    assert by["Security"]["solution"] == "" and by["Cost"]["solution"] == "Use a smaller plan"  # said once, not twice
    assert by["HighAvailability"]["guide"] == "" and by["HighAvailability"]["link"].startswith("https://")
    assert by["Cost"]["guide"] == advice.ADVISOR_GUIDES["Cost"] and by["Security"]["guide"] == advice.ADVISOR_GUIDES["Security"]


def test_recommendations_leave_cached_rows_as_they_were():
    from healthconsole.core.explore import advice
    from tests.conftest import FakeClient

    cached = [{"own": True, "n": 1, "parts": [""], "category": "Cost", "impact": "Low", "problem": "p", "solution": "s"}]
    client = FakeClient(query_handlers=[("AdvisorResources", lambda kql: cached), ("securityresources", lambda kql: [])])
    first, second = advice.recommendations(client, "/x/r"), advice.recommendations(client, "/x/r")
    assert first == second and cached[0]["own"] is True and len(first["advisor"]) == 1


def test_advisor_merges_a_reviews_copy_of_a_recommendation():
    from healthconsole.core.explore import advice
    from tests.conftest import FakeClient

    queries = []
    advice.recommendations(FakeClient(query_handlers=[("AdvisorResources", lambda kql: queries.append(kql) or []),
                                                      ("securityresources", lambda kql: [])]), "/x/r")
    kql = queries[0]
    assert "rtype = coalesce(tostring(properties.recommendationTypeId), name)" in kql
    assert kql.index("where rid ==") < kql.index(advice.ONE_PER_TYPE) < kql.index("extend own") and "by rid, rtype" in advice.ONE_PER_TYPE
    assert "link = max(link)" in advice.ONE_PER_TYPE and "review = max(review)" in advice.ONE_PER_TYPE
    assert advice.ONE_PER_TYPE.endswith(" by rid, rtype")  # not by link: the review's copy differs only there
    assert kql.endswith("by own, category, impact, problem, solution, link, review")


def test_diagnostics_lists_detectors_then_runs_one_at_a_time(monkeypatch):
    from healthconsole.core.explore import detectors
    listed = [{"name": "health-a", "title": "A", "category": "Availability and Performance"},
              {"name": "other-b", "title": "B", "category": "Configuration"}]
    monkeypatch.setattr(detectors, "available", lambda client, rid: (listed, "2024-01-01", None, None))
    calls = []

    class Arm:
        def get(self, path, version, params=None, tolerate=()):
            calls.append(path)
            return {"properties": {"status": {"statusId": 1}, "dataset": []}}

        def api_version(self, rid):
            return "2024-01-01"
    plan = detectors.plan(Arm(), "/r", only_health=False)
    assert [d["name"] for d in plan["detectors"]] == ["health-a", "other-b"] and not calls  # listing runs nothing
    one = detectors.run_one(Arm(), "/r", "other-b")
    assert one["status"] == "warning" and calls == ["/r/detectors/other-b"]
    assert "error" in detectors.run_one(Arm(), "/r", "missing")


def test_a_detector_answer_is_read_once_for_the_check_the_tab_and_its_count(monkeypatch):
    from healthconsole.core.arm import ArmTimeout
    from healthconsole.core.credentials import Identity
    from healthconsole.core.explore import detectors
    listed = [{"name": "oomkilled", "title": "OOM-Killed Pods", "category": "Cluster and Control Plane Availability and Performance"}]
    monkeypatch.setattr(detectors, "available", lambda client, rid: (listed, "2024-01-01", None, None))
    calls, fail = [], []

    class Arm:
        identity, is_fresh = Identity("oid-1", "a", "t-1"), False

        def get(self, path, version, params=None, tolerate=()):
            calls.append(path)
            if fail:
                raise ArmTimeout("slow")
            return {"properties": {"status": {"statusId": 0}, "dataset": []}}

        def api_version(self, rid):
            return "2024-01-01"
    check = detectors.run(Arm(), "/R")  # the health check's set is the tab's: availability counts
    assert [r["name"] for r in check["results"]] == ["oomkilled"] and check["results"][0]["status"] == "critical"
    assert detectors.run_one(Arm(), "/r", "oomkilled")["status"] == "critical" and len(calls) == 1  # the tab reuses it
    other = Arm()
    other.identity = Identity("oid-2", "b", "t-1")
    detectors.run_one(other, "/r", "oomkilled")
    assert len(calls) == 2  # another viewer reads with their own access
    fresh = Arm()
    fresh.is_fresh = True
    fail.append(True)
    assert "error" in detectors.run_one(fresh, "/r", "oomkilled") and len(calls) == 3  # Refresh asks again
    assert "error" in detectors.run_one(fresh, "/r", "oomkilled") and len(calls) == 4  # a Refresh always asks
    kept = detectors.run_one(Arm(), "/r", "oomkilled")
    assert kept["failed_at"] and len(calls) == 4  # a visit reuses the failure for a few minutes, no second 30 s wait


def test_a_detector_azure_fails_on_is_unknown_not_fine(monkeypatch):
    """A 500/503 from a detector is Azure failing to run it: unknown with its error, never "info, nothing found"."""
    from healthconsole.core.arm import ArmError
    from healthconsole.core.explore import detectors
    listed = [{"name": "hostoffline", "title": "Host offline", "category": "Availability and Performance"}]
    monkeypatch.setattr(detectors, "available", lambda client, rid: (listed, "2024-01-01", None, None))

    class Arm:
        def __init__(self, status):
            self.status = status

        def get(self, path, version, params=None, tolerate=()):
            if self.status in tolerate:
                return None
            raise ArmError(f"Azure returned {self.status}: Internal error", self.status)

        def api_version(self, rid):
            return "2024-01-01"
    for status in (500, 503):
        (result,) = detectors.run(Arm(status), f"/failing-{status}")["results"]
        assert result["status"] == "unknown" and f"Azure returned {status}" in result["error"]


def test_a_pod_pending_for_a_moment_is_not_a_pending_pod(monkeypatch):
    """kube_pod_status_phase is a 5-minute average: 0.2 Pending rounds to none, so no "warning · 0 · 0 pending:"."""
    from healthconsole.core import health
    from healthconsole.core.explore import aks

    def series(namespace, phase, average):
        return {"metadatavalues": [{"name": {"value": "namespace"}, "value": namespace},
                                   {"name": {"value": "phase"}, "value": phase}], "data": [{"average": average}]}

    class Client:
        def get(self, path, api_version, params=None, tolerate=()):
            return {"value": [{"timeseries": [series("shop", "Pending", 0.2), series("shop", "Running", 12),
                                              series("jobs", "Pending", 1.6)]}]}

    assert aks.pod_phases(Client(), "/c") == [{"namespace": "jobs", "phase": "Pending", "pods": 2},
                                              {"namespace": "shop", "phase": "Running", "pods": 12}]
    monkeypatch.setattr(aks, "pod_phases", lambda client, cluster: [{"namespace": "shop", "phase": "Running", "pods": 12}])
    monkeypatch.setattr(aks, "failed_split", lambda *a: [])
    (signal,) = health._aks_signals(None, types.SimpleNamespace(id="/c"))
    assert signal.status == HEALTHY and signal.value == 12


def test_a_detector_finding_has_a_time_only_when_azure_gave_it_one():
    params = {"startTime": "2026-12-06T17:30:00Z", "endTime": "2026-12-07T17:31:00Z"}
    insights = [{"status": CRITICAL, "text": "As of 2026-12-07 17:30:00, exceptions", "details": [
                    {"name": "Sample", "value": "{ 12/07/2026 08:40:15 Unable to acquire Singleton lock }"}]},
                {"status": HEALTHY, "text": "fine", "details": [{"name": "Window", "value": "ending 2026-12-07 17:30:00Z"}]}]

    def table(rendering, columns, rows):
        return {"renderingProperties": {"type": rendering}, "table": {
            "columns": [{"columnName": n, "dataType": t} for n, t in columns], "rows": rows}}
    events = table(2, [("Timestamp", "DateTime"), ("EventName", "String"), ("Count", "Int64")],
                   [["2026-12-07T08:40:00Z", "AppCrashed", 1], ["2026-12-07T09:00:00Z", "AppCrashed", 0],
                    ["2026-12-01T08:00:00Z", "AppCrashed", 3]])
    series = table(8, [("PreciseTimeStamp", "DateTime"), ("Hits", "Int64")],
                   [[f"2026-12-07T0{h % 10}:00:00Z", 5] for h in range(detectors.EVENT_TABLE_MAX_ROWS + 1)])
    times = detectors._event_times([events, series], insights, params)
    # the Message's "As of", a healthy finding, a zero count, outside the window and a metric series don't count
    assert times == ["2026-12-07T08:40:00Z", "2026-12-07T08:40:15Z"]
    assert detectors._event_times([], [{"status": WARNING, "text": "Health Check is off", "details": []}], params) == []

