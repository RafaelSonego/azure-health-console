"""Capacity planning's suggestions for whatever is in the form, new API or change: common Kubernetes practices, each
with why it matters and the value to try, worked from this cluster's nodes. Suggestions, never rules: the form keeps
what was typed, and nothing here colours a resource."""
from .aks_checks import fcpu, fmem
from .capacity_advice import round_mem
from .capacity_fit import surge_pods
from .capacity_plan import fits_on, node_shape

HPA_LOW, HPA_HIGH, HPA_AIM = 50, 85, 70
CPU_LIMIT_TIGHT = 1.5  # a CPU limit within 1.5× the request throttles at the first spike
MEMORY_LIMIT_LOOSE = 2.0
WASTE = 0.4  # a node left 40% empty by pods too big to share it


def check(model, spec, result):
    """[{key, title, why, changes}] for the form's values; changes are what *Apply* puts in the form (None: say only)."""
    return [*_requests(spec), *_memory_limits(spec), *_cpu_limits(spec), *_replicas(model, spec, result), *_hpa(spec),
            *_size(model, spec, result), *_rollout(spec), *_pdb(model, spec)]


def _item(key, title, why, changes=None):
    return {"key": key, "title": title, "why": why, "changes": changes}


def _requests(spec):
    out = []
    for c in spec["containers"]:
        missing = [what for what, field in (("CPU", "cpu_request"), ("memory", "memory_request")) if not c[field]]
        if missing:
            out.append(_item("requests", f"{c['name']}: set a {' and '.join(missing)} request",
                             "Without one, the scheduler places the pod as if it needed nothing, and it's among the first evicted "
                             "when a node runs short. *Size it like an existing API* starts from what a similar one really uses."))
    return out


def _memory_limits(spec):
    out = []
    for c in spec["containers"]:
        req, lim = c["memory_request"], c["memory_limit"]
        if req and not lim:
            out.append(_item("memory-limit", f"{c['name']}: memory limit = its request ({fmem(req)})",
                             "With no limit one pod can take a node's memory and get others killed. Many teams set the memory "
                             "limit equal to the request, so what a pod may use is what the node set aside for it.",
                             [_change(c, "memory_limit", req)]))
        elif req and lim and lim > req * MEMORY_LIMIT_LOOSE:
            out.append(_item("memory-limit", f"{c['name']}: memory request {fmem(req)} → {fmem(round_mem(lim / 1.25))}",
                             f"It may use {fmem(lim)} but reserves {fmem(req)}. When several pods use more than they reserve at "
                             "once, the node runs out and kills pods. Reserving closer to the limit avoids that.",
                             [_change(c, "memory_request", round_mem(lim / 1.25))]))
    return out


def _cpu_limits(spec):
    return [_item("cpu-limit", f"{c['name']}: no CPU limit (now {fcpu(c['cpu_limit'])})",
                  f"A CPU limit slows the pod down once it reaches it, even on an idle node; at {fcpu(c['cpu_limit'])} against a "
                  f"{fcpu(c['cpu_request'])} request the first spike hits it. Many teams leave CPU without a limit and size the request.",
                  [_change(c, "cpu_limit", None)])
            for c in spec["containers"] if c["cpu_limit"] and c["cpu_request"] and c["cpu_limit"] <= c["cpu_request"] * CPU_LIMIT_TIGHT]


def _zones(model, pool):
    return len({n["zone"] for n in model["nodes"] if n["pool"] == pool and n.get("zone")})


def _replicas(model, spec, result):
    rep = spec["replicas"]
    low = rep["count"] if rep["mode"] == "fixed" else rep["min"]
    zones = _zones(model, result["pool"])
    want = max(2, min(zones, 3))
    if low >= want:
        return []
    field = "count" if rep["mode"] == "fixed" else "min_replicas"
    spread = f" Its pool spans {zones} zones: {want} pods can keep one in each." if zones > 1 else ""
    return [_item("replicas", f"At least {want} pods ({'replicas' if field == 'count' else 'HPA minimum'} {low} → {want})",
                  f"With {low} pod a node upgrade, a crash or an eviction takes the API down.{spread}",
                  [{"field": field, "from": low, "to": want}])]


def _hpa(spec):
    rep, out = spec["replicas"], []
    if rep["mode"] != "hpa":
        return out
    target = rep.get("target_cpu")
    if not target:
        out.append(_item("hpa-target", f"Give the HPA a CPU target ({HPA_AIM}%)",
                         "The form can't work out pods at the busy hour without one. 60–75% leaves each pod room for a spike "
                         "while new pods start.", [{"field": "target_cpu", "from": None, "to": HPA_AIM}]))
    elif target < HPA_LOW or target > HPA_HIGH:
        why = ("most of what each pod reserves stays unused" if target < HPA_LOW
               else "pods are nearly full before more start, and new pods take time to be ready")
        out.append(_item("hpa-target", f"HPA CPU target {target}% → {HPA_AIM}%", f"At {target}% {why}.",
                         [{"field": "target_cpu", "from": target, "to": HPA_AIM}]))
    if rep["max"] < max(rep["min"] * 1.5, rep["min"] + 2):
        top = max(rep["min"] * 2, rep["min"] + 2)
        out.append(_item("hpa-range", f"HPA maximum {rep['max']} → {top}",
                         f"From {rep['min']} to {rep['max']} pods leaves little room to scale before it's at its maximum.",
                         [{"field": "max_replicas", "from": rep["max"], "to": top}]))
    return out


def _size(model, spec, result):
    pod, shape, per = result["pod"], result["node_shape"], result["per_new_node"]
    if not shape:
        return []
    if per == 0:
        fits = [name for name, row in model["pool_rows"].items() if (s := node_shape(model, row.get("vmSize"), row.get("maxPods"), name))
                and fits_on(s["free_cpu"], s["free_mem"], s["free_pods"], pod["cpu_request"], pod["memory_request"])]
        return [_item("too-big", "One pod is bigger than an empty node of this pool",
                      f"It requests {fcpu(pod['cpu_request'])} CPU and {fmem(pod['memory_request'])}; a node of {result['pool']} has "
                      f"{fcpu(shape['free_cpu'])} and {fmem(shape['free_mem'])} for pods. "
                      + (f"It fits on {', '.join(sorted(fits))}." if fits else "No pool here has nodes that big."),
                      [{"field": "pool", "from": result["pool"], "to": sorted(fits)[0]}] if fits else None)]
    filled = max(per * pod["cpu_request"] / shape["free_cpu"], per * pod["memory_request"] / shape["free_mem"])
    if per <= 2 and 1 - filled > WASTE:
        return [_item("node-waste", f"A node holds only {per} of these pods, with {1 - filled:.0%} of it left empty",
                      f"Each pod takes {fcpu(pod['cpu_request'])} CPU and {fmem(pod['memory_request'])} of a node with "
                      f"{fcpu(shape['free_cpu'])} and {fmem(shape['free_mem'])} for pods. Smaller pods (and more of them), or a "
                      "pool of a size that fits them, waste less.")]
    return []


def _rollout(spec):
    rep, roll = spec["replicas"], spec["rollout"]
    pods = rep["count"] if rep["mode"] == "fixed" else rep["min"]
    surge, down = surge_pods(roll["max_surge"], pods), surge_pods(roll["max_unavailable"], pods)
    if surge == 0 and down == 0:
        return [_item("rollout", "Max surge 0 and max unavailable 0 can't roll out",
                      "Kubernetes refuses it: with no new pod beside the old and none allowed down, no pod can be replaced.",
                      [{"field": "max_surge", "from": roll["max_surge"], "to": "25%"}])]
    if pods >= 2 and down >= pods:
        return [_item("rollout", f"Max unavailable {roll['max_unavailable']} lets every pod go down at once",
                      f"With {pods} pods a rollout may stop them all before new ones are ready.",
                      [{"field": "max_unavailable", "from": roll["max_unavailable"], "to": "25%"}])]
    return []


def _pdb(model, spec):
    rep = spec["replicas"]
    if (rep["count"] if rep["mode"] == "fixed" else rep["max"]) < 2 or _has_pdb(model, spec):
        return []
    return [_item("pdb", "Add a PodDisruptionBudget (minAvailable: 1)",
                  "Node upgrades and the autoscaler removing a node drain pods; a PodDisruptionBudget keeps at least one "
                  "running while they do. It's a separate manifest beside the Deployment.")]


def _has_pdb(model, spec):
    who = spec.get("workload")
    if not who:
        return False
    data = model["data"]
    obj = next((o for o in data.get("deployments", []) + data.get("statefulsets", [])
                if o["metadata"]["namespace"] == who["namespace"] and o["metadata"]["name"] == who["name"]), None)
    labels = (((obj or {}).get("spec") or {}).get("template") or {}).get("metadata", {}).get("labels") or {}
    for p in data.get("pdbs") or []:
        wanted = ((p.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
        if p["metadata"].get("namespace") == who["namespace"] and wanted and all(labels.get(k) == v for k, v in wanted.items()):
            return True
    return False


def _change(c, field, to):
    return {"container": c["name"], "field": field, "from": c[field], "to": to}
