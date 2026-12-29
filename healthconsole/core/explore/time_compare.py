"""Two times side by side: which other time to compare with, and what a workload's numbers were in each. Facts, not a
verdict. Pods are replaced by every deployment, so workloads are compared by what a pod did on average and at most."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from . import workload_incident

BACK = {"day": timedelta(days=1), "week": timedelta(days=7)}
# key: what it's called, its unit (how the page and the export write it).
FACTS = {"requests": ("Requests a minute, all pods", "number"), "requests_pod": ("Requests a minute, a pod's average", "number"),
         "requests_top": ("Requests a minute, the busiest pod's highest", "number"), "failed": ("Failed requests", "percent"),
         "ms": ("Average time", "ms"), "pods": ("Pods running, average", "number"), "cpu": ("CPU, a pod's average", "cpu"),
         "cpu_top": ("CPU, the highest pod", "cpu"), "memory": ("Memory, a pod's average", "memory"),
         "memory_top": ("Memory, the highest pod", "memory"), "restarts": ("Restarts", "number"), "oom": ("OOM kills", "number")}


def other_span(hours, span, choice, now=None):
    """The time to compare `span` with, the same length: the hours `before` it, the same hours a `day` or a `week`
    earlier, or ending at an ISO time; ValueError when it's neither, or the same time."""
    start, end, step = span
    if choice == "before":
        return start - (end - start), start, step
    if choice in BACK:
        return start - BACK[choice], end - BACK[choice], step
    if not choice:
        raise ValueError("with must be before, day, week or an ISO time with its zone")
    other = workload_incident.window(hours, choice, now)
    if other[1] == end:
        raise ValueError("Pick another time to compare with: that's the one already shown")
    return other


def _mean(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 1) if values else None


def _most(values):
    return max((v for v in values if v is not None), default=None)


def pods_facts(found):
    """A workload_incident.read answer as FACTS' numbers; None for what it couldn't read."""
    pods = found["pods"]
    return {"pods": _mean(n for _, n in found["running"]), "cpu": _mean(v for _, v in found["average"]["cpu"]),
            "cpu_top": _most(p["cpu_peak"]["value"] for p in pods), "memory": _mean(v for _, v in found["average"]["memory"]),
            "memory_top": _most(p["memory_peak"]["value"] for p in pods),
            "restarts": sum(n for p in pods for _, n in p["restarts"]), "oom": sum(len(p["oom"]) for p in pods)}


def traffic_facts(served, minutes, every_pod=True):
    """A workload_incident.traffic answer as FACTS' numbers over `minutes`; no total when only some pods were asked."""
    pods = list(served["pods"].values())
    total, failed = sum(p["requests"] for p in pods), sum(p["failed"] for p in pods)
    timed = [(p["ms"], p["requests"]) for p in pods if p["ms"] is not None and p["requests"]]
    return {"requests": round(total / minutes, 1) if every_pod else None,
            "requests_pod": _mean(v for p in pods for _, v in p["series"]), "requests_top": _most(v for p in pods for _, v in p["series"]),
            "failed": round(100 * failed / total, 2) if total else None,
            "ms": round(sum(ms * n for ms, n in timed) / sum(n for _, n in timed), 1) if timed else None}


def rows(now, then):
    """[{key, label, unit, now, then, change}] for the facts either side has. `change` is a percentage of what it was; None
    when it was 0 or one side is missing (counts and failed requests are said as a difference by whoever writes them)."""
    out = []
    for key in now:
        a, b = now[key], then.get(key)
        if a is None and b is None:
            continue
        out.append({"key": key, "label": FACTS[key][0], "unit": FACTS[key][1], "now": a, "then": b,
                    "change": round(100 * (a - b) / b, 1) if a is not None and b else None})
    return out


def _both(read, now, then):
    """(read(now), read(then)) at the same time; the second is None when there's nothing to compare with."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(read, *now), pool.submit(read, *then) if then else None
        return first.result(), second.result() if second else None


def pods(client, workload, span, other=None, source=None, can=(), near=None):
    """workload_incident.read over `span`. With `other`, `then` is what it's compared with: that time's average line, each
    pod's peaks in it, how many pods ran in both, and FACTS' rows."""
    now, then = _both(lambda s: workload_incident.read(client, workload, s, source, can, near), (span,), (other,) if other else None)
    if then is None:
        return now
    out = {k: then[k] for k in ("found", "source", "reason", "start", "end")}
    if then["found"] and now["found"]:
        peaks = {p["pod"]: {"cpu": p["cpu_peak"]["value"], "memory": p["memory_peak"]["value"]} for p in then["pods"]}
        out.update(average=then["average"], peaks=peaks, both=len(peaks.keys() & {p["pod"] for p in now["pods"]}),
                   rows=rows(pods_facts(now), pods_facts(then)))
    return {**now, "then": out, "queries": now["queries"] + [{**q, "label": f"{q['label']} (compared with)"} for q in then["queries"]]}


def traffic(client, workload, now, then, source=None, can=()):
    """workload_incident.traffic for `now`, a (span, pods). With a `then` that names a time and its pods, `rows` compares
    the two."""
    span, names = now
    a, b = _both(lambda s, pods: workload_incident.traffic(client, workload, pods, s, source, can), now, then if all(then) else None)
    if b is None:
        return a
    minutes, every = (span[1] - span[0]).total_seconds() / 60, max(len(names), len(then[1])) <= workload_incident.MAX_PODS
    both = a["found"] and b["found"]
    return {**a, "rows": rows(traffic_facts(a, minutes, every), traffic_facts(b, minutes, every)) if both else [],
            "then_reason": "" if b["found"] else b["reason"], "every_pod": every,
            "queries": a["queries"] + [{**q, "label": f"{q['label']} (compared with)"} for q in b["queries"]]}
