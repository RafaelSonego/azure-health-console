import re
from datetime import date, datetime, timedelta, timezone

from healthconsole.core.explore import aks, aks_checks, kube, vmss

TODAY = date(2026, 11, 10)


def node(name, pool="user", ready=True, reason="", pressure=None, cordoned=False, image="202610.30.0", cpu="3860m",
         memory="12Gi", pods="110", taints=()):
    conditions = [{"type": "Ready", "status": "True" if ready else "False", "reason": reason, "message": "kubelet stopped"}]
    if pressure:
        conditions.append({"type": pressure, "status": "True", "reason": "KubeletHasPressure"})
    return {"metadata": {"name": name, "creationTimestamp": "2026-10-01T00:00:00Z",
                         "labels": {"kubernetes.azure.com/agentpool": pool, "node.kubernetes.io/instance-type": "Standard_D4s_v5",
                                    "topology.kubernetes.io/zone": "canadacentral-1",
                                    "kubernetes.azure.com/node-image-version": f"AKSUbuntu-2204gen2containerd-{image}"}},
            "spec": {"unschedulable": cordoned, "taints": list(taints)},
            "status": {"conditions": conditions, "allocatable": {"cpu": cpu, "memory": memory, "pods": pods},
                       "nodeInfo": {"kubeletVersion": "v1.34.4", "osImage": "Ubuntu 22.04.5 LTS", "kernelVersion": "5.15",
                                    "containerRuntimeVersion": "containerd://1.7"}}}


def pod(node_name, cpu="500m", memory="1Gi", phase="Running"):
    return {"spec": {"nodeName": node_name, "containers": [{"resources": {"requests": {"cpu": cpu, "memory": memory}}}]},
            "status": {"phase": phase}}


def named(p, name, ns="shop", owner=("ReplicaSet", "web-7d9f8c6b5"), ready=True, restarts=0, finished=None):
    p["metadata"] = {"name": name, "namespace": ns, "creationTimestamp": "2026-11-30T10:00:00Z",
                     "ownerReferences": [{"kind": owner[0], "name": owner[1]}] if owner else []}
    state = {"terminated": {"reason": "Error", "finishedAt": finished}} if finished else {"running": {}}
    p["status"]["containerStatuses"] = [{"name": "app", "ready": ready, "restartCount": restarts, "state": state}]
    return p


def warning(reason, kind, name, ns="", last=None):
    last = last or (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"type": "Warning", "reason": reason, "involvedObject": {"kind": kind, "name": name, "namespace": ns},
            "lastTimestamp": last, "count": 2, "message": f"{reason} happened"}


def test_each_node_lists_its_pods_and_the_events_of_both():
    now = datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc)
    pods = [named(pod("a"), "web-1"), named(pod("a"), "web-2", ready=False, restarts=7),
            named(pod("a", phase="Failed"), "old", finished="2026-11-20T00:00:00Z"),  # left over: listed last, not counted
            named(pod("a", phase="Pending"), "new"), named(pod("a", phase="Succeeded"), "done"),  # finished: not on it
            named(pod("b"), "db-0", ns="data", owner=("StatefulSet", "db")), named(pod(None, phase="Pending"), "unplaced")]
    at = "2026-12-01T10:00:00Z"
    events = aks.api_warning_events([warning("BackOff", "Pod", "web-2", "shop", last=at), warning("OOMKilling", "Node", "a", last="2026-12-01T10:20:00Z"),
                                     warning("FailedMount", "Pod", "db-0", "data", last=at), warning("Ghost", "Pod", "gone", "shop", last=at),
                                     warning("ScalingLimited", "HorizontalPodAutoscaler", "web", "shop", last=at)], 24, now)
    rows = [{"name": "a", "pods": {"placed": 3}}, {"name": "b", "pods": {"placed": 1}}, {"name": "c", "pods": {"placed": 0}}]
    a, b, c = aks.attach_node_pods(rows, pods, events, leftover_hours=24, now=now)
    assert [p["pod"] for p in a["pod_list"]] == ["web-2", "new", "web-1", "old"]  # Workloads' order; left over last
    assert a["pods"]["not_ready"] == 2 and a["pod_list"][-1]["leftover"]
    assert [e["Reason"] for e in a["events"]] == ["OOMKilling", "BackOff"]  # newest first; the HPA's and gone pod's aren't a node's
    assert b["pod_list"][0]["workload"] == "StatefulSet/db" and [e["Reason"] for e in b["events"]] == ["FailedMount"]
    assert c["pod_list"] == [] and c["events"] == [] and c["pods"]["not_ready"] == 0


def test_pods_no_node_holds_yet_are_listed_so_the_overview_counts_them_like_triage():
    now = datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc)
    pods = [named(pod(None, phase="Pending"), "waiting"), named(pod("a", phase="Pending"), "placed"),
            named(pod(None, phase="Succeeded"), "done")]
    (row,) = aks.unplaced_pods(pods, 24, now)
    assert row["pod"] == "waiting" and row["workload"] == "Deployment/web" and not row["leftover"]
    assert sum(p["pods"] for p in aks.pod_readiness(pods, 24, now)) == 2  # Triage's count: the same two pods


def test_node_rows():
    nodes = [node("a"), node("b", ready=False, reason="KubeletNotReady"), node("c", pressure="MemoryPressure"),
             node("d", cordoned=True, taints=[{"key": "gpu", "value": "true", "effect": "NoSchedule"}]),
             node("e", image="202312.06.0")]
    pods = [pod("a"), pod("a", cpu="1500m", memory="2Gi"), pod("a", phase="Succeeded"), pod("b", phase="Pending")]
    metrics = [{"metadata": {"name": "a"}, "usage": {"cpu": "965m", "memory": "6Gi"}}]
    rows = {r["name"]: r for r in aks_checks.node_rows(nodes, pods, metrics, TODAY)}
    a = rows["a"]
    assert a["status"] == "healthy" and a["pods"] == {"placed": 2, "max": 110}  # the finished pod isn't placed
    assert a["cpu"]["requested_pct"] == 52 and a["cpu"]["used_pct"] == 25 and a["memory"]["requested_pct"] == 25
    assert rows["b"]["status"] == "critical" and rows["b"]["problems"][0].startswith("NotReady: KubeletNotReady")
    assert rows["b"]["cpu"]["used_pct"] is None  # no metrics for it: unknown, not 0%
    assert rows["c"]["status"] == "warning" and "MemoryPressure" in rows["c"]["problems"]
    assert rows["d"]["status"] == "warning" and rows["d"]["taints"] == ["gpu=true:NoSchedule"]
    assert rows["e"]["node_image_age"] == 1070 and "node image 1070 days old" in rows["e"]["problems"]
    order = [r["name"] for r in aks_checks.node_rows(nodes, pods, metrics, TODAY)]
    assert order[0] == "b" and order[-1] == "a"  # NotReady first, healthy last


def test_nodes_through_the_api_and_the_fallback(monkeypatch):
    class Kube:
        source = "kubeconfig context aks-shop"

        def get(self, path, params=None, raw=False):
            return {"gitVersion": "v1.34.4"}

        def items(self, path, params=None):
            return {"/api/v1/nodes": [node("a")], "/api/v1/pods": [named(pod("a"), "web-1")],
                    "/apis/metrics.k8s.io/v1beta1/nodes": [], "/apis/autoscaling/v2/horizontalpodautoscalers": [],
                    "/apis/metrics.k8s.io/v1beta1/pods": [{"metadata": {"name": "web-1", "namespace": "shop"},
                                                           "containers": [{"usage": {"cpu": "50m", "memory": "1536Mi"}}]}],
                    "/api/v1/events": [warning("BackOff", "Pod", "web-1", "shop"), warning("NodeNotReady", "Node", "a")]}[path]

    monkeypatch.setattr(kube, "client_for", lambda *a, **k: Kube())
    out = aks.nodes(object(), "/subscriptions/s/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/shop")
    assert out["source"] == "kubernetes" and [n["name"] for n in out["nodes"]] == ["a"]
    assert out["pools"][0]["pool"] == "user" and out["pools"][0]["nodes"] == 1 and out["unreadable"] == []
    a = out["nodes"][0]
    assert [p["pod"] for p in a["pod_list"]] == ["web-1"] and a["pod_list"][0]["workload"] == "Deployment/web"
    assert sorted(e["Reason"] for e in a["events"]) == ["BackOff", "NodeNotReady"]  # its own and its pod's
    assert out["events_hours"] == 1 and out["events_error"] is None
    user = out["pool_workloads"]["user"]  # who reserves the pool, and who uses more memory than it reserves
    assert user["by_cpu"][0] == {"namespace": "shop", "workload": "Deployment/web", "pods": 1, "cpu_request": 500,
                                 "memory_request": 1024, "cpu": 50, "memory": 1536}
    assert [r["workload"] for r in user["over_memory"]] == ["Deployment/web"] and user["measured"]

    def unreachable(*a, **k):
        raise kube.KubeUnavailable("The cluster's API server isn't reachable from this machine.")

    monkeypatch.setattr(kube, "client_for", unreachable)
    monkeypatch.setattr(aks, "resource_logs", lambda client, rid, query, timespan="PT1H": [
        {"Computer": "aks-user-1", "Status": "Ready", "KubeletVersion": "v1.34.4",
         "Labels": '[{"kubernetes.azure.com/agentpool": "user", "node.kubernetes.io/instance-type": "Standard_D4s_v5"}]'},
        {"Computer": "aks-user-2", "Status": "NotReady", "KubeletVersion": "v1.34.4", "Labels": "not json"}])
    out = aks.nodes(object(), "/x")
    assert out["source"] == "container_insights" and "isn't reachable" in out["reason"]
    assert [(n["name"], n["status"], n["pool"]) for n in out["nodes"]] == [("aks-user-1", "healthy", "user"),
                                                                          ("aks-user-2", "critical", "")]
    monkeypatch.setattr(aks, "resource_logs", lambda *a, **k: [])
    out = aks.nodes(object(), "/x")
    assert not out["available"] and "no node data" in out["fallback"]


def test_namespace_pod_list_is_allowed_but_node_writes_are_not():
    import pytest

    from healthconsole.core.guarded import WriteBlocked
    kube.check_kube_read("GET", "/api/v1/nodes")
    for method, path in (("PATCH", "/api/v1/nodes/a"), ("GET", "/api/v1/nodes/a/proxy/logs"), ("POST", "/api/v1/nodes")):
        with pytest.raises(WriteBlocked):
            kube.check_kube_read(method, path)


def test_an_unreachable_cluster_is_tried_once_then_answered_from_memory(monkeypatch):
    aks._unreachable.clear()
    tries = []

    def unreachable(*a, **k):
        tries.append(1)
        raise kube.KubeUnreachable("The cluster's API server isn't reachable from this machine.")

    monkeypatch.setattr(kube, "client_for", unreachable)
    cluster = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/private"
    for _ in range(3):
        assert "isn't reachable" in aks._connect(object(), cluster, None)[1]
    assert len(tries) == 1

    class Fresh:
        is_fresh = True
    aks._connect(Fresh(), cluster, None)
    assert len(tries) == 2  # a Refresh tries the network again


def test_a_refused_cluster_is_asked_again(monkeypatch):
    aks._unreachable.clear()
    tries = []

    def refused(*a, **k):
        tries.append(1)
        raise kube.KubeUnavailable("No access to the Kubernetes API (HTTP 403)")

    monkeypatch.setattr(kube, "client_for", refused)
    aks._connect(object(), "/c", None)
    aks._connect(object(), "/c", None)
    assert len(tries) == 2  # a 403 answers fast; only a missing network path is remembered


def test_pool_profiles_say_when_a_pool_is_stopped():
    class Client:
        def query(self, kql):
            return [{"properties": {"agentPoolProfiles": [
                {"name": "user", "enableAutoScaling": True, "minCount": 1, "maxCount": 5, "count": 2, "vmSize": "D4", "mode": "User",
                 "powerState": {"code": "Stopped"}},
                {"name": "sys", "enableAutoScaling": False, "count": 3, "vmSize": "D2", "mode": "System", "powerState": {"code": "Running"}}]}}]

    pools = aks.pool_profiles(Client(), "/subscriptions/s/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/shop")
    assert pools["user"]["stopped"] is True and pools["sys"]["stopped"] is False
    assert pools["user"]["max"] == 5 and pools["sys"]["autoscale"] is False


CLUSTER = "/subscriptions/s1/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/shop"
NODE_RG = "/subscriptions/s1/resourceGroups/MC_rg_shop/providers/Microsoft.Compute"
DEGRADED = ("The Physical Host in which your VM is running is potentially degraded. The Azure platform will attempt to safely "
            "migrate your VM. You have the option to wait for the completion notification or redeploy your VM before "
            "11/30/2026 12:14 PM UTC time to avoid unexpected disruptions.")


def health(at, title, cause="PlatformInitiated", details="", state="Degraded", category="ResourceHealth"):
    return {"eventTimestamp": at, "category": {"value": category},
            "properties": {"title": title, "cause": cause, "details": details, "currentHealthStatus": state}}


def test_the_redeploy_date_is_read_from_azures_message():
    assert vmss.redeploy_deadline(DEGRADED) == "2026-11-30T12:14:00Z"
    assert vmss.redeploy_deadline("redeploy your VM before 1/5/2027 9:05:30 am UTC") == "2027-01-05T09:05:30Z"
    assert vmss.redeploy_deadline("We're sorry, your virtual machine isn't available") is None
    assert vmss.redeploy_deadline("before 13/45/2026 12:14 PM UTC") is None and vmss.redeploy_deadline(None) is None


def test_only_what_azure_itself_did_counts_grouped_by_title_with_a_pending_date_first():
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    events = [health("2026-10-31T12:14:54Z", "Degraded performance detected", details=DEGRADED, state="Unavailable"),
              health("2026-10-31T13:27:10Z", "Unknown: Virtual machines health status has been unknown for 15 minutes", details="Unknown"),
              health("2026-11-28T13:46:10Z", "Degraded performance detected", details=""),  # a repeat with no message keeps the first's
              health("2026-11-28T14:19:41Z", "Unknown: Virtual machines health status has been unknown for 15 minutes"),
              health("2026-11-29T08:00:00Z", "Stopping and deallocating", cause="UserInitiated"),  # someone on the team: not Azure's
              health("2026-11-29T09:00:00Z", "Unknown", cause="Unknown"),
              health("2026-11-29T10:00:00Z", "Create or Update Virtual Machine Scale Set", category="Administrative")]
    rows = vmss.platform_host_events(events, now)
    assert [r["title"] for r in rows] == ["Degraded performance detected",  # its date is still ahead: first, though older
                                          "Unknown: Virtual machines health status has been unknown for 15 minutes"]
    degraded, unknown = rows
    assert (degraded["count"], degraded["first"], degraded["last"]) == (2, "2026-10-31T12:14:54Z", "2026-11-28T13:46:10Z")
    assert degraded["details"] == DEGRADED and degraded["deadline"] == "2026-11-30T12:14:00Z" and not degraded["deadline_passed"]
    assert degraded["health"] == "Degraded"  # health after the latest one
    assert unknown["count"] == 2 and unknown["details"] == "" and unknown["deadline"] is None  # Azure's "Unknown" isn't a message
    after = vmss.platform_host_events(events, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert after[0]["title"].startswith("Unknown") and after[1]["deadline_passed"]  # past its date: back in time order


SET = f"{NODE_RG}/virtualMachineScaleSets/aks-user-1-vmss"


def on(resource, event, n):
    """An Activity Log event about `resource`, upper case as Azure writes resourceId."""
    return {**event, "resourceId": resource.upper(), "eventDataId": f"e{n}"}


class HostClient:
    """The cluster's record, its node resource group's scale sets, instances and VMs, and the Activity Log: per scale
    set (its instances' events in it) or per plain VM, filtered by time like Azure's."""

    def __init__(self, log, node_rg="MC_rg_shop", refuse=()):
        self.log, self.node_rg, self.refuse, self.filters, self.queries = log, node_rg, refuse, [], []

    def query(self, kql, subscriptions=None, limit=None):
        self.queries.append(kql)
        return [{"nodeRG": self.node_rg}] if '"' + CLUSTER.lower() + '"' in kql else []

    def get_paged(self, path, api_version, params=None, timeout=None):
        vm = lambda vid, name: {"id": vid, "properties": {"osProfile": {"computerName": name}}}  # noqa: E731
        return {f"{NODE_RG}/virtualMachineScaleSets": [{"id": SET, "name": "aks-user-1-vmss", "tags": {"aks-managed-poolName": "user"}}],
                f"{SET}/virtualMachines": [vm(f"{SET}/virtualMachines/{i}", f"aks-user-1-vmss00000{i}") for i in (0, 3)],
                f"{NODE_RG}/virtualMachines": [vm(f"{NODE_RG}/virtualMachines/aks-sys-0", "AKS-SYS-0"), {"id": "no-name"}]}[path]

    def get_pages(self, path, api_version, params=None, max_pages=10, timeout=None):
        assert path == "/subscriptions/s1/providers/Microsoft.Insights/eventtypes/management/values"
        found = re.match(r"eventTimestamp ge '([^']+)'(?: and eventTimestamp le '([^']+)')? and resourceUri eq '([^']+)'$", params["$filter"])
        start, end, uri = found.groups()
        self.filters.append(params["$filter"])
        if uri.endswith(self.refuse):
            raise aks.ArmError("Azure is throttling these reads (too many requests). Try again in 5 s.\nmore", 429)
        events = [e for e in self.log.get(uri, []) if e["eventTimestamp"] >= start and (not end or e["eventTimestamp"] <= end)]
        return events, uri.endswith("aks-sys-0")


def test_host_events_reads_each_scale_set_once_and_finds_its_instances_removed_ones_too():
    now = datetime(2026, 11, 29, 12, 34, 56, tzinfo=timezone.utc)
    three, gone = f"{SET}/virtualMachines/3", f"{SET}/virtualMachines/22"
    client = HostClient({SET: [on(three, health("2026-10-31T12:14:54Z", "Degraded performance detected", details=DEGRADED), 1),
                               on(three, health("2026-11-29T08:00:00Z", "Stopping and deallocating", cause="UserInitiated"), 2),
                               on(gone, health("2026-11-20T00:00:00Z", "Redeploying due to host failure"), 3),
                               on(SET, health("2026-11-21T00:00:00Z", "Degraded"), 4)],
                         f"{NODE_RG}/virtualMachines/aks-sys-0": [health("2026-11-20T00:00:00Z", "Host reboot due to planned maintenance")]})
    out = aks.host_events(client, CLUSTER, days=30, now=now)
    assert out["available"] and out["days"] == 30 and out["read"] == 3 and out["failed"] == 0 and out["errors"] == []
    # matched by computer name, lower case like the node's; a removed instance named the way Azure names it (22 = "m")
    assert list(out["nodes"]) == ["aks-sys-0", "aks-user-1-vmss000003", "aks-user-1-vmss00000m"]
    assert out["nodes"]["aks-user-1-vmss000003"]["vm_id"] == three and not out["nodes"]["aks-user-1-vmss000003"]["gone"]
    assert [e["title"] for e in out["nodes"]["aks-user-1-vmss000003"]["events"]] == ["Degraded performance detected"]
    assert out["nodes"]["aks-user-1-vmss00000m"]["gone"]
    assert out["scale_sets"] == [{"id": SET, "name": "aks-user-1-vmss", "pool": "user", "instances": 2, "events": 4, "azure": 3}]
    assert out["partial"] == ["aks-sys-0"]  # pages left over are said, not hidden
    uris = [f.split("resourceUri eq ")[1] for f in client.filters]
    assert sorted(set(uris)) == sorted({f"'{SET}'", f"'{NODE_RG}/virtualMachines/aks-sys-0'"})  # never per instance
    assert all(f.startswith("eventTimestamp ge '2026-10-30T12:00:00Z' and ") for f in client.filters if "aks-sys-0" in f)


def test_host_events_says_which_nodes_couldnt_be_read_and_when_nothing_could():
    client = HostClient({}, refuse=("aks-user-1-vmss",))
    out = aks.host_events(client, CLUSTER, days=7, now=datetime(2026, 11, 29, tzinfo=timezone.utc))
    assert out["available"] and out["failed"] == 2 and out["nodes"] == {}  # the scale set's two nodes
    assert out["errors"] == ["Azure is throttling these reads (too many requests). Try again in 5 s."]  # first line only
    out = aks.host_events(HostClient({}, node_rg=""), CLUSTER)
    assert not out["available"] and "node resource group" in out["reason"]


def test_host_events_route_reads_the_configured_days(monkeypatch):
    from flask import Flask
    from healthconsole.core import config
    from healthconsole.web import create_blueprint
    asked = []
    monkeypatch.setattr(aks, "host_events", lambda client, rid, days: asked.append((rid, days)) or {"available": True, "days": days})
    settings = config.load("/nonexistent")
    settings["aks"]["host_events_days"] = 45
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: object(), settings, authorize=lambda: None))
    got = app.test_client().get(f"/api/explore/host-events?id={CLUSTER}")
    assert got.status_code == 200 and got.get_json()["days"] == 45 and asked == [(CLUSTER, 45)]


def test_host_events_days_must_be_within_what_azure_keeps():
    import pytest
    from healthconsole.core import config
    assert config.from_data({})["aks"]["host_events_days"] == 30
    assert config.from_data({"aks": {"host_events_days": 90}})["aks"]["host_events_days"] == 90
    for bad in (0, 91):
        with pytest.raises(config.ConfigError, match="host_events_days must be 1 to 90"):
            config.from_data({"aks": {"host_events_days": bad}})


class HealthNow(HostClient):
    """HostClient that also answers Resource Health now for its VMs (`states`), or refuses to."""
    states = {}

    def query(self, kql, subscriptions=None, limit=None):
        if not kql.startswith("HealthResources"):
            return super().query(kql, subscriptions, limit)
        self.asked = kql
        if self.states is None:
            raise aks.ArmError("no access")
        return [{"id": f"{vm.upper()}/providers/Microsoft.ResourceHealth/availabilityStatuses/current", "state": s} for vm, s in self.states.items()]


THREE, PLAIN = f"{SET}/virtualMachines/3", f"{NODE_RG}/virtualMachines/aks-sys-0"
FAILED_THEN_FINE = [health("2026-11-20T00:00:00Z", "Redeploying due to host failure", state="Unavailable"),
                    health("2026-11-20T00:20:00Z", "Available", cause="Unknown", state="Available")]


def vm_states(states, events=FAILED_THEN_FINE, now=datetime(2026, 11, 29, tzinfo=timezone.utc)):
    client = HealthNow({SET: [on(THREE, e, i) for i, e in enumerate(events)], PLAIN: events})
    client.states = states
    nodes = aks.host_events(client, CLUSTER, now=now)["nodes"]
    return client, [(nodes[n]["health"], nodes[n]["recovered"]) for n in ("aks-user-1-vmss000003", "aks-sys-0")]


def test_a_vm_azure_says_is_healthy_now_has_recovered_and_its_events_stay():
    client, found = vm_states({THREE: "Available", PLAIN: "Degraded"})
    assert found == [("Available", True), ("Degraded", False)]  # its state now wins over what the last event said
    assert f"{SET}/virtualMachines/".lower() in client.asked and THREE.lower() not in client.asked  # one prefix a set


def test_without_the_state_now_the_latest_event_decides():
    assert vm_states(None)[1] == [("Available", True)] * 2 and vm_states({})[1] == [("Available", True)] * 2
    assert vm_states({}, FAILED_THEN_FINE[:1])[1] == [("Unavailable", False)] * 2  # Azure never said it's fine: still open


def test_a_move_still_to_come_isnt_over_even_if_the_vm_is_healthy():
    dated = [health("2026-11-28T00:00:00Z", "Degraded performance detected", details=DEGRADED)]
    assert vm_states({THREE: "Available", PLAIN: "Available"}, dated)[1] == [("Available", False)] * 2
    after = datetime(2026, 12, 2, tzinfo=timezone.utc)
    assert vm_states({THREE: "Available", PLAIN: "Available"}, dated, after)[1] == [("Available", True)] * 2
