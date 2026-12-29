"""A cluster's workloads as one export (Markdown, PDF, CSV through `tables`): the All workloads and Memory & scaling
lists, one row per workload, with the queries sent. Times stay UTC, like every export."""
from datetime import datetime, timezone

from . import aks_checks
from .workload_export import SEVERITY_STATUS, _mib, _pct, _section


def _caps(caps):
    out = [f"{c['runtime']} " + (f"{c['of_limit']}% of limit" if c.get("of_limit") is not None else _mib(c["cap_mib"]))
           for c in caps or [] if c.get("runtime") and c.get("cap_mib") is not None]
    return ", ".join(out) or "none in its spec"


def _rollout(r):
    if not r:
        return "–"
    return " ".join(x for x in [r.get("at") or "", f"rev {r['revision']}" if r.get("revision") else "",
                                "(rolling out)" if r.get("rolling") else ""] if x) or "–"


def _workloads(k, hpas, rolled, groups):
    rows, wrong = [], {(g["namespace"], g["workload"]): g for g in groups}
    order = {key: i for i, key in enumerate(wrong)}  # worst first, as What's wrong now ranks them
    for w in sorted(k.get("workload_rows") or [], key=lambda w: order.get((w["namespace"], w["workload"]), len(order))):
        g = wrong.get((w["namespace"], w["workload"]))
        key, h = (w["namespace"], w["workload"]), hpas.get((w["namespace"], w["workload"]))
        rows.append([w["namespace"], w.get("kind") or w["workload"].split("/")[0], w["workload"].split("/", 1)[-1],
                     "–" if w.get("desired") is None else f"{w.get('ready') or 0}/{w['desired']}",
                     f"{h['min']}–{h['max']}" if h else "none", str(h["current"]) if h else "–",
                     aks_checks.at_max_text(h.get("at_max"), h.get("at_max_since")) if h else "–",
                     _rollout(rolled.get(key)),
                     SEVERITY_STATUS.get(g["severity"], "info") if g else "healthy",
                     "; ".join(s["text"] for s in g["signals"]) if g else "–", str(w.get("setup") or 0)])
    note = "" if k.get("available") else f"Kubernetes API not read: {k.get('reason') or 'no reason given'}."
    return _section("Workloads", ["Namespace", "Kind", "Workload", "Ready", "HPA (min–max)", "HPA now", "At max", "Rolled out",
                                  "Status", "What's wrong now", "Setup advice"], rows, note=note, status_column=8)


def _week(k, hpas, week):
    by_name = {(r["namespace"], r["workload"]): r for r in week.get("workloads") or []}
    at_max_share = {(r["namespace"], r["hpa"]): r.get("at_max_percent") for r in week.get("hpas") or []}
    rows = []
    for w in k.get("workload_rows") or []:
        if w.get("kind") == "CronJob":
            continue
        name = w["workload"].split("/", 1)[-1]
        h, r = hpas.get((w["namespace"], w["workload"])), by_name.get((w["namespace"], name), {})
        share = at_max_share.get((w["namespace"], h["name"])) if h else None
        rows.append([w["namespace"], name, f"{h['current']} of {h['max']}" if h else "no HPA", _pct(share),
                     _pct(w.get("memory_of_request")), _pct(r.get("max_of_limit")),
                     "–" if r.get("restarts") is None else str(r["restarts"]), "–" if r.get("oom_pods") is None else str(r["oom_pods"]),
                     _caps(w.get("runtime_caps"))])
    note = f"The last 7 days from {week['source']}." if week.get("found") else f"No 7-day source: {week.get('reason') or ''}"
    return _section("Memory & scaling", ["Namespace", "Workload", "Replicas (HPA)", "Time at max (7 d)", "Memory now, of reserved",
                                         "Memory peak, of limit (7 d)", "Restarts (7 d)", "Pods OOM-killed (7 d)", "Runtime memory cap"],
                    rows, note=note)


def to_doc(cluster_id, k, week, groups=(), now=None):
    when = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    hpas = {(h["namespace"], h["workload"]): h for h in k.get("hpas") or []}
    rolled = {(r["namespace"], r["workload"]): r for r in k.get("rollouts") or []}
    queries = [[q.get("label") or "", q.get("language") or "", (q.get("query") or "").replace("\n", " "), q.get("timespan") or ""]
               for q in week.get("queries") or []]
    return {"title": f"Workloads {cluster_id.rstrip('/').split('/')[-1]}", "subtitle": f"read {when}",
            "sections": [_workloads(k, hpas, rolled, groups), _week(k, hpas, week),
                         _section("Queries sent", ["Sent to", "Language", "Query", "Over"], queries)]}
