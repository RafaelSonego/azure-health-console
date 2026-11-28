from tests.conftest import SUB, FakeClient
from healthconsole.core.explore import kube, kube_yaml, workload_yaml as wy

AKS = f"/subscriptions/{SUB}/resourceGroups/shop/providers/Microsoft.ContainerService/managedClusters/shop-aks"
LABELS = {"app": "api"}


def template(image, password, tag="1"):
    return {"metadata": {"labels": {**LABELS, "pod-template-hash": f"hash{tag}"}, "creationTimestamp": None},
            "spec": {"serviceAccountName": "api-sa", "containers": [{"name": "api", "image": image, "env": [
                {"name": "PASSWORD", "value": password}, {"name": "LEVEL", "value": "info"},
                {"name": "REDIS", "valueFrom": {"configMapKeyRef": {"name": "app-config", "key": "redis"}}}]}]}}


def rs(name, revision, tpl, replicas):
    return {"metadata": {"name": name, "creationTimestamp": f"2026-11-2{revision}T10:00:00Z",
                         "annotations": {wy.DEPLOYMENT_REVISION: str(revision)},
                         "ownerReferences": [{"kind": "Deployment", "name": "api"}]},
            "spec": {"template": tpl}, "status": {"replicas": replicas}}


class Kube:
    source = "Kubernetes API"

    def __init__(self, kind="Deployment"):
        self.kind, self.paths = kind, []

    def get(self, path, params=None, raw=False):
        self.paths.append(path)
        if path.endswith(("/deployments/api", "/statefulsets/api")):
            return {"metadata": {"name": "api", "namespace": "shop"},
                    "spec": {"selector": {"matchLabels": LABELS}, "template": template("api:2", "s3cret-new", "2")}}
        if path.endswith("/configmaps/app-config"):
            return {"metadata": {"name": "app-config", "namespace": "shop"}, "data": {"redis": "redis-password-in-config"}}
        if path.endswith("/serviceaccounts/api-sa"):
            return {"metadata": {"name": "api-sa", "namespace": "shop",
                                 "annotations": {"azure.workload.identity/client-id": "0000"}}}
        return None

    def items(self, path, params=None):
        self.paths.append(path)
        lists = {
            "replicasets": [rs("api-old", 1, template("api:1", "s3cret-old", "1"), 0), rs("api-new", 2, template("api:2", "s3cret-new", "2"), 3),
                            rs("other", 7, template("x:1", "y"), 1) | {"metadata": {"name": "other", "annotations": {wy.DEPLOYMENT_REVISION: "7"},
                                                                                 "ownerReferences": [{"kind": "Deployment", "name": "web"}]}}],
            "controllerrevisions": [{"metadata": {"name": "api-r1", "ownerReferences": [{"kind": "StatefulSet", "name": "api"}]}, "revision": 1,
                                     "data": {"spec": {"template": template("api:1", "a")}}},
                                    {"metadata": {"name": "api-r2", "ownerReferences": [{"kind": "StatefulSet", "name": "api"}]}, "revision": 2,
                                     "data": {"spec": {"template": template("api:2", "a")}}}],
            "horizontalpodautoscalers": [], "limitranges": [{"metadata": {"name": "defaults"}, "spec": {"limits": [
                {"type": "Container", "default": {"memory": "512Mi"}, "defaultRequest": {"cpu": "100m"}}]}}],
            "poddisruptionbudgets": [{"metadata": {"name": "api-pdb"}, "spec": {"selector": {"matchLabels": LABELS}}},
                                     {"metadata": {"name": "web-pdb"}, "spec": {"selector": {"matchLabels": {"app": "web"}}}}],
            "services": [{"metadata": {"name": "api"}, "spec": {"selector": LABELS, "ports": [{"port": 80, "targetPort": 8080}]}},
                         {"metadata": {"name": "web"}, "spec": {"selector": {"app": "web"}}},
                         {"metadata": {"name": "headless-no-selector"}, "spec": {}}],
            "endpointslices": [{"metadata": {"labels": {"kubernetes.io/service-name": "api"}}, "endpoints": [
                {"targetRef": {"name": "api-1"}, "conditions": {"ready": True}, "nodeName": "n1"},
                {"targetRef": {"name": "api-2"}, "conditions": {"ready": False}, "nodeName": "n2"}]}],
            "networkpolicies": [{"metadata": {"name": "all-pods"}, "spec": {"podSelector": {}}},
                                {"metadata": {"name": "web-only"}, "spec": {"podSelector": {"matchLabels": {"app": "web"}}}}],
            "resourcequotas": []}
        return lists[path.rsplit("/", 1)[1]]


def run(monkeypatch, kind="Deployment"):
    fake = Kube(kind)
    monkeypatch.setattr(kube, "client_for", lambda *a, **k: fake)
    return wy.read(FakeClient(), AKS, "shop", kind, "api"), fake


def test_the_rollout_diff_shows_what_changed_and_never_an_env_value(monkeypatch):
    out, _ = run(monkeypatch)
    h = out["history"]
    assert h["current"]["revision"] == 2 and h["current"]["running"] == 3
    assert [r["revision"] for r in h["kept"]] == [1]  # another Deployment's ReplicaSet isn't this one's history
    lines = h["kept"][0]["diff"]["lines"]
    text = "\n".join(op + t for op, t in lines)
    assert any(op == "-" and "api:1" in t for op, t in lines)
    assert any(op == "+" and "api:2" in t for op, t in lines)
    assert any(op == "+" and wy.CHANGED in t for op, t in lines)  # PASSWORD changed: said, not shown
    assert not any("info" in t and op in "+-" for op, t in lines)  # LEVEL didn't change
    assert "s3cret" not in str(out) and "pod-template-hash" not in text and "hash1" not in text


def test_statefulsets_compare_their_controller_revisions(monkeypatch):
    out, fake = run(monkeypatch, "StatefulSet")
    assert [r["revision"] for r in out["history"]["kept"]] == [1] and out["history"]["current"]["from"] == "ControllerRevision api-r2"
    assert any(p.endswith("/controllerrevisions") for p in fake.paths) and not any(p.endswith("/replicasets") for p in fake.paths)


def test_related_objects_match_by_selector_and_configmap_values_stay_hidden(monkeypatch):
    out, fake = run(monkeypatch)
    names = [(o["kind"], o["name"]) for o in out["objects"]]
    assert ("PodDisruptionBudget", "api-pdb") in names and ("PodDisruptionBudget", "web-pdb") not in names
    assert ("Service", "api") in names and ("Service", "web") not in names and ("Service", "headless-no-selector") not in names
    assert ("NetworkPolicy", "all-pods") in names and ("NetworkPolicy", "web-only") not in names
    assert ("ConfigMap", "app-config") in names and ("ServiceAccount", "api-sa") in names and ("LimitRange", "defaults") in names
    cm = next(o for o in out["objects"] if o["kind"] == "ConfigMap")
    assert cm["hides"] and "redis-password-in-config" not in cm["yaml"] and kube_yaml.HIDDEN in cm["yaml"]
    assert out["services"][0]["ports"] == ["80→8080/TCP"]
    assert [(p["pod"], p["ready"]) for p in out["services"][0]["pods"]] == [("api-2", False), ("api-1", True)]  # not ready first
    assert out["container_defaults"] == ["defaults: a container without a cpu request gets 100m",
                                         "defaults: a container without a memory limit gets 512Mi"]
    assert all(any(p.match(path) for p in kube._ALLOWED) for path in fake.paths)  # every read is on the allow-list
    assert all(o["namespace"] == "shop" and " -n shop " in o["command"] for o in out["objects"])  # list items lack it


def test_show_values_reads_a_configmap_with_its_data(monkeypatch):
    fake = Kube()
    monkeypatch.setattr(kube, "client_for", lambda *a, **k: fake)
    shown = kube_yaml.read(FakeClient(), AKS, "shop", "ConfigMap", "app-config", values=True)
    assert "redis-password-in-config" in shown["yaml"]
    hidden = kube_yaml.read(FakeClient(), AKS, "shop", "ConfigMap", "app-config")
    assert "redis-password-in-config" not in hidden["yaml"]


def test_only_one_revision_has_nothing_to_compare():
    assert wy.history("Deployment", "api", [rs("api-new", 2, template("api:2", "x"), 3)], [])["kept"] == []
    assert wy.history("Deployment", "api", [], []) == {"current": None, "kept": []}


def test_secret_looking_arguments_and_annotations_are_hidden_and_jvm_flags_stay():
    pod = {"kind": "Pod", "metadata": {"name": "p", "annotations": {
               "team.example/api-token": "abc123", "team.example/note": "db password=hunter2 then retry",
               "kubectl.kubernetes.io/restartedAt": "2026-11-28T10:00:00Z"}},
           "spec": {"containers": [{"name": "c", "command": ["sh", "-c", "export DB_PASSWORD=hunter2 && run"],
                                    "args": ["-Xmx512m", "-Dspring.datasource.password=hunter2", "--token", "abc123",
                                             "--port", "8080", "--client-secret=s3"]}]}}
    out = kube_yaml.masked(pod)
    text = repr(out)
    assert "hunter2" not in text and "abc123" not in text and "s3" not in text
    args = out["spec"]["containers"][0]["args"]
    assert args[0] == "-Xmx512m" and args[2:6] == ["--token", kube_yaml.HIDDEN, "--port", "8080"]
    notes = out["metadata"]["annotations"]
    assert notes["team.example/api-token"] == kube_yaml.HIDDEN and notes["kubectl.kubernetes.io/restartedAt"].startswith("2026")
    assert pod["spec"]["containers"][0]["args"][1].endswith("hunter2")  # the original is left as read
    revision = wy.template_text({"metadata": {"annotations": {"x/secret": "v"}}, "spec": pod["spec"]})
    assert "hunter2" not in revision and "abc123" not in revision and "-Xmx512m" in revision
