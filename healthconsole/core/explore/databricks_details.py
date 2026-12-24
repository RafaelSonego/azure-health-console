"""A Databricks workspace's Details for an incident, from what Reader can see: its state, and from its diagnostic logs
in a workspace the job runs that failed, cluster starts that failed and access refused, then how it's set up.
Job names live in Databricks' own API, which ARM can't reach: the logs name jobs by ID. Never who started a run."""
from datetime import timedelta

from .. import ids
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, ago, fact, moment, workspace_rows
from .scale_rules import plural

SHOWN, LOGGED = 10, 30
CATEGORIES = {"jobs", "clusters", "accounts", "unitycatalog", "alllogs"}
NOT_SENT = "the workspace's diagnostic settings don't send its jobs, clusters, accounts or Unity Catalog logs to a workspace"
# A job's own trigger (its runTriggered event); a task's run events always say "manual", so they aren't used.
TRIGGERS = {"cron": "on a schedule", "periodic": "on a schedule", "file_arrival": "when a file arrived",
            "large_file_arrival": "when a file arrived", "table": "when a table changed", "continuous": "continuously"}
NOT_TRIGGERED = "by a person or another service (no schedule of its own)"
# A cluster start Databricks refused because the cluster was already starting or stopping: normal, not a failure.
ALREADY = "INVALID_STATE"
QUERY = f"""let hour = ago(1h);
union isfuzzy=true
  (DatabricksJobs | where ActionName in ('runFailed', 'runSucceeded')
   | extend p = parse_json(RequestParams), r = parse_json(Response)
   | summarize failed = countif(ActionName == 'runFailed'), worked = countif(ActionName == 'runSucceeded'),
       lastFail = maxif(TimeGenerated, ActionName == 'runFailed'), lastOk = maxif(TimeGenerated, ActionName == 'runSucceeded'),
       message = take_anyif(tostring(r.errorMessage), ActionName == 'runFailed'), state = take_anyif(tostring(p.jobTerminalState), ActionName == 'runFailed')
       by job = tostring(p.jobId), task = tostring(p.taskKey)
   | top {LOGGED} by failed | extend part = 'job'),
  (DatabricksJobs | where ActionName == 'runTriggered'
   | summarize trigger = take_any(tostring(parse_json(RequestParams).jobTriggerType)) by job = tostring(parse_json(RequestParams).jobId)
   | extend part = 'trigger', failed = 0),
  (DatabricksClusters | extend r = parse_json(Response) | extend code = toint(r.statusCode) | where code >= 400
   | summarize failed = count(), recent = countif(TimeGenerated > hour), lastFail = max(TimeGenerated),
       message = take_any(substring(tostring(r.errorMessage), 0, 300)) by action = ActionName, code
   | top {LOGGED} by failed | extend part = 'cluster'),
  (union isfuzzy=true DatabricksAccounts, DatabricksUnityCatalog
   | extend code = toint(parse_json(Response).statusCode) | where code in (401, 403)
   | summarize failed = count(), recent = countif(TimeGenerated > hour), lastFail = max(TimeGenerated)
       by area = Category, action = ActionName, code
   | top {LOGGED} by failed | extend part = 'refused')"""


def sections(client, row, tolerant):
    """Workspace, then (one log query) Job runs, Clusters and Refused access, then How it's set up."""
    reads = Reads(client, row, tolerant, window=timedelta(hours=24))
    rows, why = workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT)
    out = [_workspace(row)]
    if why:
        out.append({"title": "Job runs, clusters and access, last 24 hours", "facts": [why]})
    else:
        by_kind = {k: [r for r in rows if r.get("part") == k] for k in ("job", "cluster", "refused", "trigger")}
        triggers = {r.get("job"): r.get("trigger") for r in by_kind["trigger"]}
        out += [_jobs(by_kind["job"], triggers, reads.now), _clusters(by_kind["cluster"], reads.now),
                _refused(by_kind["refused"], reads.now)]
    return out + [_setup(row)]


def _workspace(row):
    p = row.get("properties") or {}
    state = p.get("provisioningState")
    facts = [fact("State", "its last change failed: Timeline shows Azure's reason, and it may not work as set up"
                  if state == "Failed" else state, CRITICAL if state == "Failed" else None),
             fact("Address", p.get("workspaceUrl")),
             fact("Created", str(p.get("createdDateTime") or "")[:10] or None)]
    return {"title": "Workspace", "facts": facts}


def _jobs(rows, triggers, now):
    failed, worked = sum(r.get("failed") or 0 for r in rows), sum(r.get("worked") or 0 for r in rows)
    broken = sorted((r for r in rows if r.get("failed")), key=lambda r: (not _still(r), -(r.get("failed") or 0)))
    facts = [fact(f"Job {r.get('job')}, task {r.get('task') or '–'}", _job_words(r, triggers, now), WARNING) for r in broken
             if _still(r)][:SHOWN]
    summary = (f"{plural(f'{failed:,}', 'failed run')}, {worked:,} succeeded" if failed
               else f"none failed ({worked:,} succeeded)" if worked else "none in the last 24 hours")
    facts.append(fact("Runs", summary, HEALTHY if worked and not failed else None))
    return {"title": "Job runs, last 24 hours", "facts": facts, "note": (
        "From the workspace's jobs log: each job task that failed, by the job's ID (its name is only in Databricks), "
        "how it was started and Databricks' error. Yellow while its last run failed; one that succeeded since is "
        "listed without colour. Who started a run isn't shown."),
        "table": {"columns": ["Job", "Task", "Started", "Failed (24 h)", "Last failed", "Since then", "Error"],
                  "rows": [[r.get("job") or None, r.get("task") or None, _started(r, triggers),
                            f"{r.get('failed'):,}", ago(moment(r.get("lastFail")), now),
                            "still failing" if _still(r) else "succeeded", (r.get("message") or r.get("state") or "")[:300] or None]
                           for r in broken[:LOGGED]]} if broken else None}


def _still(r):
    """Its last run failed: no success after the last failure."""
    failed, worked = moment(r.get("lastFail")), moment(r.get("lastOk"))
    return failed is not None and (worked is None or worked < failed)


def _started(r, triggers):
    """How its job starts, from the job's own trigger; none: a person or another service (Data Factory) starts it."""
    trigger = triggers.get(r.get("job"))
    return TRIGGERS.get((trigger or "").lower(), trigger) if trigger else NOT_TRIGGERED


def _job_words(r, triggers, now):
    error = (r.get("message") or r.get("state") or "").strip()
    return (f"{plural(r.get('failed'), 'failed run')}, the last {ago(moment(r.get('lastFail')), now)}, started "
            f"{_started(r, triggers)}" + (f": {error[:200]}" if error else ""))


def _clusters(rows, now):
    facts = []
    for r in sorted(rows, key=lambda r: -(r.get("failed") or 0))[:SHOWN]:
        message = r.get("message") or ""
        normal = ALREADY in message
        words = (f"{plural(r.get('failed'), 'time')}, the last {ago(moment(r.get('lastFail')), now)}"
                 + (": the cluster was already starting or stopping (normal)" if normal else f": {message[:200]}" if message else ""))
        facts.append(fact(f"{r.get('action')} answered {r.get('code')}", words, None if normal or not r.get("recent") else WARNING))
    return {"title": "Clusters, last 24 hours", "facts": facts or [fact("Cluster changes", "none failed", HEALTHY)], "note": (
        "From the workspace's clusters log: creates, starts, resizes and edits Databricks refused or failed. Yellow "
        "while it happens in the last hour; a start refused because the cluster was already starting is normal.")}


def _refused(rows, now):
    facts = [fact(f"{_area(r.get('area'))}: {r.get('action')}",
                  f"{plural(r.get('failed'), 'time')} {'not signed in (401)' if r.get('code') == 401 else 'denied (403)'}, "
                  f"the last {ago(moment(r.get('lastFail')), now)}", WARNING if r.get("recent") else None)
             for r in sorted(rows, key=lambda r: -(r.get("failed") or 0))[:SHOWN]]
    return {"title": "Refused access, last 24 hours", "facts": facts or [fact("Sign-ins and permissions", "nothing refused", HEALTHY)],
            "note": "From the workspace's accounts and Unity Catalog logs: sign-ins refused (401) and permission denied "
                    "(403), by action. Yellow while it happens in the last hour. Not found (404) is normal and left out."}


def _area(category):
    return {"accounts": "Sign-in", "unitycatalog": "Unity Catalog"}.get((category or "").lower(), category or "–")


def _setup(row):
    p = row.get("properties") or {}
    par = {k: (v or {}).get("value") for k, v in (p.get("parameters") or {}).items()}
    vnet = par.get("customVirtualNetworkId")
    connector = p.get("accessConnector") or {}
    security = ((p.get("enhancedSecurityCompliance") or {}).get("complianceSecurityProfile") or {}).get("value")
    facts = [fact("Network", f"in your VNet {ids.name_of(vnet)}, subnets {par.get('customPublicSubnetName') or '–'} (host) and "
                  f"{par.get('customPrivateSubnetName') or '–'} (container)" if vnet else "Azure's own network (not VNet-injected)"),
             fact("Cluster public IPs", "none (secure cluster connectivity)" if par.get("enableNoPublicIp") else "each node has one"),
             fact("Network security group rules", {"AllRules": "Azure's, all of them", "NoAzureDatabricksRules":
                  "none from Azure: only through private endpoints", "NoAzureServiceRules": "none for Azure services"}
                  .get(p.get("requiredNsgRules"), p.get("requiredNsgRules"))),
             fact("Unity Catalog access", f"through {ids.name_of(connector.get('id'))} ({connector.get('identityType') or 'identity'})"
                  if connector.get("id") else "no access connector"),
             fact("Infrastructure encryption", "on" if par.get("requireInfrastructureEncryption") else "off"),
             fact("Enhanced security", security or "not set"),
             fact("Managed resource group", ids.name_of(p.get("managedResourceGroupId"))),
             fact("Its storage (DBFS)", f"{par.get('storageAccountName')} ({par.get('storageAccountSkuName') or '–'})"
                  if par.get("storageAccountName") else None)]
    return {"title": "How it's set up", "facts": facts, "note": (
        "From its settings. Public network access is under Overview and its private endpoints under Private endpoint "
        "connections, above. The clusters' "
        "virtual machines are on Overview under What it runs on.")}
