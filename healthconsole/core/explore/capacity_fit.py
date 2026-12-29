"""Capacity planning's form: what a new workload, or a change to one, would need on this cluster. Its pods are placed
node by node on copies of the nodes' free room, each on the node with the most room left (as the scheduler spreads
them); what's left over is counted in new nodes, against the autoscaler, the vCPU quota, the subnet's IPs and the
namespace's quota. Arithmetic shown, no yes or no; what isn't modelled is said once (`NOT_MODELLED`)."""
import math
import re
from collections import defaultdict

from .. import readiness, yamlio
from ..prices import HOURS_A_MONTH
from .aks_checks import containers_of, fcpu, fmem, parse_cpu, parse_mem
from .capacity_advice import KINDS, workload
from .capacity_plan import fits_on, node_shape, pod_totals

MAX_REPLICAS = 1000
MAX_CONTAINERS = 20
MAX_YAML_CHARS = 200_000
CPU = re.compile(r"^\d+(\.\d+)?m?$")
MEMORY = re.compile(r"^\d+(\.\d+)?(Ki|Mi|Gi|Ti|k|M|G|T)?$")
NAME = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
SURGE = re.compile(r"^\d{1,4}%?$")
NOT_MODELLED = ("taints and tolerations beyond the pool you pick", "node and pod affinity", "spreading across zones",
                "PodDisruptionBudgets", "pods other workloads add or remove meanwhile")


# ------------------------------------------------------------------ the form's values

def _quantity(value, pattern, parse, what):
    value = str(value or "").strip()
    if not value:
        return 0.0
    if not pattern.match(value):
        raise ValueError(f"{what} '{value}' isn't a Kubernetes quantity (e.g. {'500m or 2' if parse is parse_cpu else '512Mi or 2Gi'}).")
    return parse(value)


def _count(value, what, low=0):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a whole number.") from None
    if not low <= number <= MAX_REPLICAS:
        raise ValueError(f"{what} must be between {low} and {MAX_REPLICAS}.")
    return number


def parse_inputs(raw):
    """The form's JSON checked and in numbers; ValueError says which field is wrong."""
    raw = raw or {}
    namespace = str(raw.get("namespace") or "").strip()
    if namespace and not NAME.match(namespace):
        raise ValueError(f"Namespace '{namespace}' isn't a Kubernetes name.")
    containers = raw.get("containers") or []
    if not containers or len(containers) > MAX_CONTAINERS:
        raise ValueError(f"Give between 1 and {MAX_CONTAINERS} containers.")
    rows = [{"name": str(c.get("name") or f"container-{i + 1}")[:63],
             "cpu_request": _quantity(c.get("cpu_request"), CPU, parse_cpu, "CPU request"),
             "cpu_limit": _quantity(c.get("cpu_limit"), CPU, parse_cpu, "CPU limit"),
             "memory_request": _quantity(c.get("memory_request"), MEMORY, parse_mem, "Memory request"),
             "memory_limit": _quantity(c.get("memory_limit"), MEMORY, parse_mem, "Memory limit")} for i, c in enumerate(containers)]
    for r in rows:
        for res in ("cpu", "memory"):
            if r[f"{res}_limit"] and r[f"{res}_request"] > r[f"{res}_limit"]:
                raise ValueError(f"{r['name']}: the {res} request is above its limit, which Kubernetes refuses.")
    rep = raw.get("replicas") or {}
    if rep.get("mode") == "hpa":
        low, high = _count(rep.get("min"), "HPA minimum", 1), _count(rep.get("max"), "HPA maximum", 1)
        if low > high:
            raise ValueError("The HPA minimum is above its maximum.")
        replicas = {"mode": "hpa", "min": low, "max": high, "target_cpu": _target(rep.get("target_cpu"))}
    else:
        replicas = {"mode": "fixed", "count": _count(rep.get("count", 1), "Replicas")}
    rollout = raw.get("rollout") or {}
    for key in ("max_surge", "max_unavailable"):
        if not SURGE.match(str(rollout.get(key, "25%"))):
            raise ValueError("Max surge and max unavailable are a number or a percentage, e.g. 1 or 25%.")
    busy = raw.get("busy")
    busy = _count(busy, "Pods at the busy hour", 1) if busy not in (None, "") else None
    current = raw.get("workload") or None
    if current and (current.get("kind") not in KINDS or not NAME.match(str(current.get("name") or ""))):
        raise ValueError("The workload to change isn't a Deployment or StatefulSet by name.")
    return {"namespace": namespace, "pool": str(raw.get("pool") or ""), "containers": rows, "replicas": replicas,
            "rollout": {k: str(rollout.get(k, "25%")) for k in ("max_surge", "max_unavailable")}, "workload": current,
            "sidecars": raw.get("sidecars", True) is not False, "double": bool(raw.get("double")), "busy": busy}


def _target(value):
    if value in (None, ""):
        return None
    number = _count(value, "The HPA's CPU target", 1)
    if number > 100:
        raise ValueError("The HPA's CPU target is a percent of the request, from 1 to 100.")
    return number


# ------------------------------------------------------------------ placing pods

def place(nodes, cpu, mem, count):
    """`count` pods of one size onto copies of `nodes`' free room, each on the node with the most room left:
    ({node: pods placed}, pods left over)."""
    free = [[n["name"], n["free_cpu"], n["free_mem"], n["free_pods"], n["alloc_cpu"] or 1, n["alloc_mem"] or 1] for n in nodes]
    placed = defaultdict(int)
    for i in range(count):
        best = max((f for f in free if f[1] >= cpu and f[2] >= mem and f[3] >= 1),
                   key=lambda f: min(f[1] / f[4], f[2] / f[5]), default=None)
        if best is None:
            return dict(placed), count - i
        best[1], best[2], best[3] = best[1] - cpu, best[2] - mem, best[3] - 1
        placed[best[0]] += 1
    return dict(placed), 0


def rollout_pods(rollout, replicas):
    """(extra pods, pods down) at most in a rolling update, as Kubernetes rounds a percentage: surge up, unavailable
    down, and one pod down when both come to 0 without both being set to 0."""
    def pods(value, rounded):
        return rounded(replicas * int(value[:-1]) / 100) if value.endswith("%") else int(value)
    values = [str(rollout[key]) for key in ("max_surge", "max_unavailable")]
    surge, down = pods(values[0], math.ceil), pods(values[1], math.floor)
    return surge, 1 if not surge and not down and any(int(v.rstrip("%")) for v in values) else down


def qos(rows):
    set_any = any(r[k] for r in rows for k in ("cpu_request", "memory_request", "cpu_limit", "memory_limit"))
    if not set_any:
        return "BestEffort", "nothing requested or limited: the first pods evicted when a node runs short"
    exact = all(r["cpu_limit"] and r["memory_limit"] and r["cpu_request"] in (0, r["cpu_limit"])
                and r["memory_request"] in (0, r["memory_limit"]) for r in rows)
    if exact:
        return "Guaranteed", "requests equal limits: evicted last, never above what it reserved"
    return "Burstable", "can use more than it requests up to its limits; evicted after BestEffort pods"


# ------------------------------------------------------------------ the plan

def _targets(model, spec):
    """(pool name, its schedulable nodes with the changed workload's own pods taken off, its Azure record)."""
    pools = {n["pool"] for n in model["nodes"]}
    pool = spec["pool"] if spec["pool"] in pools or spec["pool"] in model["pool_rows"] else ""
    if not pool:
        user = sorted(p for p, r in model["pool_rows"].items() if (r.get("mode") or "").lower() == "user")
        pool = user[0] if user else (sorted(pools)[0] if pools else "")
    nodes = []
    for n in model["nodes"]:
        if n["pool"] != pool or not n["schedulable"]:
            continue
        mine = [p for p in n["pods"] if spec["workload"] and (p["namespace"], p["kind"], p["workload"])
                == (spec["workload"]["namespace"], spec["workload"]["kind"], spec["workload"]["name"])]
        nodes.append({**n, "free_cpu": n["free_cpu"] + sum(p["cpu_request"] for p in mine),
                      "free_mem": n["free_mem"] + sum(p["memory_request"] for p in mine), "free_pods": n["free_pods"] + len(mine)})
    return pool, nodes, model["pool_rows"].get(pool) or {}


def plan(model, spec):
    """What the workload in `spec` (from `parse_inputs`) would need: its pod, each replica count placed, what runs out
    first, its rollout, and the YAML for it."""
    pool, nodes, row = _targets(model, spec)
    sidecars = model["sidecars"].get(spec["namespace"], []) if spec["sidecars"] else []
    listed = {c["name"] for c in spec["containers"]}
    rows = spec["containers"] + [s for s in sidecars if s["name"] not in listed]
    pod = pod_totals(rows)
    shape = node_shape(model, row.get("vmSize") or (nodes[0]["vm_size"] if nodes else ""), row.get("maxPods"), pool)
    per_new = fits_on(shape["free_cpu"], shape["free_mem"], shape["free_pods"], pod["cpu_request"], pod["memory_request"]) if shape else 0
    can_add = max((row.get("maxCount") or 0) - (row.get("nodes") or len(nodes)), 0) if row.get("autoscale") else 0
    counts = _counts(model, spec)
    scenarios = [_scenario(label, count, nodes, pod, per_new, can_add) for label, count in counts]
    worst = max((s["new_nodes"] for s in scenarios if s["new_nodes"] is not None), default=0)
    level, why = qos(rows)
    return {"pool": pool, "pod": pod, "containers": rows, "sidecars": [s["name"] for s in sidecars if s["name"] not in listed],
            "qos": {"class": level, "means": why}, "node_shape": shape, "per_new_node": per_new, "can_add": can_add,
            "autoscale": bool(row.get("autoscale")), "scenarios": scenarios,
            "limits": _limits(model, spec, row, pod, counts, worst), "rollout": _rollout(spec, nodes, pod, per_new, counts),
            "overcommit": _overcommit(nodes, pod, counts), "cost": _cost(model, row, worst), "yaml": yaml_snippet(spec),
            "not_modelled": list(NOT_MODELLED), "notes": [] if shape else ["The pool's node size couldn't be read, so new nodes weren't counted."]}


def _counts(model, spec):
    rep = spec["replicas"]
    counts = [("Replicas", rep["count"])] if rep["mode"] == "fixed" else [("At its minimum", rep["min"]), ("At its maximum", rep["max"])]
    if spec["double"] and spec["workload"]:
        w = workload(model, spec["workload"]["namespace"], spec["workload"]["kind"], spec["workload"]["name"])
        running = ((w or {}).get("hpa") or {}).get("current") or (w or {}).get("replicas") or 0
        if running:
            counts.append((f"Twice today's {running}", min(running * 2, MAX_REPLICAS)))
    if spec.get("busy"):
        counts.append(("At the busy hour", spec["busy"]))
    return counts


def _scenario(label, count, nodes, pod, per_new, can_add):
    placed, left = place(nodes, pod["cpu_request"], pod["memory_request"], count)
    new_nodes = math.ceil(left / per_new) if left and per_new else (0 if not left else None)
    return {"label": label, "replicas": count, "placed": placed, "left": left, "new_nodes": new_nodes,
            "within_autoscaler": new_nodes is not None and new_nodes <= can_add}


def _limits(model, spec, row, pod, counts, new_nodes):
    """What else runs out first: vCPU quota, the subnet's IPs, the pods a node takes, the namespace's quota."""
    out = []
    size = model["sizes"].get((row.get("vmSize") or "").lower())
    usage = model["usages"].get("lowprioritycores" if row.get("priority") == "Spot" else (size.family.lower() if size else ""))
    if size and usage and new_nodes:
        free = int(usage.get("limit") or 0) - int(usage.get("currentValue") or 0)
        out.append({"what": "vCPU quota", "need": new_nodes * size.vcpus, "free": free,
                    "detail": f"{new_nodes} node(s) × {size.vcpus} vCPUs of {(usage.get('name') or {}).get('localizedValue') or size.family}"})
    subnet = model["subnets"].get(row.get("subnetId") or "")
    if row and subnet and subnet.get("used") is not None and new_nodes:
        node_ips, _pod_ips = readiness.ips_per_node(row)
        out.append({"what": "Subnet IPs", "need": new_nodes * node_ips, "free": subnet["usable"] - subnet["used"],
                    "detail": f"{new_nodes} node(s) × {node_ips} IPs in {subnet['name']}"})
    top = max(c for _, c in counts)
    out += _namespace_quota(model, spec["namespace"], pod, top)
    return out


def _namespace_quota(model, namespace, pod, replicas):
    rows = []
    for q in model["quotas"]:
        if q["metadata"].get("namespace") != namespace:
            continue
        hard, used = (q.get("status") or {}).get("hard") or {}, (q.get("status") or {}).get("used") or {}
        for key, per_pod, parse, fmt in (("requests.cpu", pod["cpu_request"], parse_cpu, fcpu), ("cpu", pod["cpu_request"], parse_cpu, fcpu),
                                         ("requests.memory", pod["memory_request"], parse_mem, fmem),
                                         ("memory", pod["memory_request"], parse_mem, fmem),
                                         ("limits.cpu", pod["cpu_limit"], parse_cpu, fcpu), ("limits.memory", pod["memory_limit"], parse_mem, fmem),
                                         ("pods", 1, lambda v: float(v), lambda v: f"{v:.0f}")):
            if key in hard:
                free = parse(hard[key]) - parse(used.get(key) or "0")
                rows.append({"what": f"Quota {q['metadata']['name']}: {key}", "need": round(per_pod * replicas, 1), "free": round(free, 1),
                             "detail": f"{replicas} pod(s) × {fmt(per_pod)}; {fmt(free)} left of {hard[key]}"})
    return rows


def _rollout(spec, nodes, pod, per_new, counts):
    """A rolling update runs new pods beside the old: the surge on top of the running replicas."""
    running = counts[0][1]
    surge, unavailable = rollout_pods(spec["rollout"], running)
    if surge == 0:
        return {"surge": 0, "unavailable": unavailable, "text": f"No surge: it replaces up to {unavailable} pod(s) at a time, so needs no extra room."}
    _placed, left = place(nodes, pod["cpu_request"], pod["memory_request"], running + surge)
    extra = math.ceil(left / per_new) if left and per_new else 0
    text = (f"Up to {surge} new pod(s) run beside {running} old ones. "
            + (f"That's {left} pod(s) more than the nodes now hold: {extra} more node(s) during the rollout"
               + (", or it waits for them." if unavailable == 0 else f", or it replaces {unavailable} at a time.") if left
               else "The nodes now have room for them."))
    return {"surge": surge, "unavailable": unavailable, "left": left, "extra_nodes": extra, "text": text}


def _overcommit(nodes, pod, counts):
    alloc_cpu, alloc_mem = sum(n["alloc_cpu"] for n in nodes), sum(n["alloc_mem"] for n in nodes)
    top = max(c for _, c in counts)
    lim_cpu = sum(n["lim_cpu"] for n in nodes) + pod["cpu_limit"] * top
    lim_mem = sum(n["lim_mem"] for n in nodes) + pod["memory_limit"] * top
    return {"cpu_pct": round(100 * lim_cpu / alloc_cpu) if alloc_cpu else None,
            "memory_pct": round(100 * lim_mem / alloc_mem) if alloc_mem else None}


def _cost(model, row, new_nodes):
    price = model["prices"].get(row.get("vmSize") or "") or {}
    if not new_nodes or "hourly" not in price:
        return {"error": price.get("error")} if price.get("error") and new_nodes else None
    return {"nodes": new_nodes, "hourly": price["hourly"], "currency": price["currency"],
            "monthly": round(new_nodes * price["hourly"] * HOURS_A_MONTH, 2), "vm_size": row.get("vmSize")}


# ------------------------------------------------------------------ YAML in and out

def _quantities(row):
    req = {k: v for k, v in (("cpu", fcpu(row["cpu_request"]) if row["cpu_request"] else None),
                             ("memory", fmem(row["memory_request"]) if row["memory_request"] else None)) if v}
    lim = {k: v for k, v in (("cpu", fcpu(row["cpu_limit"]) if row["cpu_limit"] else None),
                             ("memory", fmem(row["memory_limit"]) if row["memory_limit"] else None)) if v}
    return {**({"requests": req} if req else {}), **({"limits": lim} if lim else {})}


def _int_or_pct(value):
    return int(value) if value.isdigit() else value  # Kubernetes refuses "0" as a string here


def yaml_snippet(spec):
    """The parts of a Deployment and HPA these values decide, to copy into your own manifests; the console applies
    nothing."""
    rep = spec["replicas"]
    deployment = {"spec": {**({"replicas": rep["count"]} if rep["mode"] == "fixed" else {}),
                           "strategy": {"rollingUpdate": {"maxSurge": _int_or_pct(spec["rollout"]["max_surge"]),
                                                          "maxUnavailable": _int_or_pct(spec["rollout"]["max_unavailable"])}},
                           "template": {"spec": {"containers": [{"name": c["name"], "resources": _quantities(c)}
                                                                for c in spec["containers"]]}}}}
    text = yamlio.dump(deployment)
    if rep["mode"] == "hpa":
        target = {"type": "Utilization", "averageUtilization": rep["target_cpu"]}
        metrics = {"metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": target}}]} if rep.get("target_cpu") else {}
        text += "---\n" + yamlio.dump({"spec": {"minReplicas": rep["min"], "maxReplicas": rep["max"], **metrics}})
    return text


def _pasted_container(c):
    resources, out = c.get("resources") or {}, {"name": c.get("name") or ""}
    for block, suffix in (("requests", "request"), ("limits", "limit")):
        for res, value in (resources.get(block) or {}).items():
            if res in ("cpu", "memory"):
                out[f"{res}_{suffix}"] = str(value)
    return out


def _pasted_target(hpa):
    for m in (hpa.get("spec") or {}).get("metrics") or []:
        resource = m.get("resource") or {}
        if m.get("type") == "Resource" and resource.get("name") == "cpu":
            return (resource.get("target") or {}).get("averageUtilization")
    return (hpa.get("spec") or {}).get("targetCPUUtilizationPercentage")  # autoscaling/v1


def from_yaml(text):
    """The form's values from pasted manifests: the first Deployment or StatefulSet, and an HPA aimed at it."""
    if len(text or "") > MAX_YAML_CHARS:
        raise ValueError(f"Paste at most {MAX_YAML_CHARS // 1000} KB of YAML.")
    try:
        docs = [d for d in yamlio.load_all(text or "") if isinstance(d, dict)]
    except Exception as error:  # ruamel raises several kinds; any of them means the paste isn't YAML
        raise ValueError(f"That isn't YAML the console can read: {str(error).splitlines()[0][:200]}") from None
    obj = next((d for d in docs if d.get("kind") in KINDS), None)
    if obj is None:
        raise ValueError("No Deployment or StatefulSet in what you pasted.")
    name, spec = (obj.get("metadata") or {}).get("name") or "", obj.get("spec") or {}
    pod_spec = ((spec.get("template") or {}).get("spec") or {})
    hpa = next((d for d in docs if d.get("kind") == "HorizontalPodAutoscaler"
                and ((d.get("spec") or {}).get("scaleTargetRef") or {}).get("name") in (name, None)), None)
    rolling = (spec.get("strategy") or {}).get("rollingUpdate") or {}
    replicas = ({"mode": "hpa", "min": (hpa["spec"].get("minReplicas") or 1), "max": hpa["spec"].get("maxReplicas") or 1,
                 "target_cpu": _pasted_target(hpa)} if hpa else {"mode": "fixed", "count": spec.get("replicas", 1)})
    selector = pod_spec.get("nodeSelector") or {}
    return {"namespace": (obj.get("metadata") or {}).get("namespace") or "", "name": name,
            "pool": selector.get("kubernetes.azure.com/agentpool") or selector.get("agentpool") or "", "replicas": replicas,
            "containers": [_pasted_container(c) for c in containers_of(pod_spec)],
            "rollout": {"max_surge": str(rolling.get("maxSurge", "25%")), "max_unavailable": str(rolling.get("maxUnavailable", "25%"))}}
