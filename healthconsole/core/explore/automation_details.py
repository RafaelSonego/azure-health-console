"""An Automation account's Details: runbooks that can't run, jobs that failed in 30 days, schedules and webhooks that
stopped or are about to stop starting them, and whether its hybrid workers still check in. Lists only: never job
output, exceptions or parameters, webhook URLs, or variable, credential and connection values."""
from collections import Counter
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, INFO, WARNING
from .details_parts import Reads, ago, expiry_fact, fact, moment
from .scale_rules import DAYS, plural

JOB_DAYS = 30
JOB_PAGES = 5
FAILED = {"Failed": "failed", "Suspended": "suspended"}  # the filter allows no "or": one read each
SHOWN = 10
RECENT_FAILURE = timedelta(hours=24)
CALLED_LATELY = timedelta(days=45)
WORKER_SILENT = timedelta(hours=2)
RUNTIMES = {"PowerShell": "PowerShell 5.1", "PowerShell7": "PowerShell 7.1", "PowerShell72": "PowerShell 7.2",
            "Python2": "Python 2.7", "Python3": "Python 3.8", "PowerShellWorkflow": "PowerShell Workflow",
            "GraphPowerShell": "graphical PowerShell", "GraphPowerShellWorkflow": "graphical PowerShell Workflow",
            "Script": "script"}
ENDED = {"Completed": "completed", "Running": "is running", "Stopped": "was stopped", "Queued": "is queued"}
# Azure retires runtimes without saying so in the account's data, so the console can't tell which are retired.
RUNTIME_CHECK = ("Check whether any was retired in Microsoft's Azure Automation runtime retirement list: a runbook on a "
                 "retired runtime is no longer supported")
UNITS = {"Minute": "minute", "Hour": "hour", "Day": "day", "Week": "week", "Month": "month"}


def sections(client, row, tolerant):
    """Runbooks, failed jobs, schedules, webhooks, certificates and hybrid worker groups, read side by side."""
    reads = Reads(client, row, tolerant)
    since = (reads.now - timedelta(days=JOB_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runbooks, schedules, links, hooks, certificates, groups, *failed = Reads.all(
        *[lambda child=child: reads.list(f"{reads.id}/{child}")[0]
          for child in ("runbooks", "schedules", "jobSchedules", "webhooks", "certificates", "hybridRunbookWorkerGroups")],
        *[lambda status=status: reads.list(f"{reads.id}/jobs", JOB_PAGES, unreadable=None, params={
            "$filter": f"properties/startTime ge {since} and properties/status eq '{status}'"}) for status in FAILED])
    starters = _starters(links, hooks)
    used_groups = {(x.get("properties") or {}).get("runOn") for x in links + hooks} - {None, ""}
    out = [_runbooks(runbooks, starters), _jobs(reads, failed), _schedules(schedules, links, runbooks, reads.now),
           _webhooks(hooks, reads.now)]
    if certificates:
        out.append(_certificates(certificates))
    if groups:
        out.append(_workers(reads, groups, used_groups))
    return out


def _starters(links, hooks):
    """{runbook name: ["schedule X", "webhook Y"]}: what starts each runbook on its own."""
    found = {}
    for kind, items, name_of in (("schedule", links, lambda p: (p.get("schedule") or {}).get("name")),
                                 ("webhook", hooks, lambda p: None)):
        for item in items:
            p = item.get("properties") or {}
            runbook = (p.get("runbook") or {}).get("name")
            if runbook:
                found.setdefault(runbook, []).append(f"{kind} {name_of(p) or item.get('name')}")
    return found


def _runtime(p):
    named = (p.get("runtimeEnvironment") or "")
    return named.replace("-", " ") if named else RUNTIMES.get(p.get("runbookType"), p.get("runbookType") or "–")


def _runbooks(runbooks, starters):
    """Published, never published (yellow when a schedule or webhook starts it), draft changes, runtimes."""
    by_state = {}
    for r in runbooks:
        by_state.setdefault((r.get("properties") or {}).get("state"), []).append(r.get("name"))
    facts = [fact("Published", str(len(by_state.get("Published", []))))]
    never = sorted(by_state.get("New", []))
    for name in [n for n in never if n in starters]:
        facts.append(fact(name, f"never published, yet {', '.join(starters[name])} starts it: Azure has nothing to "
                                "run, so each start fails", WARNING))
    idle = [n for n in never if n not in starters]
    if idle:
        facts.append(fact("Never published", f"{len(idle)}, drafts nothing starts: {_names(idle)}"))
    drafts = sorted(by_state.get("Edit", []))
    if drafts:
        facts.append(fact("Changes not published", f"{len(drafts)}, which still run their published version: "
                                                   f"{_names(drafts)}"))
    runtimes = Counter(_runtime(r.get("properties") or {}) for r in runbooks)
    if runtimes:
        facts.append(fact("Runtimes", ", ".join(f"{k}: {v}" for k, v in runtimes.most_common())
                          + f". {RUNTIME_CHECK}", INFO))
    alone = sorted(n for n in by_state.get("Published", []) if n not in starters)
    if alone:
        facts.append(fact("No schedule or webhook", f"{len(alone)}, started by hand, by another runbook or by another "
                                                    f"tool: {_names(alone)}"))
    return {"title": f"Runbooks ({len(runbooks)})", "facts": facts, "note": (
        "From Azure. A job runs a runbook's published version: one never published can't run, and draft changes "
        "aren't live until published.")}


def _names(names, shown=5):
    return ", ".join(names[:shown]) + (f" and {len(names) - shown} more" if len(names) > shown else "")


def _jobs(reads, failed):
    """Failed and suspended jobs in 30 days by runbook; yellow when the runbook's latest job is still one of them."""
    title = f"Jobs that failed, last {JOB_DAYS} days"
    if any(x is None for x in failed):
        return {"title": title, "facts": [fact("Jobs", "not readable")]}
    jobs = [j for items, _ in failed for j in items]
    more = any(m for _, m in failed)
    by_runbook = {}
    for j in jobs:
        p = j.get("properties") or {}
        by_runbook.setdefault((p.get("runbook") or {}).get("name") or "–", []).append(p)
    ranked = sorted(by_runbook.items(), key=lambda x: max(str(p.get("startTime")) for p in x[1]), reverse=True)
    latest = Reads.all(*[lambda name=name: _latest_job(reads, name) for name, _ in ranked[:SHOWN]])
    facts = [_failed_fact(name, items, found, reads.now) for (name, items), found in zip(ranked, latest)]
    if len(ranked) > SHOWN:
        facts.append(fact("More", f"{len(ranked) - SHOWN} other runbooks"))
    count = f"{len(jobs)}{' or more' if more else ''}"
    return {"title": f"{title} ({count})" if jobs else title,
            "facts": facts or [fact("Failed jobs", f"none in {JOB_DAYS} days", HEALTHY)], "note": (
                "From Azure: failed, or suspended (stopped by an error, waiting). Why is in the job's output and "
                "exceptions, which the console doesn't read as they can carry values: open the job in the portal.")}


def _latest_job(reads, runbook):
    """The runbook's newest job (Azure lists newest first), or None when unreadable."""
    items, _ = reads.list(f"{reads.id}/jobs", 1, unreadable=(None, False),
                          params={"$filter": f"properties/runbook/name eq '{runbook.replace(chr(39), chr(39) * 2)}'"})
    return (items or [{}])[0].get("properties") if items is not None else None


def _failed_fact(name, items, latest, now):
    """Yellow while it's still failing: its latest job failed, or a job failed in the last 24 h."""
    newest = max(items, key=lambda p: str(p.get("startTime")))
    counts = ", ".join(f"{plural(n, 'job')} {word}" for status, word in FAILED.items()
                       if (n := sum(p.get("status") == status for p in items)))
    where = f" on hybrid worker group {newest['runOn']}" if newest.get("runOn") else ""
    text = f"{counts}, the latest {ago(moment(newest.get('startTime')), now)}{where}"
    if latest and latest.get("status") in FAILED:
        return fact(name, f"{text}; its latest job {FAILED[latest['status']]} too", WARNING)
    day = sum(1 for p in items if (moment(p.get("startTime")) or now - RECENT_FAILURE) > now - RECENT_FAILURE)
    then = (f"its latest job, {ago(moment(latest.get('startTime')), now)}, "
            f"{ENDED.get(latest.get('status'), (latest.get('status') or 'unknown').lower())}" if latest
            else "its latest job isn't readable")
    if day:
        return fact(name, f"{text}; it fails on and off: {then}, but {day} failed in the last 24 h", WARNING)
    return fact(name, f"{text}; {then}")


def _schedules(schedules, links, runbooks, now):
    """Each schedule that starts a runbook: when, next run; yellow when it's off or has ended."""
    by_name = {s.get("name"): s.get("properties") or {} for s in schedules}
    states = {r.get("name"): (r.get("properties") or {}).get("state") for r in runbooks}
    facts = []
    for link in links:
        p = link.get("properties") or {}
        schedule, runbook = (p.get("schedule") or {}).get("name"), (p.get("runbook") or {}).get("name")
        facts.append(_schedule_fact(schedule, runbook, by_name.get(schedule), states.get(runbook), now))
    facts.sort(key=lambda f: (f["status"] is None, f["label"]))
    shown = facts[:SHOWN] + ([fact("More", f"{len(facts) - SHOWN} other schedule links")] if len(facts) > SHOWN else [])
    linked = {((x.get("properties") or {}).get("schedule") or {}).get("name") for x in links}
    unused = sorted(n for n in by_name if n not in linked)
    if unused:
        shown.append(fact("Schedules that start nothing", f"{len(unused)}: {_names(unused)}"))
    return {"title": f"Schedules ({plural(len(links), 'link')} to runbooks)",
            "facts": shown or [fact("Schedules", "none")]}


def _schedule_fact(schedule, runbook, p, state, now):
    label = f"{schedule} → {runbook}"
    if p is None:
        return fact(label, "the schedule isn't listed: deleted, so nothing starts the runbook", WARNING)
    ends = moment(p.get("expiryTime"))
    if ends and ends < now:
        return fact(label, f"ended on {ends.date().isoformat()}: {runbook} no longer runs on it", WARNING)
    if not p.get("isEnabled"):
        return fact(label, f"off: {runbook} doesn't run on it", WARNING, setting=True)
    next_run = str(p.get("nextRun") or "")[:16].replace("T", " ")
    zone = f" ({p['timeZone']})" if p.get("timeZone") else ""
    return fact(label, f"{_every(p)}, next {next_run or '–'}{zone}" + (", runbook never published" if state == "New"
                                                                       else ""))


def _every(p):
    """"every day", "every 2 hours", "every week on Mon, Fri", "once"."""
    frequency, interval = p.get("frequency"), p.get("interval") or 1
    if frequency == "OneTime" or frequency not in UNITS:
        return "once"
    text = "every " + (UNITS[frequency] if str(interval) == "1" else plural(interval, UNITS[frequency]))
    advanced = p.get("advancedSchedule") or {}
    if advanced.get("weekDays"):
        text += " on " + ", ".join(DAYS.get(d, d) for d in advanced["weekDays"])
    if advanced.get("monthDays"):
        text += " on day " + ", ".join(str(d) for d in advanced["monthDays"])
    return text


def _webhooks(hooks, now):
    """Each webhook's runbook, expiry and last call: red when it expired while still being called."""
    facts = [_webhook_fact(h.get("name"), h.get("properties") or {}, now) for h in hooks]
    order = {CRITICAL: 0, WARNING: 1}
    facts.sort(key=lambda f: (order.get(f["status"], 2), f["value"]))
    shown = facts[:SHOWN] + ([fact("More", f"{len(facts) - SHOWN} other webhooks")] if len(facts) > SHOWN else [])
    return {"title": f"Webhooks ({len(hooks)})", "facts": shown or [fact("Webhooks", "none")], "note": (
        "From Azure: what each starts, when it expires and when it was last called (never its URL). After it expires, "
        "calls to it fail. Coloured only when it was called in the 45 days before (or since it expired): yellow "
        "within 30 days of expiring, red within 7 or once expired.")}


def _webhook_fact(name, p, now):
    """Its expiry colours it only while something still calls it (within 45 days): otherwise expiring breaks nothing."""
    runbook = (p.get("runbook") or {}).get("name") or "–"
    called = moment(p.get("lastInvokedTime"))
    last = f"; last called {ago(called, now)}" if called else "; never called"
    if not p.get("isEnabled"):
        return fact(name, f"starts {runbook}; off: calls to it are refused{last}")
    ends = moment(p.get("expiryTime"))
    lately = called is not None and (ends if ends and ends < now else now) - called < CALLED_LATELY
    if ends and ends < now:
        return fact(name, f"starts {runbook}; expired on {ends.date().isoformat()}"
                          f"{': calls to it fail' if lately else ''}{last}", CRITICAL if lately else None)
    found = expiry_fact(name, p.get("expiryTime"), prefix=f"starts {runbook}; expires ")
    return {**found, "value": found["value"] + last, "status": found["status"] if lately else None}


def _certificates(certificates):
    return {"title": f"Certificates ({len(certificates)})", "facts": [
        expiry_fact(c.get("name"), (c.get("properties") or {}).get("expiryTime"), prefix="expires ")
        for c in certificates]}


def _workers(reads, groups, used):
    """Each hybrid worker group: its workers' last check-in; red when a group jobs are sent to has none checking in."""
    workers = Reads.all(*[lambda g=g: reads.list(f"{g['id']}/hybridRunbookWorkers", unreadable=(None, False))[0]
                          for g in groups])
    facts = [_group_fact(g.get("name"), found, g.get("name") in used, reads.now) for g, found in zip(groups, workers)]
    return {"title": f"Hybrid worker groups ({len(groups)})", "facts": facts, "note": (
        "From Azure: jobs sent to a group run on its machines, which check in every few minutes. Yellow when one "
        f"hasn't for {int(WORKER_SILENT.total_seconds() // 3600)} h; red when none has and a schedule or webhook sends "
        "jobs there.")}


def _group_fact(name, workers, used, now):
    if workers is None:
        return fact(name, "workers not readable")
    if not workers:
        return fact(name, "no machines: jobs sent here wait and never run", CRITICAL if used else WARNING)
    seen = [(w.get("properties") or {}) for w in workers]
    silent = [p.get("workerName") or "–" for p in seen
              if not moment(p.get("lastSeenDateTime")) or now - moment(p.get("lastSeenDateTime")) > WORKER_SILENT]
    newest = max((moment(p.get("lastSeenDateTime")) for p in seen if moment(p.get("lastSeenDateTime"))), default=None)
    text = f"{plural(len(seen), 'machine')}, the latest check-in {ago(newest, now)}"
    if len(silent) == len(seen):
        return fact(name, f"{text}: none checking in, so jobs sent here don't run", CRITICAL if used else WARNING)
    if silent:
        return fact(name, f"{text}; not checking in: {_names(silent)}", WARNING)
    return fact(name, text, HEALTHY)
