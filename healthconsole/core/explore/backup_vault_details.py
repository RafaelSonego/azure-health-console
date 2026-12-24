"""A Recovery Services vault's Details for an incident, from what Reader can see: each protected item's last backup,
backup jobs that failed, Site Recovery's replicated machines, alerts still firing and how it's set up. Resource
Graph keeps the vault's items, jobs and replicated machines, so it is four queries side by side, no vault reads."""
import re
from datetime import timedelta

from .. import ids
from ..arm import kql_string
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, ago, fact, moment
from .scale_rules import plural

SHOWN = 20
ITEMS = "microsoft.recoveryservices/vaults/backupfabrics/protectioncontainers/protecteditems"
JOBS = "microsoft.recoveryservices/vaults/backupjobs"
REPLICATED = "microsoft.recoveryservices/vaults/replicationfabrics/replicationprotectioncontainers/replicationprotecteditems"
JOB_FAILED = ("Failed", "CompletedWithWarnings", "Cancelled")
REPLICATION = {"Normal": HEALTHY, "Warning": WARNING, "Critical": CRITICAL}
TEST_FAILOVER = "TestFailover"  # Azure rates "no test failover" a warning nothing but a drill clears


def sections(client, row, tolerant):
    """Backups, Backup jobs, Site Recovery, Alerts still firing, How it's set up."""
    reads = Reads(client, row, tolerant)
    under = kql_string(ids.normalise(row["id"]) + "/")
    asked = lambda kql: lambda: reads.query(f"recoveryservicesresources | where tolower(id) startswith {under} {kql}")  # noqa: E731
    items, jobs, machines, alerts = Reads.all(
        asked(f"and type =~ '{ITEMS}' | project name, properties"),
        asked(f"and type =~ '{JOBS}' and todatetime(properties.startTime) > ago(1d) | project properties"),
        asked(f"and type =~ '{REPLICATED}' | project properties"),
        lambda: reads.query(_alerts(row["id"])))
    return [_backups(items, reads.now), _jobs(jobs), _site_recovery(machines, reads.now), _alerts_section(alerts),
            _setup(row)]


def _alerts(vault_id):
    """The query for backup and Site Recovery alerts on the vault still fired and not closed, newest first."""
    return (
        "AlertsManagementResources | where type =~ 'microsoft.alertsmanagement/alerts'"
        " | extend e = properties.essentials"
        f" | where tolower(tostring(e.targetResource)) == {kql_string(ids.normalise(vault_id))}"
        " | where tostring(e.monitorCondition) == 'Fired' and tostring(e.alertState) != 'Closed'"
        " | project name, severity = tostring(e.severity), started = tostring(e.startDateTime),"
        " description = tostring(e.description), service = tostring(e.monitorService),"
        " component = tostring(properties.context.linkedResourceName), info = properties.context.extendedInfo"
        " | order by started desc")


def _span(text):
    """Seconds in an Azure .NET timespan ("1.12:00:00"); None for its "none" (a negative one) or nothing."""
    found = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+)(?:\.\d+)?", str(text or ""))
    if not found:
        return None
    days, hours, minutes, seconds = (int(x or 0) for x in found.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def vault_name(item_id):
    """The vault's name from one of its items' IDs."""
    return (re.search(r"/vaults/([^/]+)", item_id, re.I) or [None, "?"])[1]


def item_words(item, now):
    """(label, words, colour) for one protected item."""
    p = item.get("properties") or {}
    name = p.get("friendlyName") or item.get("name")
    when = moment(p.get("lastBackupTime"))
    last = f"last backup {ago(when, now)}" if when else "no backup yet"
    if p.get("protectionState") == "ProtectionStopped":
        return name, f"backup stopped, its data kept ({last})", None
    if p.get("lastBackupStatus") == "Failed" or p.get("healthStatus") == "ActionRequired":
        detail = next(iter(p.get("healthDetails") or []), {})
        why = detail.get("message") or detail.get("title") or ""
        tip = next(iter(detail.get("recommendations") or []), "")
        return name, f"failed, {last}" + (f": {why}" if why else "") + (f" {tip}" if tip else ""), CRITICAL
    threshold = _span(p.get("rpoWarningThresholdInPrimaryRegion"))
    if when and threshold and (now - when).total_seconds() > threshold:
        return name, f"{last}, older than its policy allows ({plural(round(threshold / 3600), 'hour')})", WARNING
    return name, last + (f", policy {p['policyName']}" if p.get("policyName") else ""), HEALTHY if when else None


def _backups(items, now):
    if items is None:
        return {"title": "Backups", "facts": [fact("Protected items", "not readable")]}
    found = sorted((item_words(i, now) for i in items), key=lambda x: ({CRITICAL: 0, WARNING: 1}.get(x[2], 2), x[0].lower()))
    facts = [fact(label, words, colour) for label, words, colour in found[:SHOWN]]
    if len(found) > SHOWN:
        facts.append(fact("More", f"{len(found) - SHOWN} more items"))
    return {"title": f"Backups ({plural(len(items), 'protected item')})", "facts": facts or [fact("Protected items", "none")],
            "note": ("From Azure Backup: each item's last backup. Red when it failed, with Azure's reason and what to do; "
                     "yellow when the last one is older than its policy's warning threshold. A failed item still says "
                     "Protected in Azure's lists, and stays failed until a backup works.")}


def _jobs(jobs):
    if jobs is None:
        return {"title": "Backup jobs, last 24 hours", "facts": [fact("Jobs", "not readable")]}
    failed = [j.get("properties") or {} for j in jobs if (j.get("properties") or {}).get("status") in JOB_FAILED]
    facts = []
    for p in failed[:SHOWN]:
        error = next(iter(((p.get("extendedInfo") or {}).get("tasksList") or [])), {})
        why = next(iter(p.get("errorDetails") or []), {}).get("errorString") or error.get("status") or ""
        facts.append(fact(f"{p.get('operation') or 'Job'} {p.get('entityFriendlyName') or ''}".strip(),
                          f"{p.get('status')}" + (f": {why}" if why else ""), CRITICAL if p.get("status") == "Failed" else WARNING))
    if not facts:
        facts.append(fact("Jobs", f"{plural(len(jobs), 'job')}, none failed", HEALTHY) if jobs else fact("Jobs", "none"))
    return {"title": "Backup jobs, last 24 hours", "facts": facts, "note": (
        "From Azure Backup: backups and restores started in the last 24 hours. Red when one failed, yellow when it "
        "finished with warnings or was cancelled.")}


def machine_words(p, now):
    """(label, words, colour) for one replicated machine; "no test failover" alone keeps Azure's colour off."""
    errors = [e for e in p.get("healthErrors") or [] if e.get("errorCategory") != TEST_FAILOVER and e.get("errorLevel") == "Error"]
    colour = REPLICATION.get(p.get("replicationHealth"), WARNING)
    if colour != HEALTHY and not errors and all(e.get("errorCategory") == TEST_FAILOVER for e in p.get("healthErrors") or []):
        colour = HEALTHY
    point = moment((p.get("providerSpecificDetails") or {}).get("lastRecoveryPoint")
                   or (p.get("providerSpecificDetails") or {}).get("lastRpoCalculatedTime"))
    rpo = (p.get("providerSpecificDetails") or {}).get("rpoInSeconds")
    words = f"{p.get('replicationHealth') or 'unknown'}, {p.get('primaryFabricFriendlyName') or '?'} to " \
            f"{p.get('recoveryFabricFriendlyName') or '?'}"
    if rpo:
        words += f", newest recovery point {ago(now - timedelta(seconds=rpo), now)}"
    elif point:
        words += f", checked {ago(point, now)}"
    if errors:
        words += ": " + "; ".join(e.get("errorMessage", "").split("\n")[0] for e in errors[:2])
    return p.get("friendlyName") or "machine", words, colour


def _site_recovery(machines, now):
    if machines is None:
        return {"title": "Site Recovery", "facts": [fact("Replicated machines", "not readable")]}
    if not machines:
        return {"title": "Site Recovery", "facts": [fact("Replicated machines", "none")]}
    props = [m.get("properties") or {} for m in machines]
    found = sorted((machine_words(p, now) for p in props), key=lambda x: ({CRITICAL: 0, WARNING: 1}.get(x[2], 2), x[0].lower()))
    facts = [fact(label, words, colour) for label, words, colour in found[:SHOWN]]
    drills = sum(1 for p in props if any(e.get("errorCategory") == TEST_FAILOVER for e in p.get("healthErrors") or []))
    if drills:
        facts.append(fact("Test failover", f"none in the last 180 days on {plural(drills, 'machine')}: nobody has "
                                           "checked they start in the other region"))
    return {"title": f"Site Recovery ({plural(len(machines), 'replicated machine')})", "facts": facts, "note": (
        "From Site Recovery: each machine copied to another region, as Azure rates it. Red when Critical, yellow when "
        "Warning, with Azure's errors. A missing test failover is said without colour: only a drill clears it.")}


def _alerts_section(alerts):
    if alerts is None:
        return {"title": "Alerts still firing", "facts": [fact("Alerts", "not readable")]}
    facts = []
    for a in alerts[:SHOWN]:
        info = {k.strip(): v for k, v in (a.get("info") or {}).items()} if isinstance(a.get("info"), dict) else {}
        action = " ".join(str(info.get("recommendedAction") or "").split())
        facts.append(fact(f"{a.get('severity') or ''} {a.get('component') or a.get('service') or ''}".strip(),
                          (a.get("description") or a.get("name") or "") + (f" What to do: {action}" if action else "")))
    return {"title": f"Alerts still firing ({len(alerts)})", "facts": facts or [fact("Alerts", "none", HEALTHY)], "note": (
        "From Azure Monitor: backup and Site Recovery alerts on this vault that haven't been resolved, with what "
        "Azure recommends. They already count on Overview, so they are listed here without colour.")}


def _setup(row):
    p = row.get("properties") or {}
    security, redundancy = p.get("securitySettings") or {}, p.get("redundancySettings") or {}
    soft = security.get("softDeleteSettings") or {}
    immutable = (security.get("immutabilitySettings") or {}).get("state")
    soft_on = soft.get("softDeleteState") in ("Enabled", "AlwaysON")
    return {"title": "How it's set up", "facts": [
        fact("Storage redundancy", redundancy.get("standardTierStorageRedundancy")),
        fact("Cross-region restore", "on" if redundancy.get("crossRegionRestore") == "Enabled" else "off"),
        fact("Soft delete", f"on, {plural(soft.get('softDeleteRetentionPeriodInDays'), 'day')}" if soft_on
             else "off: deleted backups are gone at once", None if soft_on else WARNING, setting=not soft_on),
        fact("Enhanced security", soft.get("enhancedSecurityState")),
        fact("Immutability", {"Locked": "on and locked", "Unlocked": "on, not locked"}.get(immutable, "off")),
        fact("Multi-user authorization", "on" if security.get("multiUserAuthorization") == "Enabled" else "off"),
        fact("Public network access", p.get("publicNetworkAccess"))], "note": (
        "From its settings. Soft delete off is yellow as how it's set up: a deleted backup can't be brought back.")}
