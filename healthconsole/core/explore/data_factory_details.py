"""A Data Factory's Details for an incident, from what Reader can see: which pipelines and activities failed in the
last 24 hours and why (Azure's failure type; the error itself from its activity log in a workspace), integration
runtimes with no node online, managed private endpoints not approved, triggers and the factory's limits. Linked
services aren't read: their settings can hold connection strings."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import (Reads, ago, counted, fact, limit_colour, log_section, moment, newest, peak, split_counts,
                            summed, workspace_rows)
from .scale_rules import plural

DAY = timedelta(hours=24)
SHOWN, LOGGED = 10, 20
REPOS = {"FactoryVSTSConfiguration": "Azure Repos", "FactoryGitHubConfiguration": "GitHub"}
# Azure's FailureType dimension: whose side the failure is on.
FAILURE = {"usererror": "the pipeline's settings or its data", "systemerror": "Azure's side",
           "badgateway": "a service it called"}
ENDPOINT = {"Approved": None, "Pending": WARNING, "Rejected": CRITICAL, "Disconnected": CRITICAL, "Failed": CRITICAL}
CPU_WARN = 80
CATEGORIES = {"activityruns", "alllogs"}
NOT_SENT = "the factory's diagnostic settings don't send ActivityRuns to a workspace"
QUERY = f"""union isfuzzy=true
  (ADFActivityRun | where Status == 'Failed' | project TimeGenerated, pipeline = PipelineName, activity = ActivityName,
     kind = ActivityType, code = tostring(ErrorCode), message = tostring(ErrorMessage)),
  (AzureDiagnostics | where Category == 'ActivityRuns' and column_ifexists('status_s', '') == 'Failed'
   | project TimeGenerated, pipeline = column_ifexists('pipelineName_s', ''), activity = column_ifexists('activityName_s', ''),
     kind = column_ifexists('activityType_s', ''), code = column_ifexists('errorCode_s', ''),
     message = column_ifexists('errorMessage_s', ''))
| summarize n = count(), seen = max(TimeGenerated), message = take_any(message) by pipeline, activity, kind, code
| top {LOGGED} by n"""


def sections(client, row, tolerant):
    """Runs, Why it failed (when something failed), Integration runtimes, Managed private endpoints, Triggers, Factory."""
    reads = Reads(client, row, tolerant, window=DAY)
    hour_start = reads.now - timedelta(hours=1)
    failed, worked, cancelled, activities, triggers_failed, nodes, cpu, queue, runtimes, endpoints, triggers, size = \
        Reads.all(lambda: reads.series("PipelineFailedRuns", "Total", "PT1H", "Name eq '*' and FailureType eq '*'"),
                  lambda: reads.series("PipelineSucceededRuns", "Total", "PT1H"),
                  lambda: reads.series("PipelineCancelledRuns", "Total", "PT1H"),
                  lambda: reads.series("ActivityFailedRuns", "Total", "PT1H",
                                       "PipelineName eq '*' and Name eq '*' and ActivityType eq '*' and FailureType eq '*'", 50),
                  lambda: reads.series("TriggerFailedRuns", "Total", "PT1H", "Name eq '*'"),
                  lambda: reads.series("IntegrationRuntimeAvailableNodeNumber", "Average", "PT5M", "IntegrationRuntimeName eq '*'"),
                  lambda: reads.series("IntegrationRuntimeCpuPercentage", "Average", "PT5M", "IntegrationRuntimeName eq '*'"),
                  lambda: reads.series("IntegrationRuntimeQueueLength", "Average", "PT5M", "IntegrationRuntimeName eq '*'"),
                  lambda: reads.list(f"{row['id']}/integrationRuntimes")[0],
                  lambda: reads.list(f"{row['id']}/managedVirtualNetworks/default/managedPrivateEndpoints")[0],
                  lambda: reads.list(f"{row['id']}/triggers", max_pages=3)[0],
                  lambda: Reads.all(*[lambda n=n: reads.series(n, "Maximum", "PT1H") for n in
                                      ("ResourceCount", "MaxAllowedResourceCount", "FactorySizeInGbUnits",
                                       "MaxAllowedFactorySizeInGbUnits")]))
    out = [_runs(failed, worked, cancelled, activities, triggers_failed, hour_start)]
    if summed(failed) or summed(activities):
        out.append(why_failed(reads))
    return out + [_runtimes(runtimes, nodes, cpu, queue, hour_start), _endpoints(endpoints), _triggers(triggers),
                  _factory(row, size)]


def _runs(failed, worked, cancelled, activities, triggers, hour_start):
    pipelines, recent = split_counts(failed, ("name", "failuretype"), hour_start, keep_case=True)
    facts = [fact(f"Pipeline {name}", f"{plural(f'{n:,.0f}', 'failed run')}, {_whose(kind)}", WARNING)
             for (name, kind), n in sorted(pipelines.items(), key=lambda x: -x[1]) if n][:SHOWN]
    steps, _ = split_counts(activities, ("pipelinename", "name", "activitytype", "failuretype"), hour_start, keep_case=True)
    facts += [fact(f"Activity {name} in {pipeline}", f"{kind or 'activity'}: {plural(f'{n:,.0f}', 'failure')}, {_whose(why)}",
                   WARNING) for (pipeline, name, kind, why), n in sorted(steps.items(), key=lambda x: -x[1]) if n][:SHOWN]
    facts += [fact(f"Trigger {name}", f"{plural(f'{n:,.0f}', 'failed run')}", WARNING) for name, n in counted(triggers, "name")[:SHOWN]]
    succeeded, stopped = summed(worked), summed(cancelled)
    if not facts:
        facts = [fact("Failed runs", f"none ({succeeded:,.0f} pipeline runs succeeded)", HEALTHY) if succeeded
                 else fact("Pipeline runs", "none in the last 24 hours")]
    else:
        facts.append(fact("Pipeline runs that succeeded", f"{succeeded:,.0f}"))
    if stopped:
        facts.append(fact("Pipeline runs cancelled", f"{stopped:,.0f}"))
    return {"title": "Runs, last 24 hours", "facts": facts, "note": (
        "From Azure Monitor: failed pipeline runs, the activity inside each that failed and failed trigger runs, "
        "with whose side Azure says the failure is on (its failure type). Each is yellow; the error itself is "
        "under Why it failed.")}


def _whose(kind):
    return FAILURE.get((kind or "").lower(), kind.lower() if kind else "no reason given")


def why_failed(reads):
    """Each failed activity's error code and message from its activity log, most failures first."""
    return log_section("Why it failed", workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT),
                       fact("Failed activities", "none in its activity log for 24 h"), lambda rows: _failures(rows, reads.now))


def _failures(rows, now):
    return {"facts": [], "note": (
        "From the factory's activity log in its workspace, the last 24 hours: each failed activity with Azure's error "
        "code and the newest message."),
        "table": {"columns": ["Pipeline", "Activity", "Type", "Error", "Message", "Times (24 h)", "Last"],
                  "rows": [[r.get("pipeline") or None, r.get("activity") or None, r.get("kind") or None,
                            r.get("code") or None, (r.get("message") or "")[:300] or None, f"{r.get('n') or 0:,}",
                            ago(moment(r.get("seen")), now)] for r in rows]}}


def _runtimes(runtimes, nodes, cpu, queue, hour_start):
    if not runtimes:
        return {"title": "Integration runtimes", "facts": [fact("Integration runtimes", "only Azure's default (AutoResolve)")]}
    online = {s["dims"].get("integrationruntimename", "").lower(): newest([s]) for s in nodes}
    busiest = {s["dims"].get("integrationruntimename", "").lower(): peak([s], hour_start) for s in cpu}
    waiting = {s["dims"].get("integrationruntimename", "").lower(): peak([s], hour_start) for s in queue}
    facts = [_runtime(r, online, busiest, waiting) for r in runtimes]
    facts.sort(key=lambda f: {CRITICAL: 0, WARNING: 1}.get(f["status"], 2))
    return {"title": f"Integration runtimes ({len(runtimes)})", "facts": facts, "note": (
        "From Azure and Azure Monitor. A self-hosted runtime runs on your own machines: with no node online, every "
        f"activity sent to it fails (red). Its average CPU from {CPU_WARN}% in the last hour, or activities waiting "
        "for a node, is yellow: runs slow down.")}


def _runtime(runtime, online, busiest, waiting):
    name, kind = runtime.get("name") or "", (runtime.get("properties") or {}).get("type") or ""
    key = name.lower()
    if kind != "SelfHosted":
        return {**fact(name, "Azure-hosted" if kind == "Managed" else kind or "–"), "kind": "Runtime"}
    nodes, cpu, queued = online.get(key), busiest.get(key), round(waiting.get(key) or 0)
    if nodes is None:
        return {**fact(name, "self-hosted: no node has reported in the last 24 hours"), "kind": "Runtime"}
    if not nodes:
        return {**fact(name, "self-hosted: no node online, so activities sent to it fail", CRITICAL), "kind": "Runtime"}
    words = f"self-hosted: {plural(round(nodes), 'node')} online" + (f", CPU up to {cpu:.0f}%" if cpu is not None else "")
    busy = (cpu or 0) >= CPU_WARN
    if queued:
        words += f", {plural(queued, 'activity', 'activities')} waiting for a node"
    status = WARNING if busy or queued else HEALTHY
    return {**fact(name, words, status), "kind": "Runtime"}


def _endpoints(endpoints):
    if not endpoints:
        return {"title": "Managed private endpoints", "facts": [fact("Managed private endpoints", "none")]}
    facts = []
    for e in endpoints:
        p = e.get("properties") or {}
        state = (p.get("connectionState") or {}).get("status") or p.get("provisioningState") or "unknown"
        colour = ENDPOINT.get(state, WARNING)
        target = (p.get("privateLinkResourceId") or "").rsplit("/", 1)[-1]
        means = {"Pending": ": waiting for the target's owner to approve it, so the factory can't reach it yet",
                 "Rejected": ": the target's owner refused it, so the factory can't reach it",
                 "Disconnected": ": the target removed it, so the factory can't reach it",
                 "Failed": ": Azure couldn't create it, so the factory can't reach the target"}.get(state, "")
        facts.append(fact(e.get("name") or target, f"{state} to {target or 'its target'} ({p.get('groupId') or '–'}){means}",
                          colour or HEALTHY))
    facts.sort(key=lambda f: {CRITICAL: 0, WARNING: 1}.get(f["status"], 2))
    return {"title": f"Managed private endpoints ({len(endpoints)})", "facts": facts, "note": (
        "From Azure. The factory reaches data stores through these; each needs the target's owner to approve it. "
        "Red when refused, removed or not created, yellow while waiting.")}


def _triggers(triggers):
    stopped = sorted(t.get("name") or "" for t in triggers if (t.get("properties") or {}).get("runtimeState") != "Started")
    facts = [fact("Started", plural(len(triggers) - len(stopped), "trigger"))]
    if stopped:
        facts.append(fact("Stopped", ", ".join(stopped[:SHOWN]) + (f" and {len(stopped) - SHOWN} more" if len(stopped) > SHOWN else "")))
    return {"title": f"Triggers ({len(triggers)})", "facts": facts, "note": (
        "From Azure. A stopped trigger doesn't start its pipelines; that can be on purpose, so it has no colour.")}


def _factory(row, size):
    resources, max_resources, gb, max_gb = (newest(s) for s in size)
    repo = (row.get("properties") or {}).get("repoConfiguration") or {}
    where = REPOS.get(repo.get("type"), repo.get("type"))
    facts = [fact("Source control", f"{where}, {repo.get('repositoryName')}" if repo else "none")]
    if resources is not None and max_resources:
        share = round(100 * resources / max_resources)
        facts.append(fact("Entities (limit)", f"{resources:,.0f} of {max_resources:,.0f} ({share}%)", limit_colour(share)))
    if gb is not None and max_gb:
        share = round(100 * gb / max_gb)
        facts.append(fact("Size (limit)", f"{gb:,.1f} of {max_gb:,.0f} GB ({share}%)", limit_colour(share)))
    return {"title": "Factory", "facts": facts, "note": (
        "Entities are its pipelines, datasets, triggers and the rest: at the limit, nothing new can be published. "
        "Yellow from 80%, red from 95%.")}
