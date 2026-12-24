"""Capacity planning's *Fix an API*: why a workload sits at its HPA maximum or runs short, in its own numbers, and the
changes that would fix it, each worked through the form's placement to pods, new nodes and cost. Suggestions from
arithmetic on what the cluster and the usage history show; nothing is applied. Also *Size it like* for a new API."""
import copy
import math

from . import capacity_advice as advice
from . import capacity_fit as fit
from .aks_checks import fcpu, fmem

BUSY_SHARE = 0.8  # a fix lands the busy hour at 80% of the HPA maximum: room left for a spike
DEFAULT_TARGET = 70  # what a fix aims at when the HPA has no CPU target, or one far too low
LOW_TARGET = 50
OVER_REQUEST = 1.2  # pods using over 120% of their request at the busy hour reserve too little
MEMORY_NEAR = 0.9
MIB = 2 ** 20


# ------------------------------------------------------------------ its numbers

def usage(w, history):
    """Each container with its CPU and memory at the busy hour (7-day p99 CPU, 30-day max memory) beside now, and
    (source, why not) of that history."""
    found = (history or {}).get("usage") or {}
    by_name = {c["container"]: c for c in found.get("containers") or []}
    rows = []
    for c in w["containers"]:
        h = by_name.get(c["name"]) or {}
        cpu, mem = (h.get("cpu") or {}).get("p99"), (h.get("memory") or {}).get("max_30d")
        rows.append({**c, "cpu_busy": cpu * 1000 if cpu else None, "memory_busy": mem / MIB if mem else None})
    return rows, (found.get("source") if found.get("found") else None), found.get("reason") or ""


def load(w, rows):
    """Its CPU in millicores now and at the busy hour, with how each was worked out."""
    h, pod = w["hpa"] or {}, w["pod"]
    running = h.get("current") or w["running"] or w["replicas"] or 0
    if h.get("current_cpu") is not None and pod["cpu_request"] and running:
        now = running * pod["cpu_request"] * h["current_cpu"] / 100
        now_how = f"the HPA reads {h['current_cpu']}% of {fcpu(pod['cpu_request'])} on each of {running} pods"
    else:
        totals = [c["cpu_total"] for c in rows if c.get("cpu_total") is not None]
        now = sum(totals) if totals else None
        now_how = "every pod's CPU now, added up (metrics-server)"
    busy_pod = sum(c["cpu_busy"] or 0 for c in rows) or None
    busy = max(now or 0, busy_pod * running) if busy_pod and running else now
    if busy_pod and running and busy != now:
        busy_how = f"one pod's 7-day p99 ({fcpu(busy_pod)}) × {running} pods"
    else:
        busy_how = now_how + (" (the history shows no busier hour)" if busy_pod else " (no usage history: this minute only)")
    memory_pod = sum(c["memory_busy"] or c["memory_now"] or 0 for c in rows) or None
    return {"running": running, "now": now, "busy": busy, "now_how": now_how, "busy_how": busy_how,
            "busy_pod": busy_pod, "memory_pod": memory_pod, "from_history": bool(busy_pod)}


def facts(w, ld):
    """The table the diagnosis reads from: [what, value, how it's known]."""
    h, pod = w["hpa"], w["pod"]
    rows = [["Pods running", f"{ld['running']}" + (f" (HPA {h['min']}–{h['max']})" if h else " (fixed)"), "Kubernetes now"],
            ["One pod reserves", f"{fcpu(pod['cpu_request'])} CPU, {fmem(pod['memory_request'])}",
             "its requests, with containers added as pods start"]]
    if ld["now"] is not None:
        rows.append(["CPU in use now, all pods", fcpu(ld["now"]), ld["now_how"]])
    if ld["busy"] is not None:
        rows.append(["CPU at the busy hour, all pods", fcpu(ld["busy"]), ld["busy_how"]])
    if ld["memory_pod"]:
        rows.append(["Memory one pod holds", fmem(ld["memory_pod"]), "30-day max" if ld["from_history"] else "now"])
    if h and h.get("target_cpu") and h.get("current_cpu") is not None and ld["running"]:
        asks = math.ceil(ld["running"] * h["current_cpu"] / h["target_cpu"])
        rows.append(["The HPA's CPU", f"reads {h['current_cpu']}%, aims at {h['target_cpu']}%",
                     f"pods it asks for = ⌈{ld['running']} × {h['current_cpu']}% ÷ {h['target_cpu']}%⌉ = {asks}"
                     + (f", capped at its maximum {h['max']}" if asks > h["max"] else "")])
    if h and h.get("target_memory"):
        rows.append(["The HPA's memory", f"reads {h.get('current_memory')}%, aims at {h['target_memory']}%", "the HPA now"])
    return rows


# ------------------------------------------------------------------ why

def causes(w, rows, ld):
    """What keeps it at its maximum or short, each in its own numbers; empty when nothing does."""
    h, req, busy, running = w["hpa"] or {}, w["pod"]["cpu_request"], ld["busy"], ld["running"]
    target, out = h.get("target_cpu"), []
    if h.get("target_memory") and (h.get("current_memory") or 0) >= h["target_memory"] * MEMORY_NEAR \
            and (not target or (h.get("current_cpu") or 0) < target):
        out.append(_cause("memory", "It scales on memory, which doesn't drop",
                          f"The HPA reads memory at {h['current_memory']}% of the request against a {h['target_memory']}% target. "
                          "The memory a pod holds seldom falls when traffic does, so more pods don't bring the reading down."))
    if req and busy and running and busy / running / req > OVER_REQUEST:
        out.append(_cause("request", "Its pods use more CPU than they reserve",
                          f"At the busy hour each pod uses about {fcpu(busy / running)} against a {fcpu(req)} request "
                          f"({busy / running / req:.0%}). The HPA measures use as a share of the request, so it reads high and "
                          "adds pods; nodes count only the request, so pods are packed as if they needed less."))
    if target and target < LOW_TARGET:
        out.append(_cause("target", f"Its CPU target is low ({target}%)",
                          f"The HPA adds pods once a pod uses {target}% of its request, so most of what each pod reserves stays unused."))
    if h and target and req and busy and math.ceil(busy / (req * target / 100)) > h["max"] and not out:
        out.append(_cause("pods", "It needs more pods than its maximum allows",
                          f"Keeping pods at {target}% at the busy hour takes {math.ceil(busy / (req * target / 100))} pods of "
                          f"{fcpu(req)}; the maximum is {h['max']}."))
    if w["pending"]:
        out.append(_cause("room", f"{w['pending']} pod(s) wait for room",
                          "The HPA asked for them but no node has the CPU or memory they request; see the pool below."))
    for c in rows:
        use = c["cpu_busy"] or c["cpu_now"] or 0
        if c["cpu_limit"] and use >= 0.8 * c["cpu_limit"]:
            out.append(_cause("limit", f"{c['name']} is held back by its CPU limit",
                              f"It uses {fcpu(use)} against a {fcpu(c['cpu_limit'])} limit: Kubernetes slows it there, so "
                              "requests take longer and its CPU looks lower than what it needs."))
    return out


def _cause(key, title, text):
    return {"key": key, "title": title, "text": text}


# ------------------------------------------------------------------ the fixes

def apply_changes(inputs, changes):
    """The form's values with each change applied (CPU in millicores, memory in MiB, None clears a limit)."""
    out = copy.deepcopy(inputs)
    for ch in changes:
        field, to = ch["field"], ch["to"]
        if field in ("max_replicas", "min_replicas", "target_cpu"):
            out["replicas"][field.replace("_replicas", "")] = to
        elif field in ("max_surge", "max_unavailable"):
            out["rollout"][field] = to
        elif field in ("count", "pool"):
            (out["replicas"] if field == "count" else out)[field] = to
        else:
            c = next((x for x in out["containers"] if x["name"] == ch["container"]), None)
            if c is not None:
                c[field] = "" if to is None else f"{to}m" if field.startswith("cpu") else f"{to}Mi"
    return out


def _main(rows, resource):
    """The container a pod-level change goes to: the one using the most."""
    return max(rows, key=lambda c: (c[f"{resource}_busy"] or c[f"{resource}_now"] or 0, c[f"{resource}_request"]))


def _grow(rows, resource, pod_now, pod_new):
    """Changes raising one pod's request from pod_now to pod_new on its busiest container, its limit kept above."""
    c = _main(rows, resource)
    new = c[f"{resource}_request"] + (pod_new - pod_now)
    new = advice.round_cpu(new) if resource == "cpu" else advice.round_mem(new)
    out = [{"container": c["name"], "field": f"{resource}_request", "from": c[f"{resource}_request"], "to": new}]
    lim = c[f"{resource}_limit"]
    if lim and lim < new:
        scale = lim / c[f"{resource}_request"] if c[f"{resource}_request"] else 1.5
        top = advice.round_cpu(new * scale) if resource == "cpu" else advice.round_mem(new * scale)
        out.append({"container": c["name"], "field": f"{resource}_limit", "from": lim, "to": top})
    return out


def option_request(w, rows, ld, target, top):
    req = w["pod"]["cpu_request"]
    need = advice.round_cpu(ld["busy"] / (target / 100 * top * BUSY_SHARE))
    if need <= req:
        return None
    return {"key": "request", "title": f"Reserve what it uses: {fcpu(req)} → {fcpu(need)} CPU a pod",
            "why": "Pods reserve what they really use, so nodes are packed honestly and the HPA reads a true share.",
            "risk": "",
            "math": f"request = busy-hour CPU ÷ (target × maximum × 80%) = {fcpu(ld['busy'])} ÷ ({target}% × {top} × 80%) = {fcpu(need)}",
            "changes": _grow(rows, "cpu", req, need), "cpu": need, "target": target, "max": top}


def option_max(w, ld, target, top):
    req = w["pod"]["cpu_request"]
    need = min(math.ceil(ld["busy"] / (req * target / 100) / BUSY_SHARE), fit.MAX_REPLICAS)
    if need <= top:
        return None
    return {"key": "max", "title": f"Allow more pods: maximum {top} → {need}",
            "why": "The same pods, more of them at the busy hour.",
            "risk": "",
            "math": f"maximum = busy-hour CPU ÷ (request × target) ÷ 80% = {fcpu(ld['busy'])} ÷ ({fcpu(req)} × {target}%) ÷ 80% = {need}",
            "changes": [{"field": "max_replicas", "from": top, "to": need}], "cpu": req, "target": target, "max": need}


def option_target(w, ld, target, top):
    if not target or target >= LOW_TARGET:
        return None
    return {"key": "target", "title": f"Aim higher: CPU target {target}% → {DEFAULT_TARGET}%",
            "why": "Each pod does more of the work it reserves before the HPA adds another.",
            "risk": "Less room in each pod for a sudden spike while new pods start.",
            "math": f"pods at the busy hour = busy-hour CPU ÷ (request × target) = {fcpu(ld['busy'])} ÷ "
                    f"({fcpu(w['pod']['cpu_request'])} × {DEFAULT_TARGET}%)",
            "changes": [{"field": "target_cpu", "from": target, "to": DEFAULT_TARGET}],
            "cpu": w["pod"]["cpu_request"], "target": DEFAULT_TARGET, "max": top}


def option_memory(w, rows, ld, headroom, target, top):
    h = w["hpa"] or {}
    if not h.get("target_memory") or not ld["memory_pod"]:
        return None
    mem_now, mem_new = w["pod"]["memory_request"], advice.round_mem(ld["memory_pod"] * (1 + headroom))
    changes = [{"field": "target_cpu", "from": h.get("target_cpu"), "to": target}]
    if mem_new > mem_now:
        changes += _grow(rows, "memory", mem_now, mem_new)
    return {"key": "memory", "title": f"Scale on CPU at {target}%, and reserve the memory it holds",
            "why": "CPU rises and falls with traffic, so the HPA can scale down again; the memory request covers what a pod keeps.",
            "risk": "The YAML below has the CPU metric only: remove the memory metric from the HPA.",
            "math": f"memory request = what one pod holds ({fmem(ld['memory_pod'])}) + {headroom:.0%} = {fmem(mem_new)}",
            "changes": changes, "cpu": w["pod"]["cpu_request"], "target": target, "max": top}


def worked(model, w, ld, opt):
    """An option (or today's values, when `opt` has no changes) through the form: pods at the busy hour, what the HPA
    would read then, new nodes, what else runs short and the list price of the nodes."""
    inputs = apply_changes(advice.prefill(w), opt["changes"])
    wanted = math.ceil(ld["busy"] / (opt["cpu"] * opt["target"] / 100)) if ld["busy"] and opt["cpu"] and opt["target"] else None
    busy_pods = min(max(wanted, (w["hpa"] or {}).get("min") or 1), opt["max"]) if wanted else None
    inputs["busy"] = busy_pods
    result = fit.plan(model, fit.parse_inputs(inputs))
    at_busy = next((s for s in result["scenarios"] if s["label"] == "At the busy hour"), result["scenarios"][-1])
    memory = busy_pods * ld["memory_pod"] if busy_pods and ld["memory_pod"] else None
    return {**opt, "inputs": inputs, "wanted": wanted, "busy_pods": busy_pods, "capped": bool(wanted and wanted > opt["max"]),
            "memory": memory, "per_node": result["per_new_node"], "risk": opt["risk"] or _risk(opt, busy_pods, memory, ld, result),
            "reads": round(100 * ld["busy"] / (busy_pods * opt["cpu"])) if busy_pods and opt["cpu"] and ld["busy"] else None,
            "reserved": busy_pods * opt["cpu"] if busy_pods else None, "new_nodes": at_busy["new_nodes"],
            "within": at_busy["within_autoscaler"], "can_add": result["can_add"], "autoscale": result["autoscale"],
            "cost": result["cost"], "short": [x for x in result["limits"] if x["need"] > x["free"]], "pool": result["pool"]}


def _mem(mib):
    return f"{mib / 1024:.1f} GiB" if mib >= 1024 else fmem(mib)


def _risk(opt, busy_pods, memory, ld, result):
    """What to watch out for, from the fix's own numbers."""
    if opt["key"] == "request":
        return f"Each pod is bigger: a new node of {result['pool']} holds {result['per_new_node']} of them."
    if opt["key"] == "max" and memory and ld["running"]:
        return (f"{busy_pods} pods each hold about {_mem(ld['memory_pod'])}: {_mem(memory)} in all at the busy hour, against "
                f"{_mem(ld['memory_pod'] * ld['running'])} for {ld['running']} pods now.")
    return ""


def options(model, w, rows, ld, headroom):
    """Today's values, then each fix that applies, worked through; the recommended one first after today."""
    h = w["hpa"] or {}
    target, top = h.get("target_cpu") or DEFAULT_TARGET, h.get("max") or w["replicas"] or 1
    today = {"key": "today", "title": "Leave it as it is", "why": "", "risk": "", "math": "", "changes": [],
             "cpu": w["pod"]["cpu_request"], "target": target, "max": top}
    if not h or not ld["busy"] or not w["pod"]["cpu_request"]:
        return [worked(model, w, ld, today)]
    built = [option_memory(w, rows, ld, headroom, target, top), option_request(w, rows, ld, target, top),
             option_target(w, ld, h.get("target_cpu"), top), option_max(w, ld, target, top)]
    done = [worked(model, w, ld, o) for o in [today] + [b for b in built if b]]
    for o in done:
        o["inputs"]["busy_now"] = done[0]["busy_pods"]  # today's busy-hour pods, for Check a change's "now" side
    return done


def recommend(found, opts):
    """The option matching the first cause that has one."""
    keys = [o["key"] for o in opts]
    for cause in found:
        wanted = {"memory": "memory", "request": "request", "target": "target", "pods": "max"}.get(cause["key"])
        if wanted in keys:
            return wanted
    return None


def also(rows, headroom, cfg, hpa):
    """Container changes worth making with any option: memory request and limit, a CPU limit it's held at; worked
    from the busy hour when the history has it (the same suggestions Workloads' attention list makes)."""
    out = []
    for c in rows:
        busy = {**c, "cpu_now": c["cpu_busy"] or c["cpu_now"], "memory_now": c["memory_busy"] or c["memory_now"]}
        out += advice.memory_suggestions(busy, headroom, cfg.memory_near_limit, False, "at its busiest" if c["memory_busy"] else "now")
        out += [s for s in advice.cpu_suggestions(busy, headroom, cfg, hpa, "at its busiest" if c["cpu_busy"] else "now")
                if s["change"]["field"] == "cpu_limit"]
    return out


def pool_note(opts):
    today = opts[0]
    if today["new_nodes"] and not today["within"]:
        return (f"At the busy hour its pods need {today['new_nodes']} more node(s) on pool {today['pool']}, and the autoscaler "
                f"can add {today['can_add']}: raise the pool's maximum by {today['new_nodes'] - today['can_add']}, or pick a "
                "fix with smaller totals.")
    return ""


def _lower_first(text):
    return text[:1].lower() + text[1:]


def headline(w, found, ld):
    h = w["hpa"]
    at_max = h and (h.get("current") or 0) >= h["max"]
    if at_max:
        why = _lower_first(found[0]["title"]) if found else "its load needs that many pods"
        return f"{w['name']} runs {h['current']} pods, its maximum: {why}."
    if found:
        return f"{w['name']}: {_lower_first(found[0]['title'])}."
    if h and ld["busy"] and h.get("target_cpu"):
        need = math.ceil(ld["busy"] / (w["pod"]["cpu_request"] * h["target_cpu"] / 100))
        return f"{w['name']} has room: at the busy hour it needs about {need} of its maximum {h['max']} pods."
    return f"{w['name']}: nothing in its numbers keeps it short."


def diagnose(model, w, history, headroom, findings=()):
    """The whole *Fix an API* answer for one workload."""
    rows, source, why_not = usage(w, history)
    ld = load(w, rows)
    found = causes(w, rows, ld)
    opts = options(model, w, rows, ld, headroom)
    cfg = advice.aks_checks.Thresholds.from_settings(model.get("kube_settings") or {})
    target = (w["hpa"] or {}).get("target_cpu") or DEFAULT_TARGET
    return {"workload": {"namespace": w["namespace"], "kind": w["kind"], "name": w["name"]}, "headline": headline(w, found, ld),
            "facts": facts(w, ld), "causes": found, "options": opts, "recommended": recommend(found, opts),
            "also": also(rows, headroom, cfg, w["hpa"]), "pool": pool_note(opts), "findings": list(findings),
            "source": source, "history_note": "" if source else why_not, "headroom": headroom,
            "reserved": (f"Whichever you pick, at the busy hour its pods reserve about busy-hour CPU ÷ target = "
                         f"{fcpu(ld['busy'])} ÷ {target}% = {fcpu(ld['busy'] / (target / 100))}: what changes is how that's split "
                         "into pods, and how much room is left for a spike.") if ld["busy"] and w["hpa"] else ""}


# ------------------------------------------------------------------ a new API sized like a running one

def sized_like(w, history, headroom):
    """The form's values for a new API that starts from a running one's real use: each container's request its busy
    hour plus `headroom`, memory limit equal to its request, no CPU limit; its replicas and HPA as they are."""
    rows, source, _why = usage(w, history)
    inputs = advice.prefill(w)
    inputs.update(workload=None, name="")
    for c, form in zip(rows, inputs["containers"]):
        cpu, mem = c["cpu_busy"] or c["cpu_now"], c["memory_busy"] or c["memory_now"]
        if cpu:
            form["cpu_request"] = f"{advice.round_cpu(cpu * (1 + headroom))}m"
        if mem:
            form["memory_request"] = form["memory_limit"] = f"{advice.round_mem(mem * (1 + headroom))}Mi"
        form.pop("cpu_limit", None)
    basis = f"busy hour from {source}" if source else "use now (no usage history)"
    return {"inputs": inputs, "note": f"Started from {w['namespace']}/{w['name']}: requests are its {basis} plus "
                                      f"{headroom:.0%}, memory limit equal to the request, no CPU limit. Change what differs."}


def compare(before, after):
    """[what, now, with the change] for the Change path, from two plans of the same workload."""
    def most(r):
        return max(r["scenarios"], key=lambda s: s["replicas"])

    def pods(r):
        return " – ".join(str(s["replicas"]) for s in r["scenarios"])

    def nodes(r):
        n = most(r)["new_nodes"]
        return "doesn't fit a node" if n is None else str(n)

    def cost(r):
        c = r.get("cost") or {}
        return f"{c['monthly']:,.0f} {c['currency']}" if "monthly" in c else "–"

    def reserved(r):
        return f"{fcpu(r['pod']['cpu_request'] * most(r)['replicas'])} CPU, {fmem(r['pod']['memory_request'] * most(r)['replicas'])}"
    rows = [["Pods (each case)", pods], ["One pod reserves", lambda r: f"{fcpu(r['pod']['cpu_request'])} CPU, {fmem(r['pod']['memory_request'])}"],
            ["Reserved at its most", reserved], ["New nodes at its most", nodes], ["Quality of service", lambda r: r["qos"]["class"]],
            ["List price of new nodes a month", cost]]
    return [[label, show(before), show(after)] for label, show in rows]
