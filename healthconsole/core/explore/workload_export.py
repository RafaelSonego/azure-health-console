"""A workload's details as one export (Markdown, PDF, CSV through `tables`): what each tab shows, with the queries
sent, so the numbers can be checked against the monitoring tool. Times stay UTC, like every export."""
from datetime import datetime, timezone

from . import aks_checks

SEVERITY_STATUS = {"HIGH": "critical", "MEDIUM": "warning", "LOW": "info", "INFO": "info"}
GIB, MIB = 2**30, 2**20


def _cores(millicores):
    return "–" if millicores is None else f"{millicores / 1000:.2f} cores" if millicores >= 1000 else f"{round(millicores)}m"


def _mib(mib):
    return "–" if mib is None else f"{mib / 1024:.2f} GiB" if mib >= 1024 else f"{round(mib)} MiB"


def _bytes(value):
    return "–" if value is None else _mib(value / MIB)


def _pct(value):
    return "–" if value is None else f"{value}%"


def _section(heading, columns, rows, note="", status_column=None):
    out = {"heading": heading, "columns": columns, "rows": rows, "note": note}
    if status_column is not None:
        out["status_column"] = status_column
    return out


def _overview(d):
    o = d.get("overview") or {}
    rollout = o.get("rollout") or {}
    rows = [["Ready", f"{o.get('ready', 0)} of {o.get('desired', 0)}" + (f" ({o['updated']} on the latest version)" if o.get("updated") is not None else "")],
            ["Revision", o.get("revision") or "–"], ["Created", o.get("created") or "–"],
            ["Rollout strategy", (o.get("strategy") or {}).get("type") or "–"], ["Service account", o.get("service_account") or "–"],
            ["Images", ", ".join(i for i in o.get("images") or [] if i) or "–"],
            ["Last rollout", d.get("last_rollout") or "–"], ["Read from", d.get("source") or "the Kubernetes API"]]
    if rollout.get("reason"):
        rows.append(["Rollout state", f"{rollout['reason']}: {rollout.get('message') or ''}".strip()])
    return _section("Workload", ["Fact", "Value"], rows)


def _checks(d):
    rows = [[SEVERITY_STATUS.get(f["severity"], "info"), f["problem"] + (f" (container {f['container']})" if f.get("container") else ""),
             f.get("why") or "", f.get("action") or ""] for f in d.get("findings") or []]
    return _section("What the checks say", ["Status", "Problem", "Why", "What to do"], rows, status_column=0)


def _hpa(d):
    h = d.get("hpa")
    if not h:
        o = d.get("overview") or {}
        return [_section("Scaling", ["Fact", "Value"], [], note=f"No HPA: it runs a fixed {o.get('desired', 0)} replica(s).")]
    facts = [["HPA", h["name"]], ["Replicas", f"{h['current']} now, min {h['min']}, max {h['max']}"],
             ["Decided by", h.get("decides") or "no CPU or memory reading"],
             ["Pods that metric asks for", "–" if h.get("wants") is None else f"{h['wants']}" + (" (capped at max)" if h.get("limited") else "")],
             ["At its maximum", aks_checks.at_max_text(h.get("at_max"), h.get("at_max_since"))], ["Last scaled", h.get("last_scale") or "–"]]
    metrics = [[m["resource"], f"{m['target']}{'% of request' if m['type'] == 'Utilization' else ''}",
                "–" if m.get("current") is None else f"{m['current']}{'%' if m['type'] == 'Utilization' else ''}",
                "–" if m.get("asks") is None else str(m["asks"])] for m in h.get("metrics") or []]
    conditions = [[c.get("type") or "", c.get("status") or "", c.get("reason") or "", c.get("message") or "", c.get("lastTransitionTime") or ""]
                  for c in h.get("conditions") or []]
    return [_section(f"Scaling: HPA {h['name']}", ["Fact", "Value"], facts),
            _section("HPA metrics", ["Metric", "Target", "Now", "Pods it asks for"], metrics),
            _section("HPA conditions", ["Condition", "Status", "Reason", "Kubernetes says", "Since"], conditions)]


def _containers(d):
    rows = []
    for c in d.get("containers") or []:
        cpu, mem = c.get("cpu") or {}, c.get("memory") or {}
        rows.append([c["name"] + (" (sidecar)" if c.get("sidecar") else ""), _cores(cpu.get("request")), _cores(cpu.get("limit")),
                     f"{_cores(cpu.get('used'))} ({_pct(cpu.get('of_request'))} of request)" if cpu.get("used") is not None else "–",
                     _mib(mem.get("request")), _mib(mem.get("limit")),
                     f"{_mib(mem.get('used'))} ({_pct(mem.get('of_request'))} of request, {_pct(mem.get('of_limit'))} of limit)"
                     if mem.get("used") is not None else "–"])
    note = "" if d.get("usage_live") else "No live use: metrics-server didn't answer."
    columns = ["Container", "CPU request", "CPU limit", "CPU used (average per pod)", "Memory request", "Memory limit", "Memory used (average per pod)"]
    return _section("Containers: requests against use (now)", columns, rows, note=note)


def _pods(d):
    def used(p, what, text):
        use = (p.get("use") or {}).get(what)
        if not use:
            return "–"
        shares = [f"{use['used'] / use[of]:.0%} of {of}" for of in ("request", "limit") if use[of]]
        return f"{text(use['used'])} ({', '.join(shares) or 'no request or limit'})"

    rows = [[p["pod"], used(p, "cpu", _cores), used(p, "memory", _mib), p.get("node") or "", p.get("pool") or "", p.get("zone") or "", p.get("phase") or "",
             f"{p.get('ready', 0)}/{p.get('containers', 0)}", str(p.get("restarts", 0)), p.get("started") or ""] for p in d.get("pods") or []]
    return _section(f"Pods ({len(rows)})", ["Pod", "CPU now", "Memory now", "Node", "Pool", "Zone", "Phase", "Ready", "Restarts", "Started"], rows)


def _history(h):
    usage = (h or {}).get("usage") or {}
    rows = []
    for c in usage.get("containers") or []:
        cpu, mem = c.get("cpu") or {}, c.get("memory") or {}
        core = lambda v: "–" if v is None else f"{v:.3f} cores" if v < 1 else f"{v:.2f} cores"  # noqa: E731
        rows.append([c["container"], core(cpu.get("p95")), core(cpu.get("p99")), core(cpu.get("max_7d")), core(cpu.get("max_30d")),
                     _bytes(mem.get("p95")), _bytes(mem.get("p99")), _bytes(mem.get("max_7d")), _bytes(mem.get("max_30d"))])
    note = f"From {usage.get('source') or 'nowhere'}; raw samples, not hourly averages." + (f" {usage['reason']}" if usage.get("reason") else "")
    return _section("CPU and memory over time", ["Container", "CPU p95, 7 d", "CPU p99, 7 d", "CPU max, 7 d", "CPU max, 30 d", "Memory p95, 7 d",
                                                 "Memory p99, 7 d", "Memory max, 7 d", "Memory max, 30 d"], rows, note=note)


def _needed(h):
    rows = []
    for resource, n in ((h or {}).get("needed") or {}).items():
        size = (lambda v: f"{v:.2f} cores") if resource == "cpu" else _bytes
        rows.append([resource, f"{size(n['peak'])} ({n['basis']})", f"{n['target']}%", size(n["need"])])
    return _section("Requests its HPA targets need", ["Metric", "Peak per pod", "HPA target", "Request needed"], rows,
                    note="The pod request at which the peak sits exactly at the HPA's target.")


def _runtime(h):
    r = (h or {}).get("runtime") or {}
    if not r.get("found"):
        return _section("Runtime memory", ["Fact", "Value"], [], note=r.get("reason") or "Not read.")
    names = [("heap_used", "Heap used"), ("heap_committed", "Heap committed"), ("heap_max", "Heap max"),
             ("non_heap_used", "Non-heap used"), ("process", "Process memory")]
    rows = [[label, _mib(r.get(key))] for key, label in names if r.get(key) is not None]
    daily = [v for _, v in r.get("heap_daily") or [] if v is not None]
    if daily:
        rows.append(["Heap used per day, 30 d", f"{_mib(min(daily))} to {_mib(max(daily))}"])
    return _section("Runtime memory", ["Fact", "Value"], rows, note=f"App {r.get('app')} in {r.get('source')}.")


def _memory(m):
    if not (m or {}).get("found"):
        return _section("Memory over 7 days, pod by pod", ["Pod"], [], note=(m or {}).get("reason") or "Not read.")
    rows = [[p["pod"], "before these 7 days" if p.get("before_window") else p.get("started") or "", _mib(p.get("now_mib")),
             _mib(p.get("peak_mib")), "–" if p.get("growth_mib_h") is None else f"{p['growth_mib_h']:+} MiB/h",
             str(p.get("restarts", 0)), str(p.get("oom", 0))] for p in m.get("pods") or []]
    growth = m.get("median_growth_mib_h")
    note = (f"From {m.get('source')}; each point is an hourly average, so a spike shorter than an hour reads lower (see the maximum "
            f"above). Median growth {'–' if growth is None else f'{growth:+} MiB/h'} across {len(rows)} pod(s).")
    return _section("Memory over 7 days, pod by pod", ["Pod", "Started", "Memory now", "Highest hourly average", "Growth", "Restarts",
                                                       "OOM kills"], rows, note=note)


def _incident(i):
    if not (i or {}).get("found"):
        return _section("What happened, pod by pod", ["Pod"], [], note=(i or {}).get("reason") or "Not read.")
    peak = lambda p, what, text: f"{text(p[what]['value'])} at {p[what]['at']}" if p[what]["at"] else "–"  # noqa: E731
    rows = [[p["pod"], peak(p, "cpu_peak", _cores), peak(p, "memory_peak", _mib), str(sum(n for _, n in p["restarts"])), str(len(p["oom"]))]
            for p in i["pods"]]
    running = [n for _, n in i["running"]]
    note = f"From {i['source']}, {i['start']} to {i['end']}, {i['step']} min a step. Pods running: {min(running)} to {max(running)}."
    return _section("What happened, pod by pod", ["Pod", "Highest CPU", "Highest memory", "Restarts", "OOM kills"], rows, note=note)


WRITE = {"cpu": _cores, "memory": _mib, "ms": lambda v: f"{v:,.0f} ms", "percent": lambda v: f"{v}%",
         "number": lambda v: f"{v:,.0f}" if v >= 100 else f"{v:g}"}


def _compared(i, served):
    """What happened against the other time: one row per fact, requests first."""
    then = i.get("then") if i else None
    if not then:
        return []
    if not then["found"]:
        return [_section("Compared with another time", ["Fact"], [], note=f"{then['start']} to {then['end']}: {then['reason']}")]
    write = lambda r, side: "–" if r[side] is None else WRITE[r["unit"]](r[side])  # noqa: E731
    rows = [[r["label"], write(r, "now"), write(r, "then"), "–" if r["change"] is None else f"{r['change']:+}%"]
            for r in [*((served or {}).get("rows") or []), *(then.get("rows") or [])]]
    note = f"{i['start']} to {i['end']}, against {then['start']} to {then['end']}. {then.get('both', 0)} pod(s) ran in both."
    if (served or {}).get("then_reason"):
        note += f" Requests not compared: {served['then_reason']}"
    return [_section("Compared with another time", ["Fact", "This time", "Compared with", "Change"], rows, note=note)]


def _scaled(s):
    if not s or not s["found"]:
        return []
    note = (f"From {s['source']}. At its maximum for about {s['at_max_minutes']} minutes; asked for more pods than ran for about "
            f"{s['waiting_minutes']}.")
    return [_section("Its HPA over that time: changes", ["When", "What", "From", "To"],
                     [[c["at"], c["what"], str(c["before"]), str(c["after"])] for c in s["changes"]], note=note)]


def _queries(h, m, i, *more):
    sent = [*(((h or {}).get("usage") or {}).get("queries") or []), *(((h or {}).get("runtime") or {}).get("queries") or []),
            *((m or {}).get("queries") or []), *((i or {}).get("queries") or []),
            *(q for part in more for q in (part or {}).get("queries") or [])]
    rows = [[q.get("label") or "", q.get("language") or "", (q.get("query") or "").replace("\n", " "), q.get("timespan") or ""] for q in sent]
    return _section("Queries sent", ["Sent to", "Language", "Query", "Over"], rows)


def to_doc(workload, detail, history, memory, incident=None, now=None, served=None, scaled=None):
    when = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    if detail.get("available"):
        kube = [_overview(detail), _checks(detail), *_hpa(detail), _containers(detail), _pods(detail)]
    else:  # the monitoring parts still stand on their own
        kube = [_section("Kubernetes API", ["Fact", "Value"], [], note=f"Not read: {detail.get('reason') or 'no reason given'}. The overview, "
                         "checks, HPA, containers and pods need it; what follows comes from Container Insights or the monitoring tool.")]
    sections = [*kube, _history(history), _needed(history), _runtime(history), _memory(memory),
                *([_incident(incident)] if incident else []), *_compared(incident, served), *_scaled(scaled),
                _queries(history, memory, incident, served, scaled)]
    return {"title": f"{workload['kind']} {workload['namespace']}/{workload['name']}",
            "subtitle": f"Cluster {workload['cluster_id'].rstrip('/').split('/')[-1]} · read {when}", "sections": sections}
