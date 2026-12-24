"""Smart detector rules (Failure Anomalies) and alert processing rules: whether they can fire or reach anyone, and
what a processing rule adds or mutes, in words."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import SUB
from tests.test_monitoring_details import GROUP, rid, tab

COMPONENT = rid("Microsoft.Insights/components", "shop-appi")
NOW = datetime.now(timezone.utc)


def detector(state="Enabled", groups=(GROUP,), scope=(COMPONENT,)):
    return {"id": rid("Microsoft.AlertsManagement/smartDetectorAlertRules", "Failure Anomalies - shop-appi"),
            "name": "Failure Anomalies - shop-appi", "type": "microsoft.alertsmanagement/smartdetectoralertrules",
            "properties": {"state": state, "severity": "Sev3", "scope": list(scope), "frequency": "PT1M",
                           "detector": {"id": "FailureAnomaliesDetector", "name": "Failure Anomalies"},
                           "actionGroups": {"groupIds": list(groups)}, "throttling": {"duration": "PT1H"}}}


def fired(hours, condition="Resolved"):
    return {"started": (NOW - timedelta(hours=hours)).isoformat(), "condition": condition, "target": "shop-appi",
            "detected": "4.0% (475/11,751 requests)", "normal": "0.0% (over the last 7 days)"}


def test_a_failure_anomalies_rule_on_a_deleted_component_says_it_watches_nothing():
    found = tab(detector(), queries={"actiongroups": lambda kql: [{"id": GROUP, "enabled": True}],
                                     "alertsmanagementresources": lambda kql: []})
    assert found["Watches"]["shop-appi"] == ("no longer exists: this rule can't fire, it watches nothing", WARNING)
    assert found["Rule"]["Severity"][0] == "Sev3, informational" and found["Rule"]["Quiet after firing"][0] == "1 h"
    assert found["When it fires"]["Action group oncall"] == ("enabled", HEALTHY)
    assert found["Raised, last 30 days (0)"] == {"Alerts": ("none", None)}
    kept = tab(detector(), gets={COMPONENT: {"id": COMPONENT}},
               queries={"actiongroups": lambda kql: [{"id": GROUP, "enabled": True}]})
    assert kept["Watches"]["shop-appi"] == ("Application Insights component", None)


def test_a_failure_anomalies_rule_says_who_hears_and_what_it_raised():
    silent = tab(detector(state="Disabled", groups=()), gets={COMPONENT: {"id": COMPONENT}},
                 queries={"alertsmanagementresources": lambda kql: [fired(2, "Fired")] + [fired(30 + h) for h in range(6)]})
    assert silent["Rule"]["Enabled"] == ("no: it never fires", WARNING)
    assert silent["When it fires"]["Action groups"][1] == WARNING
    raised = silent["Raised, last 30 days (7)"]
    assert raised["2 h ago"] == ("still fired, failure rate 4.0% (475/11,751 requests) against a normal 0.0% "
                                 "(over the last 7 days), shop-appi", None)
    assert raised["More"][0] == "2 older" and len(raised) == 6


def rule(actions, enabled=True, conditions=None, schedule=None, scopes=(f"/subscriptions/{SUB}",)):
    return {"id": rid("Microsoft.AlertsManagement/actionRules", "ops-rule"), "name": "ops-rule",
            "type": "microsoft.alertsmanagement/actionrules",
            "properties": {"enabled": enabled, "scopes": list(scopes), "actions": actions, "conditions": conditions,
                           "schedule": schedule}}


MUTE = [{"actionType": "RemoveAllActionGroups"}]
NAMES = {"resourcecontainers": lambda kql: [{"subscriptionId": SUB, "name": "shop-dev"}]}


def test_a_processing_rule_that_adds_groups_says_which_alerts_and_checks_each_group():
    gone = rid("Microsoft.Insights/actionGroups", "old-oncall")
    found = tab(rule([{"actionType": "AddActionGroups", "actionGroupIds": [GROUP, gone]}],
                     conditions=[{"field": "Severity", "operator": "Equals", "values": ["Sev0", "Sev1"]},
                                 {"field": "Description", "operator": "Contains", "values": ["(ops)"]}]),
                queries={**NAMES, "actiongroups": lambda kql: [{"id": GROUP, "enabled": True}]})
    assert found["Alert processing rule"]["Applies to"][0] == "the whole subscription shop-dev"
    assert found["Alert processing rule"]["Alerts it matches"][0] == "severity is Sev0 or Sev1; description contains (ops)"
    assert found["Alert processing rule"]["When"][0] == "always"
    assert found["Adds these action groups"]["Action group old-oncall"][1] == WARNING
    assert "Muted, last 30 days" not in found


def test_a_rule_muting_everything_with_no_end_is_red_and_off_or_ended_is_plain():
    muted = tab(rule(MUTE), queries={**NAMES, "isSuppressed": lambda kql: [
        {"n": 4, "latest": (NOW - timedelta(hours=3)).isoformat()}]})
    assert muted["Alert processing rule"]["Mutes"] == (
        "every alert in the whole subscription shop-dev, with no end: nothing is sent for them", CRITICAL)
    assert muted["Muted, last 30 days"]["Alerts there with notifications removed"][0].startswith("4, the latest 3 h ago")
    some = tab(rule(MUTE, conditions=[{"field": "Severity", "operator": "Equals", "values": ["Sev4"]}]), queries=NAMES)
    assert some["Alert processing rule"]["Mutes"][1] == WARNING
    off = tab(rule(MUTE, enabled=False), queries=NAMES)
    assert off["Alert processing rule"]["Mutes"][1] is None and off["Alert processing rule"]["Enabled"][0].startswith("no")
    ended = tab(rule(MUTE, schedule={"effectiveFrom": "2025-01-01T00:00:00", "effectiveUntil": "2025-01-02T06:00:00",
                                     "timeZone": "Eastern Standard Time"}), queries=NAMES)
    assert ended["Alert processing rule"]["Mutes"] == ("nothing now: its dates ended on 2025-01-02", None)


def test_a_scheduled_mute_reads_its_window_in_words_and_is_yellow():
    weekly = {"effectiveFrom": "2026-01-01T00:00:00", "timeZone": "Eastern Standard Time", "recurrences": [
        {"recurrenceType": "Weekly", "daysOfWeek": ["Saturday", "Sunday"], "startTime": "22:00:00", "endTime": "06:00:00"},
        {"recurrenceType": "Daily", "startTime": "02:00:00", "endTime": "03:00:00"}]}
    found = tab(rule(MUTE, schedule=weekly, scopes=(f"/subscriptions/{SUB}/resourceGroups/rg-shop",)), queries=NAMES)
    facts = found["Alert processing rule"]
    assert facts["When"][0] == ("from 2026-01-01 00:00, with no end (Eastern Standard Time); every Sat, Sun 22:00–06:00, "
                                "daily 02:00–03:00")
    assert facts["Mutes"] == ("every alert in resource group rg-shop while its schedule applies: nothing is sent for "
                              "them then", WARNING)


def test_a_muted_count_azure_refuses_says_not_readable_not_none():
    from healthconsole.core.arm import ArmError

    def refused(kql):
        raise ArmError("Azure returned 400: ParserFailure", 400)
    found = tab(rule(MUTE), queries={**NAMES, "isSuppressed": refused})
    assert found["Muted, last 30 days"]["Alerts there with notifications removed"] == ("not readable", None)
    assert tab(rule(MUTE), queries=NAMES)["Muted, last 30 days"]["Alerts there with notifications removed"][0] == "none"


def test_the_alert_types_are_named_in_words():
    from healthconsole.core.taxonomy import display_name
    assert [display_name(t) for t in ("microsoft.alertsmanagement/actionrules", "microsoft.alertsmanagement/smartdetectoralertrules",
                                      "microsoft.insights/activitylogalerts", "microsoft.insights/autoscalesettings")] \
        == ["Alert Processing Rule", "Smart Detector Alert Rule", "Activity Log Alert", "Autoscale Setting"]
