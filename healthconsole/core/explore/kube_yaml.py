"""A Kubernetes object as YAML, the way `kubectl get -o yaml` shows it (less managedFields). Pages get it with every env
value hidden; the values are read again, and sent, only when someone asks to see them (`read`, values=True)."""
import copy

from ..eventlog import SECRET_WORD, hide_secrets
from ..yamlio import dump
from . import aks, kube

HIDDEN = "‹hidden›"
LAST_APPLIED = "kubectl.kubernetes.io/last-applied-configuration"  # the applied spec again, env values included


def _pod_specs(obj):
    """The pod specs inside a pod, a workload or ReplicaSet (its template), a CronJob (its job's template) or a
    ControllerRevision (the template it keeps under data)."""
    spec = obj.get("spec") or (obj.get("data") or {}).get("spec") or {}
    if "containers" in spec:
        return [spec]
    template = spec.get("template") or ((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}
    return [template["spec"]] if template.get("spec") else []


def hide_annotations(meta):
    """In place: the last-applied annotation, an annotation whose key looks secret, and secret-looking key=value text."""
    annotations = (meta or {}).get("annotations") or {}
    for key, value in annotations.items():
        secret = key == LAST_APPLIED or SECRET_WORD.search(key.rsplit("/", 1)[-1])
        annotations[key] = HIDDEN if secret else hide_secrets(str(value), HIDDEN)


def hide_arguments(container):
    """In place: secret-looking values in command and args, `--password=x` and `--password x` alike."""
    for field in ("command", "args"):
        items = container.get(field)
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            item = str(item)
            flag = item.startswith("-") and "=" not in item and SECRET_WORD.search(item)
            if flag and i + 1 < len(items) and not str(items[i + 1]).startswith("-"):
                items[i + 1] = HIDDEN
            elif items[i] != HIDDEN:
                items[i] = hide_secrets(item, HIDDEN)


def masked(obj):
    """A copy with every env value, secret-looking argument and annotation (and the last-applied annotation, which repeats
    them) replaced by HIDDEN; references (secretKeyRef, configMapKeyRef, fieldRef) are names, so they stay."""
    out = copy.deepcopy(obj)
    hide_annotations(out.get("metadata"))
    for spec in _pod_specs(out):
        for key in ("containers", "initContainers", "ephemeralContainers"):
            for c in spec.get(key) or []:
                hide_arguments(c)
                for env in c.get("env") or []:
                    if "value" in env:
                        env["value"] = HIDDEN
    if out.get("kind") == "ConfigMap":  # its values are config people may have put secrets in: shown only on request
        for key in ("data", "binaryData"):
            if out.get(key):
                out[key] = {name: HIDDEN for name in out[key]}
    return out


KINDS = {  # kind: (apiVersion, how it's read: one GET, or a namespace list picked by name)
    "Pod": ("v1", "/api/v1/namespaces/{ns}/pods/{name}"),
    "Deployment": ("apps/v1", "/apis/apps/v1/namespaces/{ns}/deployments/{name}"),
    "StatefulSet": ("apps/v1", "/apis/apps/v1/namespaces/{ns}/statefulsets/{name}"),
    "DaemonSet": ("apps/v1", "/apis/apps/v1/namespaces/{ns}/daemonsets/{name}"),
    "HorizontalPodAutoscaler": ("autoscaling/v2", "list:/apis/autoscaling/v2/namespaces/{ns}/horizontalpodautoscalers"),
    "ReplicaSet": ("apps/v1", "list:/apis/apps/v1/namespaces/{ns}/replicasets"),
    "ControllerRevision": ("apps/v1", "list:/apis/apps/v1/namespaces/{ns}/controllerrevisions"),
    "PodDisruptionBudget": ("policy/v1", "list:/apis/policy/v1/namespaces/{ns}/poddisruptionbudgets"),
    "Service": ("v1", "list:/api/v1/namespaces/{ns}/services"),
    "ConfigMap": ("v1", "/api/v1/namespaces/{ns}/configmaps/{name}"),
    "ServiceAccount": ("v1", "/api/v1/namespaces/{ns}/serviceaccounts/{name}"),
    "LimitRange": ("v1", "list:/api/v1/namespaces/{ns}/limitranges"),
    "ResourceQuota": ("v1", "list:/api/v1/namespaces/{ns}/resourcequotas"),
    "NetworkPolicy": ("networking.k8s.io/v1", "list:/apis/networking.k8s.io/v1/namespaces/{ns}/networkpolicies"),
}
SHORT = {"Pod": "pod", "Deployment": "deployment", "StatefulSet": "statefulset", "DaemonSet": "daemonset", "HorizontalPodAutoscaler": "hpa",
         "ReplicaSet": "rs", "ControllerRevision": "controllerrevision", "PodDisruptionBudget": "pdb", "Service": "svc", "ConfigMap": "configmap",
         "ServiceAccount": "serviceaccount", "LimitRange": "limitrange", "ResourceQuota": "resourcequota", "NetworkPolicy": "networkpolicy"}


def _clean(obj, kind):
    clean = {**({"apiVersion": KINDS[kind][0]} if "apiVersion" not in obj else {}),
             **({"kind": kind} if "kind" not in obj else {}), **copy.deepcopy(obj)}
    (clean.get("metadata") or {}).pop("managedFields", None)
    return clean


def yaml_of(obj, kind):
    """{"yaml" (env values hidden), "hides" (whether any were), "command", "kind", "namespace", "name"}, or None."""
    if not obj:
        return None
    clean, meta = _clean(obj, kind), obj.get("metadata") or {}
    hidden = masked(clean)
    return {"yaml": dump(hidden), "hides": hidden != clean, "kind": kind, "namespace": meta.get("namespace", ""),
            "name": meta.get("name", ""), "command": f"kubectl get {SHORT[kind]} -n {meta.get('namespace', '')} {meta.get('name', '')} -o yaml"}


def read(client, cluster_id, namespace, kind, name, values=False, kube_settings=None):
    """The object read now, as `yaml_of` gives it, or with the env values as they are when `values`."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {list(KINDS)}")
    if not aks.NAMESPACE.match(namespace or "") or not aks.K8S_NAME.match(name or ""):
        raise ValueError("namespace and name must be Kubernetes names")
    k, why = aks._connect(client, cluster_id, kube_settings)
    if k is None:
        return {"available": False, "reason": why}
    path = KINDS[kind][1].format(ns=namespace, name=name)
    try:
        if path.startswith("list:"):
            obj = next((o for o in k.items(path[5:]) if o["metadata"]["name"] == name), None)
        else:
            obj = k.get(path)
    except kube.KubeUnavailable as error:
        return {"available": False, "reason": str(error)}
    if obj is None:
        return {"available": False, "reason": f"There's no {kind} {name} in {namespace} now."}
    out = yaml_of(obj, kind)
    if values:
        out["yaml"], out["values"] = dump(_clean(obj, kind)), True
    return {"available": True, **out}
