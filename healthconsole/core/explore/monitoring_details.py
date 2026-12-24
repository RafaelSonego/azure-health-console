"""Details for the monitoring set-up itself: alert rules, action groups, autoscale settings, Application Insights
components and Log Analytics workspaces. Coloured only on what Azure states: a target or workspace that no longer
exists (it answers 404), a rule that sends nothing when it fires, a daily cap reached. Never receivers' addresses,
never a component's keys."""
import json

from .. import ids
from ..alert_detail import duration
from ..arm import gone
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, fact
from .network_reads import props

MAX_CHECKED = 20  # targets asked about one GET each; a rule over a whole subscription names few
SEVERITY = {0: "Sev0, critical", 1: "Sev1, error", 2: "Sev2, warning", 3: "Sev3, informational", 4: "Sev4, verbose"}
OPERATORS = {"greaterthan": ">", "greaterthanorequal": "≥", "lessthan": "<", "lessthanorequal": "≤", "equals": "=",
             "notequals": "≠", "greaterorlessthan": "above or below"}
RECEIVERS = {"emailReceivers": "email", "smsReceivers": "SMS", "voiceReceivers": "voice call",
             "azureAppPushReceivers": "Azure app push", "webhookReceivers": "webhook", "itsmReceivers": "ITSM",
             "logicAppReceivers": "Logic App", "azureFunctionReceivers": "Azure Function",
             "automationRunbookReceivers": "Automation runbook", "eventHubReceivers": "Event Hub",
             "armRoleReceivers": "members of an Azure role"}
RULE_TYPES = ("microsoft.insights/metricalerts", "microsoft.insights/activitylogalerts",
              "microsoft.insights/scheduledqueryrules", "microsoft.alertsmanagement/actionrules",
              "microsoft.alertsmanagement/smartdetectoralertrules")
# A workspace's dataIngestionStatus (Azure's own values) and what it means for data arriving now.
INGESTION = {"respectquota": ("taking in data", HEALTHY), "forceon": ("taking in data, past any cap", HEALTHY),
             "approachingquota": ("close to its daily cap", WARNING),
             "overquota": ("daily cap reached: new data is dropped until the cap resets", CRITICAL),
             "forceoff": ("ingestion is turned off: new data is dropped", CRITICAL),
             "subscriptionsuspended": ("the subscription is suspended: new data is dropped", CRITICAL)}
DELETED = "no longer exists"


def missing(client, resource_ids):
    """The resources among `resource_ids` Azure answers 404 for (deleted), at most MAX_CHECKED asked, at once."""
    asked = [r for r in dict.fromkeys(resource_ids) if "/providers/" in r.lower()][:MAX_CHECKED]
    found = Reads.all(*[lambda r=r: gone(client, r) for r in asked])
    return {r.lower() for r, is_gone in zip(asked, found) if is_gone}


# ------------------------------------------------------------------ alert rules


def alert_rule(client, row, tolerant):
    """A metric, activity log or log search alert rule: is it on, what it watches, and who hears when it fires."""
    p, kind = props(row), row["type"]
    scopes = p.get("scopes") or [c.get("equals") for c in ((p.get("condition") or {}).get("allOf") or [])
                                 if (c.get("field") or "").lower() == "resourceid"]
    gone_ids = missing(client, scopes)
    rule = [fact("Enabled", "yes", HEALTHY) if p.get("enabled", True) is not False
            else fact("Enabled", "no: it never fires", WARNING, setting=True)]
    if p.get("severity") is not None:
        rule.append(fact("Severity", SEVERITY.get(_int(p["severity"]), str(p["severity"]))))
    rule += _conditions(kind, p)
    watched = [fact(ids.name_of(s) or s, f"{DELETED}: this rule can't fire for it", WARNING) if s.lower() in gone_ids
               else fact(ids.name_of(s) or s, _scope_kind(s)) for s in scopes[:MAX_CHECKED]]
    if len(scopes) > MAX_CHECKED:
        watched.append(fact("More", f"{len(scopes) - MAX_CHECKED} more not checked"))
    return [{"title": "Rule", "facts": rule},
            {"title": "Watches", "facts": watched or [fact("Scope", "none set")]},
            {"title": "When it fires", "facts": _notified(client, row, _action_groups(kind, p), scopes, tolerant)}]


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _scope_kind(scope):
    parts = scope.strip("/").split("/")
    return "a whole subscription" if len(parts) == 2 else "a resource group" if len(parts) == 4 else ids.resource_type_of(scope)


def _conditions(kind, p):
    if kind == "microsoft.insights/metricalerts":
        every = (f", checked every {duration(p.get('evaluationFrequency'))} over {duration(p.get('windowSize'))}"
                 if p.get("evaluationFrequency") else "")
        return [fact(f"Condition{every}", _criterion(c)) for c in ((p.get("criteria") or {}).get("allOf") or [])]
    if kind == "microsoft.insights/scheduledqueryrules":
        return [fact("Log search", " ".join((c.get("query") or "").split())[:300]) for c in ((p.get("criteria") or {}).get("allOf") or [])]
    if kind == "microsoft.insights/activitylogalerts":
        matches = [_match(c) for c in (p.get("condition") or {}).get("allOf") or []]
        return [fact("When the Activity Log has", " and ".join(m for m in matches if m))]
    return []


def _match(condition):
    """One activity log condition in words; an anyOf list reads as "a or b"."""
    if condition.get("anyOf"):
        found = [m for m in (_match(c) for c in condition["anyOf"]) if m]
        return f"({' or '.join(found)})" if len(found) > 1 else "".join(found)
    value = condition.get("equals") or ", ".join(condition.get("containsAny") or [])
    return f"{condition.get('field')} = {value}" if condition.get("field") and value else ""


def _criterion(c):
    op = OPERATORS.get((c.get("operator") or "").lower(), c.get("operator") or "")
    what = f"{(c.get('timeAggregation') or '').lower()} {c.get('metricName')}".strip()
    if (c.get("criterionType") or "") == "DynamicThresholdCriterion":
        return f"{what} {op} its learned normal ({(c.get('alertSensitivity') or '').lower()} sensitivity)"
    return f"{what} {op} {c.get('threshold')}"


def _action_groups(kind, p):
    actions = p.get("actions")
    if kind == "microsoft.insights/metricalerts":
        return [a.get("actionGroupId") for a in actions or [] if a.get("actionGroupId")]
    groups = (actions or {}).get("actionGroups") or []
    return [g if isinstance(g, str) else g.get("actionGroupId") for g in groups if g]


def _notified(client, row, group_ids, scopes, tolerant):
    """Its action groups (on, off, deleted); with none, the alert processing rules that add or remove some."""
    if group_ids:
        return group_facts(client, group_ids, tolerant)
    rules = _processing_rules(client, row, scopes, tolerant)
    adds = [r for r in rules if "AddActionGroups" in r["kinds"]]
    facts = [fact("Alert processing rule", f"{r['name']} adds action groups"
                  + (", when its conditions match" if r["conditions"] else ""), HEALTHY) for r in adds]
    facts += [fact("Alert processing rule", f"{r['name']} removes all notifications"
                   + (", on its schedule" if r["schedule"] else ""), None if r["schedule"] else WARNING) for r in rules
              if "RemoveAllActionGroups" in r["kinds"]]
    if not adds:
        facts.insert(0, fact("Action groups", "none, and no alert processing rule adds one: nothing is sent when it "
                                              "fires (it still shows in Azure Monitor's alerts)", WARNING))
    return facts


def group_facts(client, group_ids, tolerant):
    """Each action group: enabled, disabled or deleted (a 404), one Resource Graph query and a GET per unlisted one."""
    known = {r["id"].lower(): r for r in tolerant(lambda: client.query(
        "Resources | where type =~ 'microsoft.insights/actiongroups' and tolower(id) in ("
        + ", ".join(json.dumps(g.lower()) for g in group_ids) + ") | project id, enabled=properties.enabled"), [])}
    gone_ids = missing(client, [g for g in group_ids if g.lower() not in known])
    return [_group_fact(g, known.get(g.lower()), g.lower() in gone_ids) for g in group_ids]


def _group_fact(group_id, row, is_gone):
    name = ids.name_of(group_id)
    if is_gone:
        return fact(f"Action group {name}", f"{DELETED}: nothing is sent through it", WARNING)
    if row is None:
        return fact(f"Action group {name}", "not readable")
    if row.get("enabled") is False:
        return fact(f"Action group {name}", "disabled: nothing is sent through it", WARNING)
    return fact(f"Action group {name}", "enabled", HEALTHY)


def _processing_rules(client, row, scopes, tolerant):
    """Enabled alert processing rules whose scope covers what this rule watches."""
    subs = sorted({ids.subscription_of(s).lower() for s in scopes + [row["id"]] if ids.subscription_of(s)})
    found = tolerant(lambda: client.query(
        "Resources | where type =~ 'microsoft.alertsmanagement/actionrules' and tobool(properties.enabled)"
        " | project id, name, scopes=properties.scopes, actions=properties.actions, conditions=properties.conditions,"
        " schedule=properties.schedule", subscriptions=subs), [])
    watched = [s.lower().rstrip("/") for s in scopes]
    out = []
    for r in found:
        covers = [c.lower().rstrip("/") for c in r.get("scopes") or []]
        if any(w == c or w.startswith(c + "/") for w in watched for c in covers):
            out.append({"name": r["name"], "kinds": {a.get("actionType") for a in r.get("actions") or []},
                        "conditions": bool(r.get("conditions")), "schedule": bool(r.get("schedule"))})
    return out


# ------------------------------------------------------------------ action groups


def action_group(client, row, tolerant):
    """Is it on, how many receivers of each kind (never who), and how many rules use it."""
    p = props(row)
    counts = [(label, len(p.get(key) or [])) for key, label in RECEIVERS.items() if p.get(key)]
    facts = [fact("Enabled", "yes", HEALTHY) if p.get("enabled", True) is not False
             else fact("Enabled", "no: alerts using it send nothing", WARNING),
             fact("Short name", p.get("groupShortName")),
             fact("Sends to", ", ".join(f"{n} {label}" for label, n in counts)) if counts
             else fact("Sends to", "no one: it has no receivers", WARNING)]
    used = tolerant(lambda: [client.query(  # wrapped: an empty answer is an answer, not a failed read
        "Resources | where type in~ (" + ", ".join(json.dumps(t) for t in RULE_TYPES) + ")"
        f" | where tolower(tostring(properties)) contains {json.dumps(row['id'].lower())}"
        " | summarize n=count() by type")], None)
    if used is not None:
        words = ", ".join(f"{r['n']} {_rule_word(r['type'])}" for r in used[0])
        facts.append(fact("Used by", words or "no alert rule in your subscriptions"))
    return [{"title": "Action group", "facts": facts}]


def _rule_word(kind):
    return {"microsoft.insights/metricalerts": "metric alert rule(s)",
            "microsoft.insights/activitylogalerts": "activity log alert rule(s)",
            "microsoft.insights/scheduledqueryrules": "log search alert rule(s)",
            "microsoft.alertsmanagement/actionrules": "alert processing rule(s)",
            "microsoft.alertsmanagement/smartdetectoralertrules": "smart detector rule(s)"}.get(kind.lower(), kind)


# ------------------------------------------------------------------ autoscale, App Insights, Log Analytics


def autoscale_setting(client, row, tolerant):
    p = props(row)
    target = p.get("targetResourceUri") or ""
    facts = [fact("Enabled", "yes", HEALTHY) if p.get("enabled", True) is not False
             else fact("Enabled", "no: it doesn't scale anything", WARNING, setting=True)]
    if target:
        facts.append(fact("Scales", f"{ids.name_of(target)}: {DELETED}, so this setting scales nothing", WARNING)
                     if missing(client, [target]) else fact("Scales", f"{ids.name_of(target)} ({ids.resource_type_of(target)})"))
    return [{"title": "Autoscale setting", "facts": facts, "note": "Its profiles and rules, in words, are on the Scaling tab."}]


def component(client, row, tolerant):
    """Where its data goes (a deleted workspace or a classic resource in yellow), sampling, retention, sign-in."""
    p = props(row)
    workspace = p.get("WorkspaceResourceId") or ""
    if not workspace:
        where = fact("Stores its data in", "no workspace: a classic resource, which Microsoft retired in February 2024;"
                                           " move it to a Log Analytics workspace", WARNING, setting=True)
    elif missing(client, [workspace]):
        where = fact("Stores its data in", f"{ids.name_of(workspace)}, which {DELETED}: the telemetry sent here isn't "
                                           "kept", WARNING)
    else:
        where = fact("Stores its data in", ids.name_of(workspace))
    sampling = p.get("SamplingPercentage")
    return [{"title": "Application Insights", "facts": [
        where,
        fact("Sampling", "keeps everything" if sampling in (None, 100, 100.0) else f"keeps {sampling}% of telemetry"),
        fact("Retention", f"{p['RetentionInDays']} days" if p.get("RetentionInDays") else None),
        fact("Sign-in", "Entra ID only" if p.get("DisableLocalAuth") else "instrumentation key or Entra ID"),
        fact("Kind", p.get("Application_Type"))]}]


def arriving(capping):
    """Whether its data is taken in now, by Azure's ingestion status: dropped past the daily cap is red."""
    capping = capping or {}
    status = (capping.get("dataIngestionStatus") or "").lower()
    words, colour = INGESTION.get(status, (capping.get("dataIngestionStatus"), None))
    resets = capping.get("quotaNextResetTime")
    return fact("Data arriving", (words or "–") + (f" (resets {str(resets)[:16].replace('T', ' ')} UTC)"
                                                   if resets and status == "overquota" else ""), colour)


def workspace(client, row, tolerant):
    """Its daily cap and whether data is being dropped now (Azure's ingestion status), retention, access mode."""
    p = props(row)
    cap = (p.get("workspaceCapping") or {}).get("dailyQuotaGb")
    features = p.get("features") or {}
    return [{"title": "Log Analytics workspace", "facts": [
        arriving(p.get("workspaceCapping")),
        fact("Daily cap", "none" if cap in (None, -1, -1.0) else f"{cap} GB a day"),
        fact("Retention", f"{p['retentionInDays']} days" if p.get("retentionInDays") else None),
        fact("Pricing tier", (p.get("sku") or {}).get("name")),
        fact("Who can read a resource's logs", "anyone who can read the resource" if features.get(
            "enableLogAccessUsingOnlyResourcePermissions") else "only people with access to the workspace")]}]
