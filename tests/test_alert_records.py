"""What alert rules read from a saved scope's ServiceNow and monitoring connections."""
from types import SimpleNamespace

import pytest

from healthconsole.core.arm import ArmError
from healthconsole.web import alert_records

RULE = {"servicenow_priority": 2}
SCOPE = {"name": "prod", "connections": {"servicenow": "SN", "newrelic": "NR"}}
HIT = {"id": "/subscriptions/s/resourceGroups/rg/providers/x/y/shop-api", "name": "shop-api", "confidence": "exact"}
WEAK = {**HIT, "name": "api", "confidence": "partial"}


def console(servicenow=(), monitor_list=(), blocked=None):
    integ = {"servicenow": list(servicenow), "monitors": list(monitor_list)}
    return SimpleNamespace(tenant_integrations=lambda arm_client: ({"id": "t"}, "t", integ),
                           servicenow_unavailable=lambda cfg: blocked)


@pytest.fixture(autouse=True)
def no_inventory(monkeypatch):
    monkeypatch.setattr(alert_records.matching, "inventory", lambda *a: [])


def incident(number, priority, matches):
    return {"number": number, "priority": priority, "priority_label": "", "title": "down", "group": "", "matches": matches}


def test_servicenow_alerts_only_on_strong_matches_at_or_above_the_rule_s_priority(monkeypatch):
    monkeypatch.setattr(alert_records.sn_data, "collect", lambda cfg, inv: {"truncated": {"incident": False}, "incidents": [
        incident("INC1", 1, [HIT]), incident("INC2", 3, [HIT]), incident("INC3", 2, [WEAK])]})
    [out] = alert_records.servicenow_records(console([{"name": "SN"}]), None, SCOPE, ["s"], None, RULE)
    assert [(i["key"], i["status"], i["resource_id"]) for i in out["items"]] == [("sn|sn|INC1", "critical", HIT["id"])]


def test_servicenow_says_what_to_set_up_instead_of_alerting_on_nothing():
    [none] = alert_records.servicenow_records(console(), None, {"name": "prod"}, ["s"], None, RULE)
    assert "has no ServiceNow connection" in none["setup"] and none["items"] == []
    [gone] = alert_records.servicenow_records(console(), None, SCOPE, ["s"], None, RULE)
    assert "no ServiceNow connection called SN" in gone["setup"]
    [off] = alert_records.servicenow_records(console([{"name": "SN"}], blocked={"reason": "SN is turned off.", "fix": "Turn it on."}),
                                             None, SCOPE, ["s"], None, RULE)
    assert off["setup"] == "ServiceNow: SN is turned off. Turn it on."


def test_each_monitoring_connection_answers_on_its_own(monkeypatch):
    def connection(monitor, inv):
        if monitor["name"] == "broken":
            raise ArmError("timed out\ndetails")
        return {"available": True, "label": "New Relic", "issues": [
            {"id": "i1", "priority": "critical", "title": "CPU", "condition": "cpu", "policy": "", "entities": ["a"], "matches": [HIT]},
            {"id": "i2", "priority": "info", "title": "note", "condition": "", "policy": "", "entities": [], "matches": [HIT]}]}
    monkeypatch.setattr(alert_records.monitors, "connection", connection)
    monitors = [{"name": "NR", "enabled": True}, {"name": "broken", "enabled": True}, {"name": "off", "enabled": False}]
    scope = {"name": "prod", "connections": {"newrelic": "NR", "datadog": "broken", "x": "off", "y": "missing"}}
    monkeypatch.setitem(alert_records.monitors.PROVIDERS, "datadog", object)
    out = alert_records.monitor_records(console(monitor_list=monitors), None, scope, ["s"], None, RULE)
    assert [i["key"] for i in out[0]["items"]] == ["mon|nr|i1"]  # info isn't an alert
    assert out[1]["error"] == "broken: timed out"
    assert "isn't connected yet" in out[2]["setup"] and "doesn't exist any more" in out[3]["setup"]


def test_a_scope_without_monitoring_says_so():
    [out] = alert_records.monitor_records(console(), None, {"name": "prod", "connections": {"servicenow": "SN"}}, ["s"], None, RULE)
    assert "has no monitoring connection" in out["setup"]
