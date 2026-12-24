"""Details for a smart detector alert rule (Application Insights' Failure Anomalies) and an alert processing rule:
whether it can fire or reach anyone, and what a processing rule adds or mutes, in words. Resource Graph and a GET
per deleted-looking ID; never the alerts' payloads beyond Azure's failure rates."""
from datetime import datetime, timezone

from .. import discovery, ids
from ..alert_detail import duration
from ..arm import kql_string
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, ago, fact, moment
from .monitoring_details import DELETED, SEVERITY, group_facts, missing
from .network_reads import props
from .scale_rules import DAYS

FIRED_SHOWN = 5
ALERTS = ("alertsmanagementresources | where type =~ 'microsoft.alertsmanagement/alerts'"
          " | extend e = properties.essentials")
FIELDS = {"AlertRuleId": "alert rule", "AlertRuleName": "alert rule name", "AlertContext": "alert context",
          "Description": "description", "MonitorCondition": "condition", "MonitorService": "monitor service",
          "Severity": "severity", "SignalType": "signal type", "TargetResource": "resource",
          "TargetResourceGroup": "resource group", "TargetResourceType": "resource type"}
MATCH = {"Equals": "is", "NotEquals": "isn't", "Contains": "contains", "DoesNotContain": "doesn't contain"}


def _severity(text):
    """"Sev3" → "Sev3, informational"."""
    digits = str(text or "").lower().removeprefix("sev")
    return SEVERITY.get(int(digits), text) if digits.isdigit() else text


# ------------------------------------------------------------------ smart detector rules


def smart_detector(client, row, tolerant):
    """Its state, the component it watches (deleted: it can't fire), who hears, and what it raised in 30 days."""
    p, now = props(row), datetime.now(timezone.utc)
    scopes = p.get("scope") or []
    subs = sorted({ids.subscription_of(s).lower() for s in scopes + [row["id"]] if ids.subscription_of(s)})
    group_ids = (p.get("actionGroups") or {}).get("groupIds") or []
    gone_ids, groups, fired = Reads.all(
        lambda: missing(client, scopes),
        lambda: group_facts(client, group_ids, tolerant) if group_ids else [],
        lambda: _alerts_in(client, f"{ALERTS} | where tolower(tostring(e.alertRule)) == {kql_string(row['id'].lower())}"
                           " | project started = tostring(e.startDateTime), condition = tostring(e.monitorCondition),"
                           " target = tostring(e.targetResourceName), detected = properties.context.DetectedFailureRate,"
                           " normal = properties.context.NormalFailureRate | order by started desc", subs, tolerant))
    detector = p.get("detector") or {}
    rule = [fact("Enabled", "yes", HEALTHY) if (p.get("state") or "").lower() == "enabled"
            else fact("Enabled", "no: it never fires", WARNING, setting=True),
            fact("Detects", detector.get("name") or detector.get("id")),
            fact("Severity", _severity(p.get("severity")))]
    if p.get("throttling") and (p["throttling"] or {}).get("duration"):
        rule.append(fact("Quiet after firing", duration(p["throttling"]["duration"])))
    watched = [fact(ids.name_of(s), f"{DELETED}: this rule can't fire, it watches nothing", WARNING)
               if s.lower() in gone_ids else fact(ids.name_of(s), "Application Insights component") for s in scopes]
    heard = groups or [fact("Action groups", "none: nothing is sent when it fires (it still shows in Azure Monitor's "
                                             "alerts)", WARNING)]
    return [{"title": "Rule", "facts": rule},
            {"title": "Watches", "facts": watched or [fact("Component", "none set", WARNING)]},
            {"title": "When it fires", "facts": heard},
            _fired(fired, now)]


def _fired(rows, now):
    """What it raised in the last 30 days (all Azure keeps), newest first, with the failure rates it saw."""
    if rows is None:
        return {"title": "Raised, last 30 days", "facts": [fact("Alerts", "not readable")]}
    facts = [fact(ago(moment(r["started"]), now) if moment(r["started"]) else "–",
                  ", ".join(filter(None, [("still fired" if r.get("condition") == "Fired" else "resolved"),
                                          _rates(r), r.get("target")]))) for r in rows[:FIRED_SHOWN]]
    if len(rows) > FIRED_SHOWN:
        facts.append(fact("More", f"{len(rows) - FIRED_SHOWN} older"))
    return {"title": f"Raised, last 30 days ({len(rows)})", "facts": facts or [fact("Alerts", "none")]}


def _rates(row):
    detected, normal = row.get("detected"), row.get("normal")
    return f"failure rate {detected} against a normal {normal}" if detected not in (None, "") else ""


# ------------------------------------------------------------------ alert processing rules


def processing_rule(client, row, tolerant):
    """On or off, where it applies, which alerts it matches, when, and what it does: adds action groups (each checked)
    or mutes every notification (red when on with no end and no condition)."""
    p, reads = props(row), Reads(client, row, tolerant)
    actions = p.get("actions") or []
    mutes = any(a.get("actionType") == "RemoveAllActionGroups" for a in actions)
    group_ids = [g for a in actions for g in a.get("actionGroupIds") or []]
    subs = sorted({s.split("/")[2].lower() for s in p.get("scopes") or [] if s.count("/") >= 2})
    names, groups, muted = Reads.all(
        lambda: discovery.subscription_names(client, set(subs)),
        lambda: group_facts(client, group_ids, tolerant) if group_ids else [],
        lambda: _alerts_in(client, _muted_query(p.get("scopes") or []), subs, tolerant) if mutes and subs else None)
    scope_words = ", ".join(_scope(s, names) for s in p.get("scopes") or []) or "nothing"
    conditions = [_condition(c) for c in p.get("conditions") or []]
    facts = [fact("Enabled", "yes" if p.get("enabled") else "no: it changes nothing", None),
             fact("Applies to", scope_words),
             fact("Alerts it matches", "; ".join(conditions) if conditions else "every alert there"),
             fact("When", _schedule(p.get("schedule")))]
    if mutes:
        facts.append(_mute_fact(p, scope_words, bool(conditions), reads.now))
    sections = [{"title": "Alert processing rule", "facts": facts}]
    if group_ids:
        sections.append({"title": "Adds these action groups", "facts": groups})
    if mutes:
        sections.append({"title": "Muted, last 30 days", "facts": [_muted_fact(muted, reads.now)]})
    return sections


def _muted_fact(rows, now):
    """How many alerts in its scope Azure sent nothing for in 30 days, by this or another muting rule there."""
    label = "Alerts there with notifications removed"
    if rows is None:
        return fact(label, "not readable")
    count, latest = (rows[0].get("n") or 0, moment(rows[0].get("latest"))) if rows else (0, None)
    return fact(label, f"{count}, the latest {ago(latest, now)} (by this rule or another muting there)" if count else "none")


def _alerts_in(client, kql, subs, tolerant):
    """Alert rows read only in these subscriptions (across every one, a muted count took over 30 s live); None when
    refused or failed."""
    found = tolerant(lambda: [client.query(kql, subscriptions=subs)], None)
    return found[0] if found else None


def _muted_query(scopes):
    where = " or ".join(f"tolower(tostring(e.targetResource)) startswith {kql_string(s.lower().rstrip('/') + '/')}"
                        for s in scopes)
    return (f"{ALERTS} | where tobool(e.actionStatus.isSuppressed) | where {where}"
            " | summarize n = count(), latest = max(todatetime(e.startDateTime))")  # `last` is a KQL keyword


def _scope(scope, names):
    parts = scope.strip("/").split("/")
    if len(parts) == 2:
        return f"the whole subscription {names.get(parts[1].lower(), parts[1])}"
    if len(parts) == 4:
        return f"resource group {parts[3]}"
    return ids.name_of(scope)


def _condition(c):
    """{"field": "Severity", "operator": "Equals", "values": ["Sev0", "Sev1"]} → "severity is Sev0 or Sev1"."""
    values = " or ".join(str(v) for v in c.get("values") or [])
    return f"{FIELDS.get(c.get('field'), c.get('field'))} {MATCH.get(c.get('operator'), c.get('operator'))} {values}"


def _schedule(schedule):
    """"Always", or its date range and recurrences in words, in the rule's own time zone."""
    if not schedule:
        return "always"
    zone = f" ({schedule['timeZone']})" if schedule.get("timeZone") else ""
    start, end = (str(schedule.get(k) or "")[:16].replace("T", " ") for k in ("effectiveFrom", "effectiveUntil"))
    span = f"from {start or 'now'}" + (f" to {end}" if end else ", with no end")
    repeats = [_recurrence(r) for r in schedule.get("recurrences") or []]
    return f"{span}{zone}" + (f"; {', '.join(repeats)}" if repeats else "")


def _recurrence(r):
    hours = f" {str(r.get('startTime', ''))[:5]}–{str(r.get('endTime', ''))[:5]}" if r.get("startTime") else ""
    if r.get("recurrenceType") == "Weekly":
        return "every " + ", ".join(DAYS.get(d, d) for d in r.get("daysOfWeek") or []) + hours
    if r.get("recurrenceType") == "Monthly":
        return "monthly on day " + ", ".join(str(d) for d in r.get("daysOfMonth") or []) + hours
    return f"daily{hours}"


def _mute_fact(p, scope_words, conditional, now):
    """Muting is red when on, unconditional and endless; yellow while its dates (or no dates) still apply."""
    if not p.get("enabled"):
        return fact("Mutes", "every notification when on; it's off, so nothing is muted")
    schedule = p.get("schedule") or {}
    until = _naive(schedule.get("effectiveUntil"))
    if until and until < now.replace(tzinfo=None):
        return fact("Mutes", f"nothing now: its dates ended on {until.date().isoformat()}")
    which = "the matching alerts" if conditional else "every alert"
    if not schedule:
        return fact("Mutes", f"{which} in {scope_words}, with no end: nothing is sent for them", WARNING if conditional
                    else CRITICAL)
    return fact("Mutes", f"{which} in {scope_words} while its schedule applies: nothing is sent for them then", WARNING)


def _naive(text):
    """A schedule's local date-time (its own time zone, which Azure names the Windows way) as a naive datetime."""
    try:
        return datetime.fromisoformat(str(text)) if text else None
    except ValueError:
        return None

