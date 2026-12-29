"""What changed in a cluster between two times: every workload's restarts, OOM kills, pods, CPU and memory in each, the
ones that moved first. Container Insights, else the monitoring tool. Facts, not a verdict."""
import math
from concurrent.futures import ThreadPoolExecutor

from ..arm import ArmError
from ..baseline import move
from ..integrations.provider import CLUSTER_SPAN
from . import aks, appinsights
from .sources import CONTAINER_INSIGHTS, azure_source, else_tool
from .workload_memory import MIB

# Under both of these in the two times, a doubling is noise (a pod idling at 2m, then 5m).
FLOOR = {"cpu": 0.05, "memory": 64 * MIB}
KINDS = {"ReplicaSet": "Deployment"}


def _ci_kql(start, end):
    when = f"between (datetime({appinsights.iso(start)}) .. datetime({appinsights.iso(end)}))"
    return (f"let inv = KubePodInventory | where TimeGenerated {when} and ControllerKind in ('ReplicaSet', 'StatefulSet', 'DaemonSet')"
            " | extend Workload = iif(ControllerKind == 'ReplicaSet', replace_regex(ControllerName, '-[a-z0-9]{5,10}$', ''), ControllerName);"
            # The restart count is cumulative: a rise from one 5 minutes to the next in a container is a restart.
            " let life = inv | summarize n = max(ContainerRestartCount), killed = countif(ContainerLastStatus has 'OOMKilled')"
            " by Namespace, ControllerKind, Workload, PodUid, ContainerName, t = bin(TimeGenerated, 5m)"
            " | sort by PodUid asc, ContainerName asc, t asc"
            " | extend up = iif(prev(PodUid) == PodUid and prev(ContainerName) == ContainerName, max_of(n - prev(n), 0), 0)"
            " | summarize pods = dcount(PodUid), restarts = sum(up), restarted_pods = dcountif(PodUid, up > 0),"
            " oom_pods = dcountif(PodUid, up > 0 and killed > 0), first_restart = minif(t, up > 0), last_restart = maxif(t, up > 0)"
            " by Namespace, ControllerKind, Workload;"
            f" let used = Perf | where TimeGenerated {when} and ObjectName == 'K8SContainer'"
            " and CounterName in ('cpuUsageNanoCores', 'memoryWorkingSetBytes')"
            " | summarize v = avg(CounterValue), high = max(CounterValue) by InstanceName, CounterName"
            " | extend parts = split(InstanceName, '/') | extend PodUid = tostring(parts[array_length(parts) - 2])"
            " | summarize cpu = sumif(v, CounterName == 'cpuUsageNanoCores') / 1e9, memory = sumif(high, CounterName == 'memoryWorkingSetBytes') by PodUid"
            " | join kind=inner (inv | distinct PodUid, Namespace, ControllerKind, Workload) on PodUid"
            " | summarize cpu = avg(cpu), memory = max(memory) by Namespace, ControllerKind, Workload;"
            " life | join kind=leftouter used on Namespace, ControllerKind, Workload"
            " | project Namespace, ControllerKind, Workload, pods, restarts, restarted_pods, oom_pods, first_restart, last_restart, cpu, memory")


def _span_ci(client, cluster_id, start, end):
    kql, span = _ci_kql(start, end), f"{appinsights.iso(start)}/{appinsights.iso(end)}"
    sent = [{"label": "Container Insights: every workload over that time", "query": kql, "timespan": span}]
    try:
        found = aks.resource_logs(client, cluster_id, kql, span)
    except ArmError as error:
        return {"found": False, "workloads": [], "queries": sent, "reason": f"Container Insights couldn't be read: {appinsights.why(error)}"}
    workloads = [{"namespace": r["Namespace"], "kind": KINDS.get(r["ControllerKind"], r["ControllerKind"]), "workload": r["Workload"],
                  "cpu": r.get("cpu"), "memory": r.get("memory"), **{k: int(r.get(k) or 0) for k in ("pods", "restarts", "restarted_pods", "oom_pods")},
                  "first_restart": r.get("first_restart"), "last_restart": r.get("last_restart")} for r in found]
    return {"found": bool(workloads), "workloads": workloads, "queries": sent,
            "reason": "" if workloads else "Container Insights has no pods for this cluster in that time."}


def _moved(now, then, factor):
    """What moved in one workload, as {fact: (direction, ratio)} (`baseline.move`): any difference in restarts and OOM
    kills, and pods, CPU or memory by `factor`."""
    out = {k: ("up" if now[k] > then[k] else "down", None) for k in ("oom_pods", "restarts") if now[k] != then[k]}
    for k in ("pods", "cpu", "memory"):
        if k in FLOOR and max(now[k] or 0, then[k] or 0) < FLOOR[k]:
            continue
        found = move(now[k], then[k], factor)
        if found:
            out[k] = found
    return out


def compare(now, then, factor):
    """One row per workload in either time: {namespace, kind, workload, now, then, state (new, gone or ""), moved}. More OOM
    kills first, then more restarts, then new and gone, then the biggest moves; what stayed about the same comes last."""
    def key(w):
        return w["namespace"], w["kind"], w["workload"]
    was, is_now = {key(w): w for w in then}, {key(w): w for w in now}
    out = []
    for k in was.keys() | is_now.keys():
        a, b = is_now.get(k), was.get(k)
        moved = _moved(a, b, factor) if a and b else {}
        out.append({"namespace": k[0], "kind": k[1], "workload": k[2], "now": a, "then": b, "state": "" if a and b else "new" if a else "gone",
                    "moved": {name: way for name, (way, _) in moved.items()},
                    "size": max((99 if ratio is None else abs(math.log(ratio)) for _, ratio in moved.values()), default=0)})
    more = lambda r, k: max(0, ((r["now"] or {}).get(k) or 0) - ((r["then"] or {}).get(k) or 0))  # noqa: E731
    out.sort(key=lambda r: (-more(r, "oom_pods"), -more(r, "restarts"), not r["state"], -r.pop("size"), key(r)))
    return out


def read(client, cluster_id, span, other, factor, source=None, can=()):
    """{found, source, source_link, reason, start, end, then: {start, end}, factor, rows, queries}: both times read side by side, from one
    source: numbers two tools count differently aren't compared."""
    name = cluster_id.rstrip("/").split("/")[-1]
    ends = {"start": appinsights.iso(span[0]), "end": appinsights.iso(span[1]), "factor": factor,
            "then": {"start": appinsights.iso(other[0]), "end": appinsights.iso(other[1])}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        ci = [{**c, **azure_source(CONTAINER_INSIGHTS, cluster_id)}
              for c in pool.map(lambda s: _span_ci(client, cluster_id, s[0], s[1]), (span, other))]
        if not all(c["found"] for c in ci):
            ci = [{**c, "found": False, "reason": c["reason"] or "Container Insights has only one of the two times."} for c in ci]
        now, then = pool.map(lambda pair: else_tool(pair[0], source, CLUSTER_SPAN in can, lambda: source.cluster_span(name, *pair[1][:2])),
                             zip(ci, (span, other)))
    queries = now["queries"] + then["queries"]
    for missing, side, when in (("now", now, "the time picked"), ("then", then, "the time to compare with")):
        if not side["found"]:
            return {**ends, "found": False, "missing": missing, "source": "", "rows": [], "queries": queries,
                    "reason": f"Nothing for {when}: {side['reason'].strip()}"}
    return {**ends, "found": True, "source": now["source"], "source_link": now["source_link"], "reason": "",
            "queries": queries, "rows": compare(now["workloads"], then["workloads"], factor)}
