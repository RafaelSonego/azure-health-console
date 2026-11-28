"""A workload's YAML tab: the workload and what decides how it runs, each as `kubectl get -o yaml` shows it (env and
ConfigMap values hidden), the pod template's changes between the revisions Kubernetes keeps, and the Services in front
of it with the pods behind each. Read only when the tab opens."""
import copy
import difflib
from concurrent.futures import ThreadPoolExecutor

from ..yamlio import dump
from . import aks, aks_checks, kube
from .dependencies import _references
from .kube_yaml import HIDDEN, hide_annotations, hide_arguments, yaml_of
from .workload_detail import read_lists

CHANGED = "‹hidden: changed›"
MAX_DIFF_LINES = 400
MAX_CONFIG_MAPS = 20
DEPLOYMENT_REVISION = "deployment.kubernetes.io/revision"
# Labels Kubernetes stamps on each revision's template: they always differ and say nothing about the change.
_STAMPS = ("pod-template-hash", "controller-revision-hash")


def _owned_by(obj, kind, name):
    return any(o.get("kind") == kind and o.get("name") == name for o in (obj.get("metadata") or {}).get("ownerReferences") or [])


def revisions(kind, name, replicasets, controller_revisions):
    """The pod templates Kubernetes keeps for this workload, oldest first: [{revision, created, template, running}]."""
    out = []
    if kind == "Deployment":
        for rs in replicasets:
            if _owned_by(rs, kind, name):
                meta = rs["metadata"]
                rev = (meta.get("annotations") or {}).get(DEPLOYMENT_REVISION)
                if rev and rev.isdigit():
                    out.append({"revision": int(rev), "created": meta.get("creationTimestamp"), "template": (rs.get("spec") or {}).get("template") or {},
                                "running": (rs.get("status") or {}).get("replicas") or 0, "from": f"ReplicaSet {meta.get('name')}"})
    else:
        for cr in controller_revisions:
            if _owned_by(cr, kind, name) and isinstance(cr.get("revision"), int):
                out.append({"revision": cr["revision"], "created": cr["metadata"].get("creationTimestamp"),
                            "template": ((cr.get("data") or {}).get("spec") or {}).get("template") or {}, "running": None,
                            "from": f"ControllerRevision {cr['metadata'].get('name')}"})
    return sorted(out, key=lambda r: r["revision"])


def _env_values(template):
    spec = template.get("spec") or {}
    return {(c.get("name"), e.get("name")): e["value"] for key in ("containers", "initContainers")
            for c in spec.get(key) or [] for e in c.get("env") or [] if "value" in e}


def template_text(template, changed=()):
    """One revision's pod template as YAML: stamps dropped, env values hidden, those in `changed` marked so."""
    t = copy.deepcopy(template)
    t.pop("$patch", None)
    meta = t.setdefault("metadata", {})
    meta.pop("creationTimestamp", None)
    for stamp in _STAMPS:
        (meta.get("labels") or {}).pop(stamp, None)
    if not meta.get("labels"):
        meta.pop("labels", None)
    if not meta:
        t.pop("metadata")
    hide_annotations(t.get("metadata"))
    spec = t.get("spec") or {}
    for key in ("containers", "initContainers"):
        for c in spec.get(key) or []:
            hide_arguments(c)
            for e in c.get("env") or []:
                if "value" in e:
                    e["value"] = CHANGED if (c.get("name"), e.get("name")) in changed else HIDDEN
    return dump(t)


def diff(older, newer):
    """{lines: [[op, text]], truncated} between two revisions' templates; op is " ", "+", "-" or "@" (a new hunk)."""
    before, after = _env_values(older["template"]), _env_values(newer["template"])
    changed = {k for k in before.keys() & after.keys() if before[k] != after[k]}
    lines = []
    # the older side keeps ‹hidden›, so a changed value shows as a changed line without either value
    for line in difflib.unified_diff(template_text(older["template"]).splitlines(),
                                     template_text(newer["template"], changed).splitlines(), lineterm="", n=3):
        if line.startswith(("---", "+++")):
            continue
        lines.append(["@" if line.startswith("@@") else line[0], line[1:] if not line.startswith("@@") else ""])
    return {"lines": lines[:MAX_DIFF_LINES], "truncated": len(lines) > MAX_DIFF_LINES}


def history(kind, name, replicasets, controller_revisions):
    """The current revision against each older one kept: {current, kept: [{revision, created, running, from, diff}]}."""
    revs = revisions(kind, name, replicasets, controller_revisions)
    if not revs:
        return {"current": None, "kept": []}
    current = revs[-1]
    return {"current": {k: current[k] for k in ("revision", "created", "running", "from")},
            "kept": [{**{k: r[k] for k in ("revision", "created", "running", "from")}, "diff": diff(r, current)} for r in reversed(revs[:-1])]}


def endpoints(services, slices):
    """Each Service's ports and the pods behind it, ready or not, from its EndpointSlices."""
    out = []
    for svc in services:
        name, spec = svc["metadata"]["name"], svc.get("spec") or {}
        pods = []
        for sl in slices:
            if ((sl.get("metadata") or {}).get("labels") or {}).get("kubernetes.io/service-name") != name:
                continue
            for ep in sl.get("endpoints") or []:
                cond = ep.get("conditions") or {}
                pods.append({"pod": (ep.get("targetRef") or {}).get("name") or ", ".join(ep.get("addresses") or []),
                             "ready": cond.get("ready") is not False, "terminating": bool(cond.get("terminating")),
                             "node": ep.get("nodeName") or ""})
        out.append({"service": name, "type": spec.get("type") or "ClusterIP", "cluster_ip": spec.get("clusterIP") or "",
                    "ports": [f"{p.get('port')}→{p.get('targetPort', p.get('port'))}/{p.get('protocol', 'TCP')}" for p in spec.get("ports") or []],
                    "pods": sorted(pods, key=lambda p: (p["ready"], p["pod"]))})
    return out


def _container_defaults(limit_ranges):
    """What a LimitRange gives a container that sets no request or limit, in words: the reason a limit can appear."""
    facts = []
    for lr in limit_ranges:
        for item in (lr.get("spec") or {}).get("limits") or []:
            if item.get("type") != "Container":
                continue
            for field, label in (("defaultRequest", "request"), ("default", "limit")):
                for res, value in (item.get(field) or {}).items():
                    facts.append(f"{lr['metadata']['name']}: a container without a {res} {label} gets {value}")
    return facts


def read(client, cluster_id, namespace, kind, name, kube_settings=None):
    k, why = aks._connect(client, cluster_id, kube_settings)
    if k is None:
        return {"available": False, "reason": why}
    try:
        obj = k.get(f"/apis/apps/v1/namespaces/{namespace}/{kind.lower()}s/{name}")
    except kube.KubeUnavailable as error:
        return {"available": False, "reason": str(error)}
    if obj is None:
        return {"available": False, "reason": f"There's no {kind} {name} in {namespace} now."}
    ns = f"/api/v1/namespaces/{namespace}"
    lists = {"hpas": (f"/apis/autoscaling/v2/namespaces/{namespace}/horizontalpodautoscalers", None),
             "pdbs": (f"/apis/policy/v1/namespaces/{namespace}/poddisruptionbudgets", None),
             "services": (f"{ns}/services", None),
             "endpointslices": (f"/apis/discovery.k8s.io/v1/namespaces/{namespace}/endpointslices", None),
             "networkpolicies": (f"/apis/networking.k8s.io/v1/namespaces/{namespace}/networkpolicies", None),
             "limitranges": (f"{ns}/limitranges", None), "resourcequotas": (f"{ns}/resourcequotas", None)}
    if kind == "Deployment":
        lists["replicasets"] = (f"/apis/apps/v1/namespaces/{namespace}/replicasets", None)
    else:
        lists["controllerrevisions"] = (f"/apis/apps/v1/namespaces/{namespace}/controllerrevisions", None)
    data, failed = read_lists(k, lists)

    template = (obj.get("spec") or {}).get("template") or {}
    pod_spec, labels = template.get("spec") or {}, (template.get("metadata") or {}).get("labels") or {}
    _values, maps, secrets = _references(pod_spec)
    account = pod_spec.get("serviceAccountName") or "default"

    def get(path):
        try:
            return k.get(path), None
        except kube.KubeUnavailable as error:
            return None, str(error).splitlines()[0][:200]

    names = sorted(maps)[:MAX_CONFIG_MAPS]
    with ThreadPoolExecutor(max_workers=6) as pool:
        got = list(pool.map(get, [f"{ns}/serviceaccounts/{account}"] + [f"{ns}/configmaps/{m}" for m in names]))
    (sa, sa_error), config = got[0], dict(zip(names, got[1:]))

    hpa = aks_checks.index_hpas(data["hpas"]).get((namespace, kind, name))
    selects = lambda sel: sel is not None and aks_checks.selector_matches(sel, labels)  # noqa: E731
    pdbs = [p for p in data["pdbs"] if selects((p.get("spec") or {}).get("selector"))]
    services = [s for s in data["services"] if (s.get("spec") or {}).get("selector")
                and all(labels.get(key) == v for key, v in s["spec"]["selector"].items())]
    policies = [p for p in data["networkpolicies"] if selects((p.get("spec") or {}).get("podSelector", {}))]

    def item(group, obj_, kind_, note=""):
        if obj_ and not (obj_.get("metadata") or {}).get("namespace"):  # a list's items may leave it out
            obj_ = {**obj_, "metadata": {**(obj_.get("metadata") or {}), "namespace": namespace}}
        y = yaml_of(obj_, kind_)
        return {**y, "group": group, "note": note} if y else None

    objects = [item("workload", obj, kind), item("workload", hpa, "HorizontalPodAutoscaler"),
               *[item("workload", p, "PodDisruptionBudget") for p in pdbs],
               *[item("config", cm, "ConfigMap") for m, (cm, _e) in config.items() if cm],
               item("config", sa, "ServiceAccount"),
               *[item("traffic", s, "Service") for s in services],
               *[item("traffic", p, "NetworkPolicy", "selects this workload's pods") for p in policies],
               *[item("namespace", lr, "LimitRange", "applies to every pod in the namespace") for lr in data["limitranges"]],
               *[item("namespace", q, "ResourceQuota", "applies to the whole namespace") for q in data["resourcequotas"]]]
    missing = {**{f"ConfigMap {m}": (e or "not found") for m, (cm, e) in config.items() if not cm},
               **({f"ServiceAccount {account}": sa_error or "not found"} if not sa else {}),
               **({f"ConfigMaps past the first {MAX_CONFIG_MAPS}": ", ".join(sorted(maps)[MAX_CONFIG_MAPS:])} if len(maps) > MAX_CONFIG_MAPS else {})}
    return {"available": True, "source": k.source, "objects": [o for o in objects if o],
            "history": history(kind, name, data.get("replicasets", []), data.get("controllerrevisions", [])),
            "services": endpoints(services, data["endpointslices"]), "secrets": secrets, "service_account": account,
            "container_defaults": _container_defaults(data["limitranges"]),
            "unreadable": {**failed, **missing}}
