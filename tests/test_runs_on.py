from datetime import datetime, timezone

from healthconsole.core.arm import ArmError
from healthconsole.core.explore import runs_on

SUB = "/subscriptions/5e4d3c2b-1a09-4876-b5a4-3c2d1e0f9a8b"
CLUSTER = f"{SUB}/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/shop"
SITE = f"{SUB}/resourceGroups/rg/providers/Microsoft.Web/sites/shop-web"
PLAN = f"{SUB}/resourceGroups/rg/providers/Microsoft.Web/serverfarms/shop-plan"
INSIGHTS = f"{SUB}/resourceGroups/rg/providers/Microsoft.Insights/components/shop-ai"
NODE_RG = "MC_rg_shop"
SET = f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.Compute/virtualMachineScaleSets/aks-web-vmss"
VM = f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.Compute/virtualMachines/jump"
LB = f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.Network/loadBalancers/kubernetes"


def row(rid, rtype, group, **extra):
    return {"id": rid, "name": rid.rsplit("/", 1)[-1], "type": rtype, "resourceGroup": group.lower(), "subscriptionId": "5e4d3c2b-1a09-4876-b5a4-3c2d1e0f9a8b", **extra}


class Client:
    """Resource Graph by what each query asks: the resource's record, the groups it manages, what's in them or named,
    and Resource Health now; the scale set's instances and the Activity Log for Azure's events."""

    def __init__(self, refuse=()):
        self.refuse, self.queries = refuse, []
        self.records = {CLUSTER.lower(): {"id": CLUSTER, "type": "microsoft.containerservice/managedclusters",
                                          "properties": {"nodeResourceGroup": NODE_RG}},
                        SITE.lower(): {"id": SITE, "type": "microsoft.web/sites",
                                       "properties": {"serverFarmId": PLAN, "siteConfig": {"appInsights": INSIGHTS}}}}
        self.managed = {CLUSTER.lower(): [{"name": NODE_RG, "subscriptionId": "5e4d3c2b-1a09-4876-b5a4-3c2d1e0f9a8b"}]}
        self.resources = [row(SET, "microsoft.compute/virtualmachinescalesets", NODE_RG),
                          row(VM, "microsoft.compute/virtualmachines", NODE_RG, properties={"osProfile": {"computerName": "jump"}}),
                          row(LB, "microsoft.network/loadbalancers", NODE_RG),
                          row(f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.Insights/metricAlerts/cpu", "microsoft.insights/metricalerts", NODE_RG),
                          row(f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/kubelet",
                              "microsoft.managedidentity/userassignedidentities", NODE_RG),
                          row(PLAN, "microsoft.web/serverfarms", "rg"), row(INSIGHTS, "microsoft.insights/components", "rg")]
        self.health = {SET.lower(): "Degraded", LB.lower(): "Available"}

    def query(self, kql, subscriptions=None, limit=None):
        self.queries.append(kql)
        if "HealthResources" in kql:
            if "health" in self.refuse:
                raise ArmError("throttled\nmore", 429)
            return [{"target": t, "state": s, "summary": f"{s} now", "since": "2026-11-30T00:00:00Z"}
                    for t, s in self.health.items() if f'"{t}"' in kql]
        if kql.startswith("Resources | where tolower(id) == "):
            if "record" in self.refuse:
                raise ArmError("no access\nmore", 403)
            return [r for key, r in self.records.items() if f'"{key}"' in kql]
        if kql.startswith("resourcecontainers"):
            return next((groups for key, groups in self.managed.items() if f'"{key}"' in kql), [])
        assert kql.startswith("Resources | where ") and "| take " in kql
        named = kql.split("tolower(id) in (dynamic(")[1].split("))")[0] if "tolower(id) in" in kql else "[]"
        in_group = [g for g in (NODE_RG.lower(), "rg") if f'tolower(resourceGroup) in (dynamic(["{g}"]))' in kql]
        return [r for r in self.resources if f'"{r["id"].lower()}"' in named or r["resourceGroup"].lower() in in_group]

    def get_paged(self, path, api_version, params=None, timeout=None):
        assert path == f"{SET}/virtualMachines"
        return [{"id": f"{SET}/virtualMachines/0", "properties": {"osProfile": {"computerName": "aks-web-vmss000000"}}}]

    def get_pages(self, path, api_version, params=None, max_pages=10, timeout=None):
        uri = params["$filter"].split("resourceUri eq '")[1].rstrip("'")
        if uri != SET or "eventTimestamp le" in params["$filter"]:
            return [], False
        return [{"eventDataId": "e1", "eventTimestamp": "2026-11-30T12:18:01Z", "resourceId": f"{SET}/virtualMachines/3".upper(),
                 "category": {"value": "ResourceHealth"},
                 "properties": {"title": "Redeploying due to host failure", "cause": "PlatformInitiated", "details": "host"}}], False


def test_a_cluster_runs_on_what_is_in_its_managed_group_but_not_its_alerts_or_identities():
    out = runs_on.runs_on(Client(), CLUSTER)
    assert out["groups"] == [NODE_RG] and out["errors"] == [] and not out["truncated"]
    names = [r["name"] for r in out["resources"]]
    assert names == ["aks-web-vmss", "jump", "kubernetes"]  # a problem first, then compute before the rest
    first = out["resources"][0]
    assert (first["via"], first["compute"], first["health"], first["display_type"]) == ("managed", True, "Degraded", "VM Scale Set")
    assert first["group"] == NODE_RG  # as Azure names the group, not Resource Graph's lower case
    assert out["resources"][1]["compute"] is True and out["resources"][2]["health"] == "Available"


def test_a_problem_comes_first_even_on_something_that_isnt_compute_and_it_never_lists_itself():
    client = Client()
    client.health = {SET.lower(): "Available", LB.lower(): "Unavailable"}
    client.resources.append(row(CLUSTER, "microsoft.containerservice/managedclusters", NODE_RG))  # as if in its own group
    names = [r["name"] for r in runs_on.runs_on(client, CLUSTER)["resources"]]
    assert names == ["kubernetes", "aks-web-vmss", "jump"]


def test_a_web_app_runs_on_the_plan_its_record_names_not_its_telemetry():
    out = runs_on.runs_on(Client(), SITE)
    assert out["groups"] == [] and [(r["name"], r["via"]) for r in out["resources"]] == [("shop-plan", "named")]


def test_nothing_underneath_is_an_empty_list_and_a_failed_read_is_said():
    client = Client()
    client.records[CLUSTER.lower()]["properties"] = {}
    client.managed = {}
    assert runs_on.runs_on(client, CLUSTER) == {"resources": [], "groups": [], "truncated": False, "errors": []}
    out = runs_on.runs_on(Client(refuse=("record",)), CLUSTER)
    assert out["resources"] == [] and out["errors"] == ["What it runs on: no access"]
    out = runs_on.runs_on(Client(refuse=("health",)), CLUSTER)  # the list still shows, without health
    assert len(out["resources"]) == 3 and out["errors"] == ["Resource Health now: throttled"]
    assert all(r["health"] == "" for r in out["resources"])


def test_azures_events_about_the_vms_underneath_any_resource():
    out = runs_on.events(Client(), CLUSTER, days=30, now=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert out["available"] and out["compute"] == 2 and out["read"] == 2  # one instance now, plus the plain VM
    assert list(out["nodes"]) == ["aks-web-vmss000003"] and out["nodes"]["aks-web-vmss000003"]["gone"]
    assert runs_on.events(Client(), SITE)["compute"] == 0  # nothing to read: no Activity Log call
    assert not runs_on.events(Client(refuse=("record",)), CLUSTER)["available"]


def test_the_routes_read_what_it_runs_on_and_its_events_over_the_configured_days(monkeypatch):
    from flask import Flask
    from healthconsole.core import config
    from healthconsole.web import create_blueprint
    asked = []
    monkeypatch.setattr(runs_on, "runs_on", lambda client, rid: asked.append(("list", rid)) or {"resources": []})
    monkeypatch.setattr(runs_on, "events", lambda client, rid, days: asked.append(("events", rid, days)) or {"days": days})
    settings = config.load("/nonexistent")
    settings["aks"]["host_events_days"] = 9
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: object(), settings, authorize=lambda: None))
    assert app.test_client().get(f"/api/explore/runs-on?id={SITE}").status_code == 200
    assert app.test_client().get(f"/api/explore/runs-on-events?id={SITE}").get_json() == {"days": 9}
    assert asked == [("list", SITE), ("events", SITE, 9)]
