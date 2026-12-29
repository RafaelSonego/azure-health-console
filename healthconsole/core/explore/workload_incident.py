"""What happened to a workload's pods over a few hours: each pod's highest CPU and memory in every step, the average its
HPA scales on, pods running, restarts and OOM kills; what each pod served; and its HPA over the same time. Facts, not a
verdict."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from ..arm import ArmError, kql_list
from ..integrations.provider import HPA_HISTORY, REQUESTS, WORKLOAD_USAGE, pod_served, sent as sent_queries
from ..investigate.appinsights import kql_string
from . import aks, appinsights
from .sources import CONTAINER_INSIGHTS, ask_tool, azure_source, else_tool, tool_label, tool_source
from .workload_memory import MIB, ci_parts, pod_lines
from .workload_names import app_candidates

STEPS = {1: 1, 3: 2, 6: 5, 24: 15}  # hours looked at: minutes per step
COUNTERS = "'cpuUsageNanoCores', 'memoryWorkingSetBytes'"
MAX_PODS = 60  # pods whose requests are asked for
MAX_COMPONENTS = 8  # App Insights components asked


def window(hours, end="", now=None):
    """(start, end, minutes per step) for a look at `hours` ending at `end` (an ISO time with its zone; now when empty
    or later than now); ValueError when it isn't one."""
    now = now or datetime.now(timezone.utc)
    if hours not in STEPS:
        raise ValueError(f"hours must be one of {list(STEPS)}")
    try:
        until = datetime.fromisoformat(end.replace("Z", "+00:00")) if end else now
    except ValueError:
        until = None
    if until is None or until.tzinfo is None:
        raise ValueError("end must be an ISO time with its zone")
    until = min(until, now).astimezone(timezone.utc).replace(second=0, microsecond=0)
    return until - timedelta(hours=hours), until, STEPS[hours]


def _ci_kql(namespace, kind, name, start, end, step):
    when = f"between (datetime({appinsights.iso(start)}) .. datetime({appinsights.iso(end)}))"
    pods, perf, life = ci_parts(namespace, kind, name, when, f"{step}m")
    # A pod's containers added up minute by minute, then its highest minute in each step.
    return (f"{pods}{perf.format(counters=COUNTERS)}"
            " | summarize v = max(CounterValue) by Name, Container, CounterName, m = bin(TimeGenerated, 1m)"
            " | summarize cpu = sumif(v, CounterName == 'cpuUsageNanoCores'), mem = sumif(v, CounterName == 'memoryWorkingSetBytes') by Name, m"
            f" | summarize cpu = max(cpu) / 1e9, mem = max(mem) by Name, t = bin(m, {step}m) | extend part = 'mem';"
            f"{life} union mem, life | project part, Name, t, cpu, mem, restarts, oom")


def series_ci(client, workload, start, end, step):
    kql = _ci_kql(workload["namespace"], workload["kind"], workload["name"], start, end, step)
    span = f"{appinsights.iso(start)}/{appinsights.iso(end)}"
    sent = [{"label": "Container Insights: CPU and memory per pod, with restarts", "query": kql, "timespan": span}]
    try:
        pods = pod_lines(aks.resource_logs(client, workload["cluster_id"], kql, span), {"cpu": "cpu", "memory": "mem"})
    except ArmError as error:
        return {"found": False, "pods": {}, "queries": sent, "reason": f"Container Insights couldn't be read: {appinsights.why(error)}"}
    return {"found": bool(pods), "pods": pods, "queries": sent,
            "reason": "" if pods else "Container Insights has no CPU or memory rows for this workload in that time."}


def _peak(points):
    at, value = max(points, key=lambda p: p[1]) if points else (None, None)
    return {"value": value, "at": at}


def shape(pods):
    """Per pod its CPU (millicores) and memory (MiB) by step with each one's peak; the average over the pods and how many
    were running, by step."""
    rows, by_step = [], {"cpu": {}, "memory": {}}
    for name, p in pods.items():
        row = {"pod": name, "restarts": p["restarts"], "oom": p["oom"], "cpu": [[t, round(v * 1000, 1)] for t, v in p["cpu"]],
               "memory": [[t, round(v / MIB, 1)] for t, v in p["memory"]]}
        for what, steps in by_step.items():
            row[f"{what}_peak"] = _peak(row[what])
            for t, v in row[what]:
                steps.setdefault(t, []).append(v)
        rows.append(row)
    rows.sort(key=lambda r: (-(r["cpu_peak"]["value"] or 0), r["pod"]))
    average = {what: [[t, round(sum(v) / len(v), 1)] for t, v in sorted(steps.items())] for what, steps in by_step.items()}
    running = {t: max(len(by_step["cpu"].get(t, [])), len(by_step["memory"].get(t, []))) for t in {*by_step["cpu"], *by_step["memory"]}}
    return {"pods": rows, "average": average, "running": [[t, n] for t, n in sorted(running.items())]}


def read(client, workload, span, source=None, can=(), near=None):
    """One workload over `span` (window's answer): Container Insights, else the monitoring tool. `near` is the share of
    a limit the console calls near it, per resource."""
    start, end, step = span
    cluster = workload["cluster_id"].rstrip("/").split("/")[-1]
    ci = {**series_ci(client, workload, start, end, step), **azure_source(CONTAINER_INSIGHTS, workload["cluster_id"])}
    found = else_tool(ci, source, WORKLOAD_USAGE in can, lambda: source.workload_incident(
        cluster, workload["namespace"], workload["kind"], workload["name"], start, end, step))
    out = {"found": found["found"], "source": found["source"], "source_link": found["source_link"], "queries": found["queries"],
           "reason": found.get("reason", "").strip(), "start": appinsights.iso(start), "end": appinsights.iso(end), "step": step, "near": near or {}}
    return {**out, **shape(found["pods"])} if found["found"] else out


# ------------------------------------------------------------------ what each pod served

def _components(client, cluster_id, name):
    """(the App Insights components to ask, how many there are) in the cluster's subscription: those named like the
    workload first. Any may hold it: a component is often shared, and only a pod's own name counts as a match."""
    rows = client.query("Resources | where type =~ 'microsoft.insights/components' and tolower(subscriptionId) in "
                        f"({kql_list([cluster_id.split('/')[2].lower()])}) | project id, name")
    first = [c["app"] for c in app_candidates([r["name"] for r in rows], name)]
    rows.sort(key=lambda r: (first.index(r["name"]) if r["name"] in first else len(first), r["name"].lower()))
    return rows[:MAX_COMPONENTS], len(rows)


def _from_app_insights(client, workload, pods, start, end, step):
    kql = (f"requests | where cloud_RoleInstance in~ ({', '.join(kql_string(p) for p in pods)}) | summarize requests = sum(itemCount),"
           " failed = sumif(itemCount, success == false), ms = sum(duration * itemCount) / sum(itemCount)"
           f" by pod = tolower(cloud_RoleInstance), t = bin_at(timestamp, {step}m, datetime({appinsights.iso(start)}))")
    try:
        asked, total = _components(client, workload["cluster_id"], workload["name"])
    except ArmError as error:
        return {"found": False, "queries": [], "reason": f"App Insights components couldn't be listed: {str(error)[:200]}"}
    if not asked:
        return {"found": False, "queries": [], "reason": "No App Insights component in the cluster's subscription."}

    def ask(component):
        try:
            return component, appinsights.query(client, component["id"], kql, start, end), ""
        except ArmError as error:
            return component, [], f" {component['name']}: {appinsights.why(error)}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        answers = list(pool.map(ask, asked))
    component, rows, _ = max(answers, key=lambda a: sum(r.get("requests") or 0 for r in a[1]))
    sent = [{"label": f"App Insights: {c['name']}", "query": kql, "timespan": f"{appinsights.iso(start)}/{appinsights.iso(end)}"}
            for c, _, _ in ([(component, 0, 0)] if rows else answers)]
    if not rows:
        return {"found": False, "queries": sent, "reason": f"None of the {len(asked)} App Insights components asked"
                + (f" (of {total} in the cluster's subscription)" if total > len(asked) else "")
                + f" has requests from these pods in that time.{''.join(why for _, _, why in answers)}"}
    return {"found": True, **azure_source(f"App Insights {component['name']}", component["id"]), "queries": sent, "reason": "",
            "pods": pod_served([(r["pod"], str(r["t"]), r["requests"], r["failed"], r["ms"]) for r in rows], step)}


def traffic(client, workload, pods, span, source=None, can=()):
    """{found, source, source_link, pods: {pod: {requests, failed, ms, series}}, queries, reason}: what each pod served over `span`, from the
    App Insights component its requests are in, else the monitoring tool."""
    start, end, step = span
    pods = pods[:MAX_PODS]
    found = _from_app_insights(client, workload, pods, start, end, step)
    return else_tool(found, source, REQUESTS in can, lambda: source.pod_requests(pods, start, end, step))


# ------------------------------------------------------------------ its HPA over that time

def hpa_facts(points, step):
    """What the points say: minutes at the maximum (none for a fixed size, min = max), minutes asking for more pods than
    ran, and when the minimum or maximum was changed."""
    changes = []
    for (_, _, _, low, high), (at, _, _, new_low, new_high) in zip(points, points[1:]):
        changes += [{"at": at, "what": what, "before": a, "after": b} for what, a, b in (("minimum", low, new_low), ("maximum", high, new_high))
                    if None not in (a, b) and a != b]
    return {"at_max_minutes": step * sum(1 for _, pods, _, low, high in points if high and pods >= high and low != high),
            "waiting_minutes": step * sum(1 for _, pods, asked, _, _ in points if asked is not None and asked > pods), "changes": changes}


def hpa(workload, name, span, source=None, can=()):
    """{found, source, source_link, points, at_max_minutes, waiting_minutes, changes, queries, reason}: its HPA `name` over `span`. Only a
    monitoring tool keeps it: Kubernetes has the current numbers and Container Insights none."""
    start, end, step = span
    label = tool_label(source)
    if source is None or HPA_HISTORY not in can:
        return {"found": False, "source": "", "points": [], "queries": [], "reason": "Only a monitoring tool keeps an HPA's history, and "
                + (f"{label} doesn't give it here yet." if source is not None else "none is picked in the Scope bar.")}
    cluster = workload["cluster_id"].rstrip("/").split("/")[-1]
    tool, why = ask_tool(source, lambda: source.hpa_history(cluster, workload["namespace"], name, start, end, step))
    if tool is None:
        return {"found": False, "source": label, "points": [], "queries": [], "reason": why}
    out = {"found": tool["found"], **tool_source(source), "points": tool["points"], "queries": sent_queries(label, tool["queries"]),
           "reason": "" if tool["found"] else f"{label} has nothing for this HPA in that time."}
    return {**out, **hpa_facts(tool["points"], step)} if tool["found"] else out
