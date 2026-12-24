"""Logic Apps' Details. A Consumption workflow: its runs that failed and which action failed, and the API connections
it uses. An API connection: whether it can sign in and which workflows use it. A Standard app: its workflows' runs
from Azure Monitor. Run inputs and outputs are never read: they can hold business data."""
import re
from datetime import datetime, timedelta, timezone

from .. import ids
from ..arm import kql_list, kql_string
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, ago, fact, moment, split_counts
from .scale_rules import plural

RUNS_READ, RUN_DETAILS, SHOWN = 50, 3, 20
CONNECTED = ("Connected", "Ready")
SCOPE_FAILED = "ActionFailed"  # a scope or loop whose inner action failed: the inner one says why
WORKFLOWS = "microsoft.logic/workflows"


def workflow(client, row, tolerant):
    """Runs (last 24 hours), Its connections, How it starts."""
    p = row.get("properties") or {}
    reads = Reads(client, row, tolerant, window=timedelta(hours=24))
    since = (reads.now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    connections = _used(p)
    runs, states = Reads.all(
        lambda: reads.get(f"{row['id']}/runs", unreadable={"value": None},
                          params={"$top": RUNS_READ, "$filter": f"startTime ge {since}"}).get("value", []),
        lambda: reads.query(connection_query(connections)) if connections else [])
    failed = [r for r in runs or [] if (r.get("properties") or {}).get("status") == "Failed"]
    actions = Reads.all(*[lambda r=r: _failed_action(reads, r) for r in failed[:RUN_DETAILS]])
    return [_runs(p, runs, failed, actions, reads.now), _connections(p, connections, states), _starts(p)]


def _used(p):
    """{connection ID, lower case: the name the workflow calls it}."""
    value = ((p.get("parameters") or {}).get("$connections") or {}).get("value") or {}
    return {ids.normalise(v.get("connectionId")): k for k, v in value.items() if (v or {}).get("connectionId")}


def connection_query(connection_ids):
    return (f"Resources | where type =~ 'microsoft.web/connections' and tolower(id) in ({kql_list(connection_ids)})"
            " | project id = tolower(id), name, properties")


def _failed_action(reads, run):
    """(action name, error words) of the innermost failed action in a run; (None, None) when unreadable."""
    found = reads.get(f"{run['id']}/actions", params={"$filter": "status eq 'Failed'"}).get("value") or []
    if not found:
        return None, None
    inner = [a for a in found if (a.get("properties") or {}).get("code") != SCOPE_FAILED] or found
    action = inner[0]
    return action.get("name"), _why((action.get("properties") or {}))


def _why(p):
    """An action's error in a line: its own message, else the last retry's."""
    error = p.get("error") or {}
    retry = (p.get("retryHistory") or [{}])[-1]
    nested = ((retry.get("error") or {}).get("error") or retry.get("error") or {})
    text = nested.get("message") or error.get("message") or p.get("code") or ""
    return " ".join(str(text).split())[:300]


def _runs(p, runs, failed, actions, now):
    title = "Runs, last 24 hours"
    facts = []
    if p.get("state") == "Disabled":
        facts.append(fact("State", "turned off: its trigger doesn't fire and nothing runs"))
    if runs is None:
        return {"title": title, "facts": facts + [fact("Runs", "not readable")]}
    newest = (runs[0].get("properties") or {}) if runs else {}
    still = newest.get("status") == "Failed"
    if failed:
        last = moment((failed[0].get("properties") or {}).get("startTime"))
        facts.append(fact("Failed runs", f"{len(failed)} of {len(runs)}{'+' if len(runs) >= RUNS_READ else ''}, the last "
                                         f"{ago(last, now)}" + (", and the newest run failed" if still else ", it worked since"),
                          WARNING if still else None))
        for run, (action, why) in zip(failed, actions):
            when = moment((run.get("properties") or {}).get("startTime"))
            facts.append(fact(f"Run {ago(when, now)}", f"action {action} failed" + (f": {why}" if why else "") if action
                              else (run.get("properties") or {}).get("error", {}).get("message") or "failed"))
    elif runs:
        facts.append(fact("Runs", f"{plural(len(runs), 'run')}, none failed", HEALTHY))
    else:
        facts.append(fact("Runs", "none"))
    return {"title": title, "facts": facts, "note": (
        f"From Azure: its runs started in the last 24 hours (up to {RUNS_READ}), and for the newest {RUN_DETAILS} that "
        "failed, the action that failed and its error. Yellow while the newest run failed. Inputs and outputs aren't read.")}


def connection_status(p):
    """(status, Azure's reason in a line) of an API connection."""
    status = p.get("overallStatus") or next((s.get("status") for s in p.get("statuses") or []), None) or "unknown"
    error = next(((s.get("error") or {}) for s in p.get("statuses") or [] if s.get("error")), {})
    return status, _reason(error.get("message") or error.get("code") or "")


def _reason(message):
    """Azure's message without its correlation IDs and timestamps: the first sentence and the sign-in error code."""
    first = re.split(r"\.\s+(?:Correlation Id|UTC TimeStamp)", message)[0].rstrip(".")
    code = re.search(r"AADSTS\d+: [^.]+", message)
    return first + (f" ({code.group(0)})" if code else "") if first else ""


def _connections(p, used, states):
    title = f"Its connections ({len(used)})"
    if states is None:
        return {"title": title, "facts": [fact("Connections", "not readable")]}
    by_id = {s["id"]: s for s in states}
    running = p.get("state") == "Enabled"
    facts = []
    for connection_id, name in sorted(used.items(), key=lambda x: x[1].lower()):
        found = by_id.get(connection_id)
        if not found:
            facts.append(fact(name, "not found: deleted, or in a subscription you can't read", CRITICAL if running else None))
            continue
        status, why = connection_status(found.get("properties") or {})
        ok = status in CONNECTED
        facts.append(fact(name, status + (f": {why}" if why and not ok else ""),
                          HEALTHY if ok else CRITICAL if running else None))
    return {"title": title, "facts": facts or [fact("Connections", "none")], "note": (
        "From Azure: the API connections it signs in to other services with. Red when one can't sign in and the "
        "workflow is on: every action through it fails. Fix it by signing in again on the connection.")}


def _every(trigger):
    """", every 1 day": Azure's evaluated schedule first, since the defined one may be parameters ("@parameters(...)")."""
    recurrence = trigger.get("evaluatedRecurrence") or trigger.get("recurrence") or {}
    frequency, interval = recurrence.get("frequency"), recurrence.get("interval")
    if not frequency:
        return ""
    if any(str(v).startswith("@") for v in (frequency, interval)):
        return ", on a schedule set by the workflow's parameters"
    return f", every {plural(interval or 1, str(frequency).lower())}"


def _starts(p):
    triggers = ((p.get("definition") or {}).get("triggers") or {})
    facts = []
    for name, trigger in triggers.items():  # only the type and schedule: inputs can carry values
        facts.append(fact(name, f"{trigger.get('type') or 'trigger'}{_every(trigger)}"))
    return {"title": "How it starts", "facts": facts or [fact("Trigger", "none")]}


def connection(client, row, tolerant):
    """An API connection: Status, Used by."""
    status, why = connection_status(row.get("properties") or {})
    users = Reads(client, row, tolerant).query(
        f"Resources | where type =~ '{WORKFLOWS}'"
        f" | where tolower(tostring(properties.parameters['$connections'])) contains {kql_string(ids.normalise(row['id']))}"
        " | project id, name, state = tostring(properties.state)")
    running = [u for u in users or [] if u.get("state") == "Enabled"]
    ok = status in CONNECTED
    colour = HEALTHY if ok else CRITICAL if running else None
    p = row.get("properties") or {}
    facts = [fact("Status", status + (f": {why}" if why and not ok else ""), colour),
             fact("Connects to", (p.get("api") or {}).get("displayName") or (p.get("api") or {}).get("name")),
             fact("Changed", ago(moment(p.get("changedTime")), datetime.now(timezone.utc)))]
    if users is None:
        used = [fact("Workflows", "not readable")]
    elif not users:
        used = [fact("Workflows", "no Consumption workflow uses it. A Standard Logic App keeps its connections in its "
                                  "own files, which aren't read" + ("" if ok else ": if nothing uses it, it is left over"))]
    else:
        used = [fact(u["name"], "on" if u.get("state") == "Enabled" else "turned off") for u in users[:SHOWN]]
    status_section = {"title": "Connection", "facts": facts, "note": (
        "From Azure: whether the connection can sign in to its service. Red when it can't and a workflow that's on "
        "uses it; without colour when nothing running uses it. Fix it by signing in again on the connection.")}
    return [status_section, {"title": f"Used by ({len(users or [])})", "facts": used}]


def standard(reads, row):
    """A Standard Logic App's workflows' runs over 24 hours, from Azure Monitor (by workflow and status)."""
    reads = Reads(reads.client, row, reads.tolerant, now=reads.now, window=timedelta(hours=24))
    series = reads.series("WorkflowRunsCompleted", "Total", "PT1H", "workflowName eq '*' and status eq '*'", top=50,
                          refused=None)
    if series is None:
        return {"title": "Workflow runs, last 24 hours", "facts": [fact("Runs", "not readable")]}
    newest = max((moment(t) for s in series for t, _ in s["points"]), default=None, key=lambda m: m or reads.now)
    day, recent = split_counts(series, ("workflowname", "status"), newest or reads.now, keep_case=True)
    names = sorted({k[0] for k in day})
    facts = []
    for name in names:
        failed, worked = day.get((name, "Failed"), 0), day.get((name, "Succeeded"), 0)
        if failed:
            now_failing = recent.get((name, "Failed"), 0) and not recent.get((name, "Succeeded"), 0)
            facts.append(fact(name, f"{failed:,.0f} failed, {worked:,.0f} succeeded" + (
                ", failing in the last hour" if now_failing else ""), WARNING if now_failing else None))
    ran = sum(day.values())
    if not facts:
        facts.append(fact("Runs", f"{ran:,.0f} across {plural(len(names), 'workflow')}, none failed", HEALTHY) if ran
                     else fact("Runs", "none"))
    facts.sort(key=lambda f: f["status"] != WARNING)
    return {"title": "Workflow runs, last 24 hours", "facts": facts, "note": (
        "From Azure Monitor: each workflow's finished runs. Yellow when runs failed in the newest hour and none worked. "
        "Which action failed is in the app's run history, which this console doesn't read.")}
