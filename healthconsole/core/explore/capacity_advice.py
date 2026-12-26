"""Capacity planning's second section: the workloads the Workloads tab flags for scaling, CPU or memory, each with a
suggestion worked out from its own numbers (usage now, its requests and limits, the room on its pool), and the form's
values for it, so trying the change is one click. The checks themselves are Workloads': nothing new is judged here."""
import math
from collections import defaultdict

from . import aks_checks
from .aks_checks import containers_of, fcpu, fmem
from .capacity_plan import ATTENTION, LIVE, container_rows, fits_on, node_shape, pod_totals

KINDS = {"Deployment": "deployments", "StatefulSet": "statefulsets"}
LISTED = ("HIGH", "MEDIUM", "LOW")


def round_cpu(m):
    return max(10, math.ceil(m / 10) * 10)


def round_mem(mib):
    return max(16, math.ceil(mib / 16) * 16)


def _objs(data):
    return {"Deployment": data["deployments"], "StatefulSet": data["statefulsets"], "DaemonSet": data["daemonsets"],
            "CronJob": data["cronjobs"]}


def checks(model):
    """Workloads' own analysis of this read, with the pools' autoscaler ranges."""
    data, settings = model["data"], model.get("kube_settings") or {}
    profiles = {name: {"autoscale": bool(r.get("autoscale")), "max": r.get("maxCount"), "count": r.get("nodes"),
                       "vm_size": r.get("vmSize"), "mode": r.get("mode") or ""} for name, r in model["pool_rows"].items()}
    return aks_checks.analyze(_objs(data), data["pods"], data["replicasets"], data["jobs"], data["hpas"], data["pdbs"],
                              data["nodes"], data["pod_metrics"], data["node_metrics"],
                              cfg=aks_checks.Thresholds.from_settings(settings), profiles=profiles,
                              hpas_read=model.get("hpas_read", True))


def workload(model, namespace, kind, name):
    """One Deployment or StatefulSet as the form needs it: its containers, replicas and HPA, rollout, where its pods
    run, what one of its pods really requests (sidecars added at creation included) and its usage now. None if absent."""
    data = model["data"]
    obj = next((o for o in data.get(KINDS.get(kind, ""), []) if o["metadata"]["namespace"] == namespace
                and o["metadata"]["name"] == name), None)
    if obj is None:
        return None
    key = (namespace, kind, name)
    pods = [p for p in data["pods"] if model["pod_owner"].get((p["metadata"]["namespace"], p["metadata"]["name"])) == key
            and (p.get("status") or {}).get("phase") in LIVE]
    node_pool = {n["name"]: n["pool"] for n in model["nodes"]}
    usage = aks_checks.usage_by_container(data["pod_metrics"] or [], model["pod_owner"])
    rows = container_rows(containers_of(obj["spec"]["template"]["spec"]))
    for row in rows:
        values = usage.get(key + (row["name"],)) or []
        row["cpu_now"] = max((v[1] for v in values), default=None)
        row["memory_now"] = max((v[2] for v in values), default=None)
        row["cpu_total"] = sum(v[1] for v in values) if values else None  # every pod's use now, added up
    hpa = aks_checks.index_hpas(data["hpas"]).get(key)
    live = [pod_totals(container_rows(containers_of(p.get("spec") or {}))) for p in pods]
    rolling = ((obj["spec"].get("strategy") or {}).get("rollingUpdate") or {}) if kind == "Deployment" else {}
    return {"namespace": namespace, "kind": kind, "name": name, "containers": rows, "replicas": obj["spec"].get("replicas", 1),
            "hpa": _hpa(hpa) if hpa else None, "pools": sorted({node_pool[p["spec"]["nodeName"]] for p in pods
                                                                if p.get("spec", {}).get("nodeName") in node_pool}),
            "pod": max(live, key=lambda t: t["memory_request"]) if live else pod_totals(rows),
            "pending": sum(1 for p in pods if p["status"].get("phase") == "Pending"),
            "running": sum(1 for p in pods if p["status"].get("phase") == "Running"),
            "rollout": {"max_surge": str(rolling.get("maxSurge", "25%")), "max_unavailable": str(rolling.get("maxUnavailable", "25%"))}}


def _hpa(h):
    spec, status = h["spec"], h.get("status") or {}
    targets = {res: target for res, kind, target, _current in aks_checks.hpa_targets(h) if kind == "Utilization"}
    current = {res: cur for res, kind, _target, cur in aks_checks.hpa_targets(h) if kind == "Utilization"}
    return {"min": spec.get("minReplicas", 1), "max": spec["maxReplicas"], "current": status.get("currentReplicas"),
            "target_cpu": targets.get("cpu"), "target_memory": targets.get("memory"),
            "current_cpu": current.get("cpu"), "current_memory": current.get("memory")}


def prefill(w):
    """The form's values for this workload as it runs now."""
    h = w["hpa"]
    replicas = ({"mode": "hpa", "min": h["min"], "max": h["max"], "target_cpu": h["target_cpu"], "target_memory": h["target_memory"]}
                if h else {"mode": "fixed", "count": w["replicas"]})
    return {"namespace": w["namespace"], "pool": w["pools"][0] if len(w["pools"]) == 1 else "",
            "workload": {"namespace": w["namespace"], "kind": w["kind"], "name": w["name"]}, "replicas": replicas,
            "containers": [form_container(c) for c in w["containers"]], "rollout": w["rollout"]}


def form_container(c):
    """A container row as the form's text fields (500m, 512Mi); fields not set left out."""
    fields = ("cpu_request", "cpu_limit", "memory_request", "memory_limit")
    return {"name": c["name"], **{f: fcpu(c[f]) if f.startswith("cpu") else fmem(c[f]) for f in fields if c[f]}}


# ------------------------------------------------------------------ suggestions

def _change(container, field, old, new):
    return {"container": container, "field": field, "from": old, "to": new}


def memory_suggestions(c, headroom, near_limit, oom, when="now"):
    """A memory request below what it uses now, a limit it was killed at or is close to: the value with `headroom`."""
    out, now, req, lim = [], c["memory_now"], c["memory_request"], c["memory_limit"]
    if oom and lim:
        new = round_mem(max(lim, now or 0) * (1 + headroom))
        out.append({"title": f"{c['name']}: memory limit {fmem(lim)} → {fmem(new)}",
                    "text": f"Its pods were OOM-killed at the {fmem(lim)} limit. {fmem(new)} is that plus {headroom:.0%}; "
                            "Workloads → Memory & scaling has its 7-day peak to confirm.", "change": _change(c["name"], "memory_limit", lim, new)})
    elif now is not None and lim and now / lim > near_limit:
        new = round_mem(now * (1 + headroom) / near_limit)
        out.append({"title": f"{c['name']}: memory limit {fmem(lim)} → {fmem(new)}",
                    "text": f"It uses {fmem(now)} {when}, {now / lim:.0%} of the limit. At {fmem(new)} the same use would be "
                            f"under {near_limit:.0%} with {headroom:.0%} spare.", "change": _change(c["name"], "memory_limit", lim, new)})
    if now is not None and (not req or now > req):
        new = round_mem(now * (1 + headroom))
        out.append({"title": f"{c['name']}: memory request {fmem(req) if req else 'none'} → {fmem(new)}",
                    "text": f"It uses {fmem(now)} {when}{f', above its {fmem(req)} request' if req else ' with no request'}: pods above "
                            f"their request are evicted first when a node runs short. {fmem(new)} is its use {when} plus {headroom:.0%}.",
                    "change": _change(c["name"], "memory_request", req, new)})
    return out


def cpu_suggestions(c, headroom, cfg, hpa, when="now"):
    """A CPU request well above or below what it uses now, or a limit it's throttled at."""
    out, now, req, lim = [], c["cpu_now"], c["cpu_request"], c["cpu_limit"]
    if now is None:
        return out
    if lim and now / lim > cfg.cpu_near_limit:
        new = round_cpu(now * (1 + headroom) / cfg.cpu_near_limit)
        out.append({"title": f"{c['name']}: CPU limit {fcpu(lim)} → {fcpu(new)}",
                    "text": f"It uses {fcpu(now)} {when}, {now / lim:.0%} of the limit, so it's throttled. Or remove the CPU limit.",
                    "change": _change(c["name"], "cpu_limit", lim, new)})
    if not req or now / req > cfg.cpu_above_request or now / req < cfg.cpu_idle:
        new = round_cpu(now * (1 + headroom))
        if req and new >= req and now / req < cfg.cpu_idle:
            return out
        text = (f"It uses {fcpu(now)} {when} against a {fcpu(req)} request. " if req else f"It uses {fcpu(now)} {when} with no request. ")
        check = "; check a busy hour first (Workloads → Memory & scaling)." if when == "now" else "."
        text += f"{fcpu(new)} is its use {when} plus {headroom:.0%}{check}"
        if req and hpa and hpa.get("target_cpu") and hpa.get("current_cpu") is not None:
            text += (f" Its HPA aims at {hpa['target_cpu']}% of the request: the same load would read "
                     f"{round(hpa['current_cpu'] * req / new)}% instead of {hpa['current_cpu']}%, so it would run "
                     f"{'more' if new < req else 'fewer'} pods.")
        out.append({"title": f"{c['name']}: CPU request {fcpu(req) if req else 'none'} → {fcpu(new)}", "text": text,
                    "change": _change(c["name"], "cpu_request", req, new)})
    return out


def scale_suggestion(model, w):
    """At its HPA maximum: how many more of its pods fit on its pools now, and with the nodes the autoscaler can add."""
    pod, pools = w["pod"], w["pools"] or []
    nodes = [n for n in model["nodes"] if n["pool"] in pools and n["schedulable"]]
    now = sum(fits_on(n["free_cpu"], n["free_mem"], n["free_pods"], pod["cpu_request"], pod["memory_request"]) for n in nodes)
    more = 0
    for name in pools:
        row = model["pool_rows"].get(name) or {}
        add = max((row.get("maxCount") or 0) - (row.get("nodes") or 0), 0) if row.get("autoscale") else 0
        shape = node_shape(model, row.get("vmSize"), row.get("maxPods"), name)
        if shape and add:
            more += add * fits_on(shape["free_cpu"], shape["free_mem"], shape["free_pods"], pod["cpu_request"], pod["memory_request"])
    h = w["hpa"]
    text = (f"Each pod requests {fcpu(pod['cpu_request'])} CPU and {fmem(pod['memory_request'])}. The nodes of "
            f"{', '.join(pools) or 'its pool'} have room for {now} more now"
            + (f", and {more} more on the nodes the autoscaler can still add" if more else ", and the autoscaler can't add nodes")
            + f": its maximum could go from {h['max']} to about {h['max'] + now + more}.")
    return {"title": f"At its maximum of {h['max']} replicas: room for {now + more} more pods", "text": text,
            "change": {"field": "max_replicas", "from": h["max"], "to": h["max"] + now + more}}


def pending_suggestion(model, w):
    pod = w["pod"]
    best = max((n for n in model["nodes"] if n["schedulable"] and (not w["pools"] or n["pool"] in w["pools"])),
               key=lambda n: min(n["free_cpu"], n["free_mem"]), default=None)
    where = (f"the most free on one node is {fcpu(best['free_cpu'])} CPU and {fmem(best['free_mem'])} ({best['name']})"
             if best else "no node it could use is ready")
    return {"title": f"{w['pending']} pod(s) waiting for room", "text": f"Each needs {fcpu(pod['cpu_request'])} CPU and "
            f"{fmem(pod['memory_request'])}; {where}. The pod's events say which one is short (FailedScheduling).", "change": None}


def attention(model, headroom):
    """[{namespace, kind, name, findings, suggestions, prefill}] for every workload Workloads flags for scaling, CPU or
    memory, or with pods waiting for room; worst first."""
    analysis = checks(model)
    cfg = aks_checks.Thresholds.from_settings(model.get("kube_settings") or {})
    flagged = defaultdict(list)
    for f in analysis["findings"]:
        if f["category"] in ATTENTION and f["severity"] in LISTED and f.get("workload"):
            flagged[(f["namespace"], *f["workload"].split("/", 1))].append(f)
        for p in f.get("pods") or [] if f["category"] == "capacity" else []:  # Pending pods, named cluster-wide
            owner = model["pod_owner"].get((p["namespace"], p["pod"]))
            if owner and owner[1] in KINDS:
                flagged.setdefault(owner, [])
    rows = (review(model, key, found, headroom, cfg) for key, found in flagged.items())
    return sorted((r for r in rows if r), key=lambda r: (r["worst"], r["namespace"], r["name"]))


def review(model, key, found, headroom, cfg):
    """One workload's row: Workloads' findings for it, the suggestions and the form's values; None if it's gone."""
    ns, kind, name = key
    w = workload(model, ns, kind, name)
    if w is None:
        return None
    suggestions = ([pending_suggestion(model, w)] if w["pending"] else []) + _suggestions(model, w, found, headroom, cfg)
    return {"namespace": ns, "kind": kind, "name": name, "findings": [_finding_view(f) for f in found],
            "suggestions": suggestions, "prefill": prefill(w),
            "worst": min((aks_checks.SEVERITIES.index(f["severity"]) for f in found), default=0)}


def one(model, namespace, kind, name, headroom):
    """Any running Deployment or StatefulSet reviewed the same way, for the form's workload picker."""
    found = [f for f in checks(model)["findings"] if f["category"] in ATTENTION and f["severity"] in LISTED
             and f.get("namespace") == namespace and f.get("workload") == f"{kind}/{name}"]
    cfg = aks_checks.Thresholds.from_settings(model.get("kube_settings") or {})
    return review(model, (namespace, kind, name), found, headroom, cfg)


def _finding_view(f):
    return {"severity": f["severity"], "problem": f["problem"] + (f" ({f['container']})" if f.get("container") else ""),
            "action": f.get("action") or ""}


def _suggestions(model, w, found, headroom, cfg):
    out = []
    if w["hpa"] and any(f["category"] == "scaling" and f["severity"] == "HIGH" for f in found):
        out.append(scale_suggestion(model, w))
    oom = {f.get("container") for f in found if f.get("signal") == "oom"}
    for c in w["containers"]:
        out += memory_suggestions(c, headroom, cfg.memory_near_limit, c["name"] in oom)
        out += cpu_suggestions(c, headroom, cfg, w["hpa"])
    return out
