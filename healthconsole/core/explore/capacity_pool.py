"""Capacity planning's pool what-if and its export. What-if: today's pods on a pool packed onto nodes of another VM size
or another maximum (largest first, each into the first node with room), against the vCPU quota and the price.
Export: the form's answer as a document (Markdown or PDF through `tables`)."""
from datetime import datetime, timezone

from ..prices import HOURS_A_MONTH, vm_hourly
from . import capacity_advice, capacity_plan
from .aks_checks import fcpu, fmem
from .capacity_plan import allocatable_ratio, node_shape


def pack(pods, shape):
    """Nodes of `shape` needed for `pods` [(cpu, mem)], largest first into the first node with room; None when a
    pod is bigger than an empty node."""
    room = []
    order = sorted(pods, key=lambda p: max(p[0] / (shape["free_cpu"] or 1), p[1] / (shape["free_mem"] or 1)), reverse=True)
    for cpu, mem in order:
        if cpu > shape["free_cpu"] or mem > shape["free_mem"]:
            return None
        node = next((r for r in room if r[0] >= cpu and r[1] >= mem and r[2] >= 1), None)
        if node is None:
            node = [shape["free_cpu"], shape["free_mem"], shape["free_pods"]]
            room.append(node)
        node[0], node[1], node[2] = node[0] - cpu, node[1] - mem, node[2] - 1
    return len(room)


def what_if(model, pool, vm_size, max_nodes=None):
    """Today's pods on `pool` (DaemonSets aside: every node runs them) on nodes of `vm_size`: how many nodes they'd
    take, the pool's room at `max_nodes`, the quota it would use and the monthly list price either way."""
    row = model["pool_rows"].get(pool)
    nodes = [n for n in model["nodes"] if n["pool"] == pool]
    if row is None and not nodes:
        raise ValueError(f"No node pool {pool} in this cluster.")
    row = row or {}
    if vm_size.lower() not in model["sizes"] and not any(n["vm_size"].lower() == vm_size.lower() for n in model["nodes"]):
        raise ValueError(f"{vm_size} isn't a VM size Azure offers in {model['location'] or 'this region'}.")
    shape = node_shape(model, vm_size, row.get("maxPods"), pool)
    if shape is None:
        raise ValueError(f"{vm_size}'s size couldn't be worked out.")
    pods = [(p["cpu_request"], p["memory_request"]) for n in nodes for p in n["pods"] if not p["daemonset"]]
    needed = pack(pods, shape)
    top = max_nodes or (row.get("maxCount") if row.get("autoscale") else len(nodes)) or len(nodes)
    size = model["sizes"].get(vm_size.lower())
    now_size = model["sizes"].get((row.get("vmSize") or "").lower())
    return {"pool": pool, "vm_size": vm_size, "shape": shape, "pods": len(pods), "nodes_now": len(nodes),
            "nodes_needed": needed, "max_nodes": top,
            "room_at_max": None if needed is None else {"cpu": round(top * shape["free_cpu"] - sum(p[0] for p in pods)),
                                                        "memory": round(top * shape["free_mem"] - sum(p[1] for p in pods))},
            "vcpus_at_max": {"then": top * size.vcpus if size else None,
                             "now": (row.get("maxCount") or len(nodes)) * now_size.vcpus if now_size else None},
            "too_big": [] if needed is not None else _too_big(pods, shape),
            "price": _monthly(model, row.get("vmSize"), len(nodes), vm_size, needed)}


def _too_big(pods, shape):
    big = [(c, m) for c, m in pods if c > shape["free_cpu"] or m > shape["free_mem"]]
    return [f"{fcpu(c)} CPU / {fmem(m)}" for c, m in big[:5]]


def _monthly(model, size_now, nodes_now, vm_size, needed):
    now = model["prices"].get(size_now or "") or {}
    then = vm_hourly(model["location"], vm_size)
    if "hourly" not in now or "hourly" not in then or needed is None:
        return {"error": then.get("error") or now.get("error")}
    return {"now": round(nodes_now * now["hourly"] * HOURS_A_MONTH, 2), "then": round(needed * then["hourly"] * HOURS_A_MONTH, 2),
            "currency": then["currency"]}


# ------------------------------------------------------------------ export

def _section(heading, columns, rows, note=""):
    return {"heading": heading, "columns": columns, "rows": rows, "note": note}


def to_doc(cluster_id, spec, result, now=None):
    when = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    pod = result["pod"]
    who = spec["workload"]
    title = f"Capacity plan {who['namespace']}/{who['name']}" if who else f"Capacity plan for a new workload in {spec['namespace'] or 'a namespace'}"
    containers = [[c["name"], fcpu(c["cpu_request"]), fcpu(c["cpu_limit"]), fmem(c["memory_request"]), fmem(c["memory_limit"])]
                  for c in result["containers"]]
    scenarios = [[s["label"], s["replicas"], sum(s["placed"].values()), s["left"],
                  "–" if s["new_nodes"] is None else s["new_nodes"], result["can_add"]] for s in result["scenarios"]]
    limits = [[x["what"], x["need"], x["free"], x["detail"]] for x in result["limits"]]
    cost = result.get("cost") or {}
    sections = [
        _section("Each pod", ["Container", "CPU request", "CPU limit", "Memory request", "Memory limit"], containers,
                 note=f"Per pod: {fcpu(pod['cpu_request'])} CPU and {fmem(pod['memory_request'])} requested. QoS "
                      f"{result['qos']['class']}: {result['qos']['means']}."
                      + (f" Added by the namespace: {', '.join(result['sidecars'])}." if result["sidecars"] else "")),
        _section(f"Placed on pool {result['pool']}", ["Case", "Replicas", "Placed now", "Left over", "New nodes", "Autoscaler can add"],
                 scenarios, note=f"One more node holds {result['per_new_node']} of these pods."),
        _section("What else runs out", ["What", "Needs", "Free", "Detail"], limits),
        _section("Rollout", ["Fact", "Value"], [["Surge", result["rollout"]["surge"]], ["What it means", result["rollout"]["text"]]]),
        _section("Cost of the new nodes", ["Fact", "Value"],
                 [["Monthly (list price)", f"{cost['monthly']} {cost['currency']} for {cost['nodes']} × {cost['vm_size']}"]] if "monthly" in cost else [],
                 note="" if "monthly" in cost else "No new nodes, or no price could be read."),
        _section("Not modelled", ["What"], [[x] for x in result["not_modelled"]]),
        _section("YAML", ["Manifest parts"], [[result["yaml"]]]),
    ]
    if result.get("compare"):
        sections.insert(0, _section("Now against the change", ["What", "Now", "With the change"], result["compare"]))
    if result.get("practices"):
        sections.insert(1, _section("Suggestions for these values", ["Suggestion", "Why"],
                                    [[x["title"], x["why"]] for x in result["practices"]], note="Suggestions, not rules."))
    return {"title": title, "subtitle": _subtitle(cluster_id, when), "sections": sections}


def _subtitle(cluster_id, when):
    return f"Cluster {cluster_id.rstrip('/').split('/')[-1]} · read {when}"


def diagnosis_doc(cluster_id, answer, now=None):
    """*Fix an API* as a document, e.g. for the change ticket: its numbers, why, each fix worked out, and the math."""
    when = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    who = answer["workload"]
    options = [[("★ " if o["key"] == answer["recommended"] else "") + o["title"], o["busy_pods"] or "–",
                "–" if o["reads"] is None else f"{o['reads']}%", "–" if o["memory"] is None else fmem(o["memory"]),
                "–" if o["new_nodes"] is None else o["new_nodes"],
                f"{o['cost']['monthly']} {o['cost']['currency']}" if "monthly" in (o.get("cost") or {}) else "–", o["risk"]]
               for o in answer["options"]]
    sections = [_section("Its numbers", ["What", "Value", "How it's known"], answer["facts"],
                         note=answer["history_note"] or (f"Busy hour from {answer['source']}." if answer["source"] else "")),
                _section("Why", ["Cause", "In its numbers"], [[c["title"], c["text"]] for c in answer["causes"]],
                         note="" if answer["causes"] else "Nothing in its numbers keeps it short."),
                _section("Fixes, worked out", ["Fix", "Pods at the busy hour", "CPU reads then", "Memory then", "New nodes", "Nodes a month",
                                               "Risk"], options, note=answer["reserved"] + " ★ = suggested; suggestions, not verdicts."),
                _section("How each is worked out", ["Fix", "Math"], [[o["title"], o["math"]] for o in answer["options"] if o["math"]]),
                _section("Also worth changing", ["Suggestion", "Why"], [[s["title"], s["text"]] for s in answer["also"]])]
    return {"title": f"Capacity: fix {who['namespace']}/{who['name']}", "subtitle": _subtitle(cluster_id, when), "sections": sections}


def overview(model, attention_rows, room_rows, quota, headroom):
    """The tab's first answer: sections 1 and 2, and what the form offers (namespaces, pools, workloads)."""
    workloads = sorted({(p["namespace"], p["kind"], p["workload"]) for n in model["nodes"] for p in n["pods"]
                        if p["kind"] in ("Deployment", "StatefulSet")})
    return {"available": True, "pools": room_rows, "quota": quota, "attention": attention_rows, "headroom": headroom,
            "namespaces": sorted({ns for ns, _, _ in workloads}), "workloads": [{"namespace": ns, "kind": k, "name": n} for ns, k, n in workloads],
            "sidecars": model["sidecars"], "location": model["location"], "notes": model["notes"],
            "ratio": _ratio_note(model)}


def _ratio_note(model):
    cpu, mem = allocatable_ratio(model["nodes"])
    return None if cpu is None else {"cpu": round(100 * cpu), "memory": round(100 * mem)}


def load(client, cluster_id, settings):
    """The model every part of the tab works from, or {available: False, reason} when the cluster can't be read."""
    gathered = capacity_plan.gather(client, cluster_id, settings["aks"], settings["network"])
    return capacity_plan.build(gathered) if gathered.get("available") else gathered


def headroom(settings):
    return settings["aks"]["plan_headroom_percent"] / 100


def tab(client, cluster_id, settings):
    """The tab's first read: room on each node, the quota, and the workloads that need attention."""
    model = load(client, cluster_id, settings)
    if not model.get("available"):
        return model
    spare = headroom(settings)
    return overview(model, capacity_advice.attention(model, spare), capacity_plan.room(model),
                    capacity_plan.quota_view(model), spare)
