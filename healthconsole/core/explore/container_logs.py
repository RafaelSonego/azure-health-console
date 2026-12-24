"""Why a container app's replicas or a job's runs failed, from its environment's system logs (Azure's own events:
crashes, failed probes, image pulls, no room): ContainerAppSystemLogs or, with the Log Analytics destination,
ContainerAppSystemLogs_CL. Never the console logs (the app's own output) and never a message's text: only Azure's
reason and an exit code."""
from ..arm import kql_string
from .details_parts import ago, fact, log_section, moment, workspace_rows

SHOWN = 30
CATEGORIES = {"containerappsystemlogs", "alllogs"}
NOT_SENT = "the environment's diagnostic settings don't send ContainerAppSystemLogs to a workspace"
# Azure's reason: (what happened, whose side). Most are Kubernetes' own event reasons.
REASONS = {"BackOff": ("a container keeps crashing, so Azure waits longer before each restart", "app"),
           "ContainerCrashing": ("a container keeps crashing", "app"),
           "ContainerTerminated": ("a container stopped", "app"), "ContainerExited": ("a container stopped", "app"),
           "Killing": ("Azure stopped a container (a failed probe, or a new revision replacing it)", "app"),
           "Unhealthy": ("a health probe failed: the app didn't answer it in time", "app"),
           "ProbeFailed": ("a health probe failed: the app didn't answer it in time", "app"),
           "ReplicaUnhealthy": ("a replica is unhealthy", "app"),
           "Failed": ("a container failed to start", None),
           "ErrImagePull": ("its image couldn't be pulled: a wrong name or tag, or no access to the registry", "settings"),
           "ImagePullBackOff": ("its image couldn't be pulled: a wrong name or tag, or no access to the registry", "settings"),
           "PullingImageFailed": ("its image couldn't be pulled: a wrong name or tag, or no access to the registry", "settings"),
           "FailedMount": ("a volume couldn't be mounted", "settings"),
           "VolumeMountFailure": ("a volume couldn't be mounted", "settings"),
           "FailedScheduling": ("no room in the environment to start a replica", "environment"),
           "KEDAScalerFailed": ("a scale rule couldn't read what it watches (its connection or permission)", "settings"),
           "ScaledObjectCheckFailed": ("a scale rule couldn't read what it watches (its connection or permission)", "settings"),
           "RevisionProvisioningError": ("the revision failed to deploy", "settings"),
           "BackoffLimitExceeded": ("a run failed after all its retries", "app"),
           "DeadlineExceeded": ("a run took longer than its time limit", "app")}
SIDES = {"app": "the app's own code", "settings": "how it's set up", "environment": "the environment's capacity"}
EXITS = {"OOMKilled": "killed for using all its memory", "137": "killed: out of memory, or stopped by Azure",
         "139": "crashed (segmentation fault)", "143": "stopped when asked to", "1": "the app exited with an error",
         "0": "the app exited by itself (a container must keep running)"}
FIRST = {"rev": "Revision", "app": "App or job"}
QUERY = """let hour = ago(1h);
union isfuzzy=true
    (ContainerAppSystemLogs | project TimeGenerated, app = ContainerAppName, job = JobName, rev = RevisionName,
        reason = Reason, kind = Type, msg = Log, n = toint(Count)),
    (ContainerAppSystemLogs_CL | project TimeGenerated, app = column_ifexists('ContainerAppName_s', ''),
        job = column_ifexists('JobName_s', ''), rev = column_ifexists('RevisionName_s', ''),
        reason = column_ifexists('Reason_s', ''), kind = column_ifexists('Type_s', ''), msg = column_ifexists('Log_s', ''),
        n = toint(column_ifexists('Count_d', real(1))))
| where kind =~ 'Warning' or (kind == '' and msg has_any ('fail', 'error', 'crash', 'terminated', 'backoff', 'unhealthy'))
| where {where}
| extend code = iff(msg has 'OOMKilled', 'OOMKilled', extract(@"exit code '?(\\d+)", 1, msg)), n = coalesce(n, 1)
| summarize n = sum(n), recent = sumif(n, TimeGenerated > hour), seen = max(TimeGenerated)
    by app = coalesce(app, job), rev, reason, code
| top {shown} by n"""


def query(app=None, job=None):
    """The KQL for one app's, one job's or (neither) the whole environment's events."""
    name = kql_string(app or job or "")
    where = (f"app =~ {name}" if app else f"job =~ {name} or app =~ {name}" if job else "true")
    return QUERY.format(where=where, shown=SHOWN)


def reason_words(reason, code=None):
    """(what happened, whose side) for Azure's reason, with the exit code in words; (its name, None) when unknown."""
    words, side = REASONS.get(reason or "", (reason or "an event Azure gave no reason for", None))
    if code:
        words = f"{words}: {EXITS.get(code, f'exit code {code}')}"
    return words, SIDES.get(side)


def section(env_reads, destination, title, first, wanted):
    """A section of the events `wanted` (query() arguments) from the environment's logs; `first`: "rev", "app" or None
    for the table's first column. Says why when the environment keeps no logs or they can't be read."""
    if destination in (None, "", "none"):
        return {"title": title, "facts": [fact("Logs", "not kept: the environment sends its logs nowhere, so there's no "
                                               "record of why", None)]}
    direct = destination == "log-analytics"  # sent by the environment itself: no diagnostic setting to check
    found = workspace_rows(env_reads, None if direct else CATEGORIES, query(**wanted), NOT_SENT)
    return log_section(title, found, fact("Azure's events", _none(destination)),
                       lambda rows: _events(rows, first, env_reads.now))


def _events(rows, first, now):
    columns = ([FIRST[first]] if first else []) + ["What happened", "Whose side", "Times (24 h)", "Last hour", "Last"]
    return {"facts": [fact("Latest", _latest(rows, first, now))], "note": (
        "From the environment's system logs in its workspace, the last 24 hours: Azure's own events (crashes, failed "
        "probes, image pulls, no room), with the exit code when a container stopped. Never the app's own output."),
        "table": {"columns": columns, "rows": [_row(r, first, now) for r in rows]}}


def _none(destination):
    if destination == "log-analytics":  # rows sent this way may not name the environment: say it can miss them
        return "none found through the environment; with the Log Analytics destination Azure may not link its events to it"
    return "none in 24 h: no crash, failed probe or image pull"


def _latest(rows, first, now):
    top = max(rows, key=lambda r: moment(r.get("seen")) or now.replace(year=2000))
    words, _ = reason_words(top.get("reason"), top.get("code"))
    where = f" ({top.get(first)})" if first and top.get(first) else ""
    return f"{words}{where}, {ago(moment(top.get('seen')), now)}"


def _row(r, first, now):
    words, side = reason_words(r.get("reason"), r.get("code"))
    return ([r.get(first) or None] if first else []) + [
        words, side, f"{r.get('n') or 0:,}", f"{r.get('recent') or 0:,}", ago(moment(r.get("seen")), now)]
