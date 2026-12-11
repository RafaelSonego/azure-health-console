import re
from datetime import datetime, timezone

from healthconsole.core.arm import ArmError
from healthconsole.core.explore import vmss

SET = "/subscriptions/s1/resourceGroups/MC_rg_shop/providers/Microsoft.Compute/virtualMachineScaleSets/aks-web-1-vmss"
NOW = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
HOST = ("The Physical Host in which your VM is running is potentially degraded. The Azure platform will attempt to safely "
        "migrate your VM. You have the option to wait for the completion notification or redeploy your VM before "
        "11/30/2026 12:14 PM UTC time to avoid unexpected disruptions.")


def status(at, title, state=None, summary="Your virtual machine scale set is degraded because 1 out of 8 virtual machines are unavailable."):
    props = {"occuredTime": at, "title": title, "summary": summary}  # Azure's spelling
    if state:
        props["availabilityState"] = state
    return {"properties": props}


def event(n, at, instance, title, cause="PlatformInitiated", details="Unknown"):
    resource = f"{SET}/virtualMachines/{instance}" if instance != "" else SET
    return {"eventDataId": f"e{n}", "eventTimestamp": at, "resourceId": resource.upper(), "category": {"value": "ResourceHealth"},
            "properties": {"title": title, "cause": cause, "details": details, "currentHealthStatus": "Degraded"}}


def vm(instance, power="running"):
    return {"id": f"{SET}/virtualMachines/{instance}", "instanceId": str(instance),
            "properties": {"osProfile": {"computerName": f"aks-web-1-vmss{instance:06d}"}, "provisioningState": "Succeeded",
                           "instanceView": {"statuses": [{"code": "ProvisioningState/succeeded"}, {"code": f"PowerState/{power}"}]}}}


class Client:
    """A scale set with instances 0 and 1 now; instance 3 was removed after a host failure."""

    def __init__(self, refuse=()):
        self.refuse, self.asked = refuse, []
        self.statuses = [{**status("2026-11-30T17:46:50Z", "Available", "Available", "No problems."),
                          "id": f"{SET}/providers/Microsoft.ResourceHealth/availabilityStatuses/current"},
                         status("2026-11-30T12:20:00Z", "Unhealthy"), status("2026-11-30T12:19:00Z", "Degraded"),
                         status("2026-11-28T13:50:00Z", "Degraded"),
                         status("2026-10-01T00:00:00Z", "Degraded")]  # before the window
        self.log = [event(1, "2026-11-28T13:46:06Z", 3, "Degraded performance detected", details=HOST),
                    event(2, "2026-11-30T12:18:01Z", 3, "Redeploying due to host failure", details="An unexpected problem with the host."),
                    event(3, "2026-11-30T12:18:23Z", 3, "Stopping and deallocating", cause="UserInitiated"),
                    event(4, "2026-11-30T12:19:00Z", 3, "Unknown", cause="Unknown"),
                    event(5, "2026-11-30T12:30:00Z", 0, "Unknown", cause="Unknown"),
                    {**event(6, "2026-11-30T12:31:00Z", "", "Create or Update Virtual Machine Scale Set"), "category": {"value": "Administrative"}}]

    def _check(self, what):
        self.asked.append(what)
        if what in self.refuse:
            raise ArmError(f"{what} refused\nmore", 403)

    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        self._check("record")
        assert path == SET
        return {"id": SET, "name": "aks-web-1-vmss",
                "properties": {"virtualMachineProfile": {"osProfile": {"computerNamePrefix": "aks-web-1-vmss"}}}}

    def get_paged(self, path, api_version, params=None, timeout=None):
        if path.endswith("/virtualMachines"):
            self._check("instances")
            assert params == {"$expand": "instanceView"}
            return [vm(0), vm(1, "deallocated")]
        self._check("statuses")
        assert path == f"{SET}/providers/Microsoft.ResourceHealth/availabilityStatuses"
        return self.statuses

    def query(self, kql, subscriptions=None, limit=None):
        self._check("health now")
        assert "HealthResources" in kql and f'startswith "{SET.lower()}/virtualmachines/"' in kql and subscriptions == ["s1"]
        return [{"id": f"{SET}/virtualMachines/1/providers/Microsoft.ResourceHealth/availabilityStatuses/current",
                 "state": "Unavailable", "summary": "Stopped by you.", "since": "2026-11-30T00:00:00Z"}]

    def get_pages(self, path, api_version, params=None, max_pages=10, timeout=None):
        self._check("activity")
        start, end, uri = re.match(r"eventTimestamp ge '([^']+)'(?: and eventTimestamp le '([^']+)')? and resourceUri eq '([^']+)'$",
                                   params["$filter"]).groups()
        assert uri == SET and "resourceId" in params["$select"] and "eventDataId" in params["$select"]
        return [e for e in self.log if e["eventTimestamp"] >= start and (not end or e["eventTimestamp"] <= end)], False


def test_an_instance_is_named_like_azure_names_it_from_its_id():
    assert vmss.computer_name("aks-web-1-vmss", "3") == "aks-web-1-vmss000003"
    assert vmss.computer_name("aks-web-1-vmss", "22") == "aks-web-1-vmss00000m"  # base 36, like the portal's 00000M
    assert vmss.computer_name("aks-web-1-vmss", "1296") == "aks-web-1-vmss000100"
    assert vmss.instance_of(f"{SET}/virtualMachines/22".upper()) == "22" and vmss.instance_of(SET) == ""


def test_instances_show_power_and_health_now_with_their_node_names():
    rows = vmss.instances(Client(), SET)
    assert [(r["instance"], r["name"], r["power"], r["health"]) for r in rows] == [
        ("0", "aks-web-1-vmss000000", "running", ""), ("1", "aks-web-1-vmss000001", "deallocated", "Unavailable")]
    assert rows[1]["health_summary"] == "Stopped by you."
    rows = vmss.instances(Client(refuse=("health now",)), SET)  # no health column, still the list
    assert [r["health"] for r in rows] == ["", ""]


def test_each_day_counts_the_scale_sets_health_changes_and_says_which_instance_and_why():
    out = vmss.health(Client(), SET, days=30, now=NOW)
    assert out["errors"] == [] and not out["partial"]
    days = {d["day"]: d for d in out["history"]}
    assert list(days) == ["2026-11-30", "2026-11-28"]  # newest first; 1 October is outside the 30 days
    day = days["2026-11-30"]
    assert (day["count"], day["worst"]) == (3, "critical")  # Unhealthy beats Degraded and Available
    assert day["messages"][0] == {"text": "Your virtual machine scale set is degraded because 1 out of 8 virtual machines are unavailable.", "count": 2}
    three, zero = day["instances"]  # Azure's own events first, then the most events
    assert (three["instance"], three["name"], three["gone"]) == ("3", "aks-web-1-vmss000003", True)
    assert [e["title"] for e in three["events"]] == ["Redeploying due to host failure", "Stopping and deallocating", "Unknown"]
    assert three["events"][0]["details"] == "An unexpected problem with the host." and three["events"][2]["details"] == ""
    assert (zero["name"], zero["gone"]) == ("aks-web-1-vmss000000", False)
    assert days["2026-11-28"]["worst"] == "warning"
    assert all(i["instance"] != "" for d in out["history"] for i in d["instances"])  # the Administrative event is dropped


def test_the_removed_instance_keeps_azures_events_with_the_redeploy_date():
    out = vmss.health(Client(), SET, days=30, now=NOW)
    assert [r["instance"] for r in out["instances"]] == ["0", "1"]
    (gone,) = out["gone"]
    assert (gone["instance"], gone["name"], gone["events"]) == ("3", "aks-web-1-vmss000003", 4)
    assert [e["title"] for e in gone["azure"]] == ["Redeploying due to host failure", "Degraded performance detected"]
    assert gone["azure"][1]["deadline"] == "2026-11-30T12:14:00Z" and gone["azure"][1]["deadline_passed"]
    assert out["instances"][0]["events"] == 1 and out["instances"][0]["azure"] == []  # "Unknown" isn't Azure's own


def test_a_read_that_fails_is_named_and_the_rest_still_shows():
    out = vmss.health(Client(refuse=("statuses",)), SET, days=30, now=NOW)
    assert out["errors"] == ["Resource Health history: statuses refused"]
    assert [d["day"] for d in out["history"]] == ["2026-11-30", "2026-11-28"]  # the Activity Log's days still show
    assert out["history"][0]["count"] == 0 and out["history"][0]["worst"] == ""
    out = vmss.health(Client(refuse=("record", "activity")), SET, days=30, now=NOW)
    assert out["errors"] == ["The scale set: record refused", "Activity Log: activity refused"]
    assert out["gone"] == [] and out["history"][0]["day"] == "2026-11-30"


def test_the_scale_set_says_its_health_now_from_the_current_status():
    out = vmss.health(Client(), SET, days=30, now=NOW)
    assert out["now"] == {"state": "Available", "summary": "No problems.", "since": "2026-11-30T17:46:50Z"}
    assert vmss.health(Client(refuse=("statuses",)), SET, days=30, now=NOW)["now"] is None  # unread, not "Unknown"


def test_fewer_days_keep_only_those():
    out = vmss.health(Client(), SET, days=2, now=NOW)
    assert [d["day"] for d in out["history"]] == ["2026-11-30"]


def test_the_route_reads_a_scale_set_only_over_the_configured_days(monkeypatch):
    from flask import Flask
    from healthconsole.core import config
    from healthconsole.web import create_blueprint
    asked = []
    monkeypatch.setattr(vmss, "health", lambda client, rid, days: asked.append((rid, days)) or {"days": days})
    settings = config.load("/nonexistent")
    settings["aks"]["host_events_days"] = 14
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: object(), settings, authorize=lambda: None))
    got = app.test_client().get(f"/api/explore/scale-set?id={SET}")
    assert got.status_code == 200 and got.get_json()["days"] == 14 and asked == [(SET, 14)]
    for other in (SET.rsplit("/", 2)[0] + "/virtualMachines/vm1", f"{SET}/virtualMachines/3"):
        assert app.test_client().get(f"/api/explore/scale-set?id={other}").status_code == 400
    assert len(asked) == 1
