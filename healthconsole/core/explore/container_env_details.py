"""A Container Apps environment's and a job's Details for an incident. The environment: its state, where its logs go,
workload profiles against their maximum, certificates, and which apps restarted and why. A job: its runs over 24
hours, why the failed ones failed, and how it's set up. Reads only (a certificate's GET never returns its key)."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from . import container_logs
from .container_setup import setup
from .details_parts import Reads, ago, age, expiry_fact, fact, moment, peak
from .scale_rules import plural

LOGS = {"log-analytics": "to a Log Analytics workspace", "azure-monitor": "through its diagnostic settings"}
SHOWN_RUNS = 20


def environment(client, row, tolerant):
    """Environment, Workload profiles, Certificates, Which apps restarted and why."""
    props = row.get("properties") or {}
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    nodes, certificates, managed = Reads.all(
        lambda: day.series("NodeCount", "Maximum", "PT5M", "workloadProfileName eq '*'"),
        lambda: day.list(f"{row['id']}/certificates")[0],
        lambda: day.list(f"{row['id']}/managedCertificates")[0])
    destination = (props.get("appLogsConfiguration") or {}).get("destination")
    out = [_state(props, destination)]
    if props.get("workloadProfiles"):
        out.append(_profiles(props["workloadProfiles"], nodes, day.now - timedelta(hours=1)))
    out.append(_certificates(certificates, managed))
    return out + [container_logs.section(day, destination, "Which apps restarted or failed, and why", "app", {})]


def _state(props, destination):
    state, facts = props.get("provisioningState"), []
    if state in ("Failed", "UpgradeFailed"):
        error = (props.get("deploymentErrors") or "Azure gave no reason")[:300]
        facts.append(fact("State", f"{'its upgrade' if state == 'UpgradeFailed' else 'its last change'} failed: {error}",
                          CRITICAL))
    elif state == "ScheduledForDelete":
        facts.append(fact("State", "being deleted: its apps go with it", WARNING))
    elif state and state != "Succeeded":
        facts.append(fact("State", f"{state} (Azure is setting it up)"))
    facts.append(fact("Logs", f"sent {LOGS[destination]}" if destination in LOGS else
                      "kept nowhere: when an app crashes, there's no record of why", None if destination in LOGS
                      else WARNING, setting=destination not in LOGS))
    mode = "workload profiles" if props.get("workloadProfiles") else "consumption only"
    facts.append(fact("Plan", f"{mode}; infrastructure in {props.get('infrastructureResourceGroup') or 'a group Azure manages'}"))
    return {"title": "Environment", "facts": facts}


def _profiles(profiles, nodes, hour_start):
    busiest = {}
    for s in nodes:
        name = (s["dims"].get("workloadprofilename") or s["label"] or "").lower()
        busiest[name] = max(busiest.get(name) or 0, peak([s], hour_start) or 0)
    facts, rows = [], []
    for p in profiles:
        name, kind, top = p.get("name"), p.get("workloadProfileType") or "?", p.get("maximumCount")
        now = busiest.get((name or "").lower())
        if kind == "Consumption":
            rows.append([name, "Consumption (serverless)", None, "as needed"])
            continue
        rows.append([name, kind, None if now is None else f"{now:.0f}", f"{p.get('minimumCount') or 0}–{top or '?'}"])
        if top and now is not None and now >= top:
            facts.append(fact(f"Profile {name}", f"at its maximum of {plural(top, 'node')} in the last hour: new replicas "
                              "wait for room", WARNING))
    return {"title": "Workload profiles", "facts": facts or [fact("Nodes", "every profile has room to grow", HEALTHY)],
            "note": "Nodes now is the busiest 5 minutes of the last hour. A profile at its maximum can't start more "
                    "replicas, so apps on it stop scaling out.",
            "table": {"columns": ["Profile", "Type", "Nodes now", "Nodes allowed"], "rows": rows}}


def _certificates(certificates, managed):
    facts, rows = [], []
    for c in certificates:
        p = c.get("properties") or {}
        name = p.get("subjectName") or c.get("name")
        found = expiry_fact(f"Certificate {name}", p.get("expirationDate")) if p.get("expirationDate") else None
        if p.get("valid") is False:
            facts.append(fact(f"Certificate {name}", "Azure says it isn't valid: callers using it are refused", CRITICAL))
        elif found and found["status"] != HEALTHY:
            facts.append(found)
        rows.append((p.get("expirationDate") or "~", [name, "uploaded or from Key Vault", found["value"] if found else None]))
    for c in managed:
        p = c.get("properties") or {}
        name, state = p.get("subjectName") or c.get("name"), p.get("provisioningState")
        if state in ("Failed", "DeleteFailed"):
            facts.append(fact(f"Certificate {name}", f"Azure couldn't issue it: {(p.get('error') or 'no reason given')[:200].rstrip('.')}"
                              f"; callers to {name} get no valid certificate until it is", WARNING))
        rows.append(("~", [name, "managed by Azure (renews itself)", "being issued" if state == "Pending" else
                           "couldn't be issued" if state in ("Failed", "DeleteFailed") else "renews by itself"]))
    if not rows:
        return {"title": "Certificates", "facts": [fact("Certificates", "none: its apps answer on Azure's own names")]}
    healthy = fact("Expiry", f"nothing expires within 30 days or failed to be issued ({plural(len(rows), 'certificate')})",
                   HEALTHY)
    return {"title": "Certificates", "facts": facts or [healthy],
            "note": "Yours: yellow under 30 days, red under 7 or when Azure says it isn't valid. Azure's managed ones renew "
                    "themselves: yellow only when one couldn't be issued.",
            "table": {"columns": ["Certificate", "Kind", "Expires"], "rows": [r for _, r in sorted(rows, key=lambda x: x[0])]}}


def job(client, row, tolerant):
    """Runs, Why its runs failed, How it's set up."""
    props = row.get("properties") or {}
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    runs, env = Reads.all(lambda: day.list(f"{row['id']}/executions", max_pages=1)[0],
                          lambda: day.get(props["environmentId"]) if props.get("environmentId") else {})
    since = day.now - timedelta(hours=24)
    runs = sorted((r for r in runs if (moment((r.get("properties") or {}).get("startTime")) or since) >= since),
                  key=lambda r: moment(r["properties"].get("startTime")), reverse=True)
    out = [_runs(props, runs, day.now)]
    if any(r["properties"].get("status") == "Failed" for r in runs) and props.get("environmentId"):
        env_reads = Reads(client, {"id": props["environmentId"]}, tolerant, window=timedelta(hours=24))
        destination = ((env.get("properties") or {}).get("appLogsConfiguration") or {}).get("destination")
        out.append(container_logs.section(env_reads, destination, "Why its runs failed", None, {"job": row.get("name")}))
    return out + [setup(props, job=True)]


def _runs(props, runs, now):
    config = props.get("configuration") or {}
    facts = _job_state(props, config)
    failed = [r for r in runs if r["properties"].get("status") == "Failed"]
    latest = runs[0]["properties"] if runs else {}
    if latest.get("status") == "Failed":
        facts.append(fact("Latest run", f"{runs[0].get('name')} failed {ago(moment(latest.get('startTime')), now)}: "
                          f"{_why(latest)}", CRITICAL))
    elif latest.get("status") == "Running" and _overdue(latest, config, now):
        facts.append(fact("Latest run", f"{runs[0].get('name')} running for {age(moment(latest['startTime']), now)}, past "
                          f"its {config['replicaTimeout']} s limit", WARNING))
    facts.append(fact("Runs in 24 h", f"{len(runs)}" + (f", {len(failed)} failed" if failed else "") +
                      ("; the latest succeeded" if failed and latest.get("status") == "Succeeded" else "")
                      if runs else "none"))
    return {"title": "Runs", "facts": facts, "note": (
        "From Azure, the last 24 hours, newest first. Red while the latest run failed; earlier failures followed by a "
        "success aren't coloured. Why: Azure's reason and each container's exit code."),
        "table": {"columns": ["Run", "Status", "Started", "Took", "Why"],
                  "rows": [_run_row(r, now) for r in runs[:SHOWN_RUNS]]}}


def _job_state(props, config):
    facts = []
    if props.get("provisioningState") == "Failed":
        facts.append(fact("Job", "its last change failed to deploy", CRITICAL))
    if props.get("runningState") == "Suspended":
        facts.append(fact("Job", "suspended: no runs start until it's resumed"))
    trigger = (config.get("triggerType") or "").lower()
    cron = (config.get("scheduleTriggerConfig") or {}).get("cronExpression")
    facts.append(fact("Starts", f"on a schedule: {cron_words(cron)} (UTC; {cron})" if trigger == "schedule" else
                      "on events, by its scale rules" if trigger == "event" else "by hand or by a call to Azure"))
    if config.get("replicaTimeout"):
        facts.append(fact("Limits", f"each run may take {config['replicaTimeout']:,} s; a failed one is retried "
                          f"{plural(config.get('replicaRetryLimit') or 0, 'time')}"))
    return facts


def cron_words(cron):
    """Common schedules in words ("every hour at minute 0", "every day at 02:30"); others as "as set"."""
    parts = (cron or "").split()
    if len(parts) != 5 or any(p != "*" for p in parts[2:]):
        return "as set"
    minute, hour = parts[:2]
    if minute.startswith("*/") and hour == "*":
        return f"every {minute[2:]} minutes"
    if minute.isdigit() and hour == "*":
        return f"every hour at minute {minute}"
    if minute.isdigit() and hour.isdigit():
        return f"every day at {int(hour):02d}:{int(minute):02d}"
    return "as set"


def _overdue(run, config, now):
    started = moment(run.get("startTime"))
    return bool(started and config.get("replicaTimeout") and (now - started).total_seconds() > config["replicaTimeout"])


def _why(run):
    exits = sorted({str(c.get("code")) for r in (run.get("detailedStatus") or {}).get("replicas") or []
                    for c in r.get("containers") or [] if c.get("code") not in (None, 0)})
    reason = run.get("reason") or run.get("message") or "Azure gave no reason"
    words, _ = container_logs.reason_words(reason) if reason in container_logs.REASONS else (reason[:200], None)
    return words + (f" ({', '.join(container_logs.EXITS.get(e, f'exit code {e}') for e in exits)})" if exits else "")


def _run_row(r, now):
    p = r.get("properties") or {}
    start, end = moment(p.get("startTime")), moment(p.get("endTime"))
    took = age(start, end) if start and end else None
    return [r.get("name"), p.get("status"), ago(start, now), took or ("under a minute" if end else None),
            _why(p) if p.get("status") == "Failed" else None]

