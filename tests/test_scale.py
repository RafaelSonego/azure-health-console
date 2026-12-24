"""Scale rules in words (autoscale profiles) and the scaling a resource does itself, from its own record."""
from healthconsole.core.arm import ArmError
from healthconsole.core.explore import runs_on, scale_own, scale_rules, scaling
from healthconsole.core.model import CRITICAL, INFO, WARNING
from tests.conftest import FakeClient

SUB = "/subscriptions/5e4d3c2b-1a09-4876-b5a4-3c2d1e0f9a8b/resourceGroups/rg/providers"
PLAN = f"{SUB}/Microsoft.Web/serverfarms/shop-plan"
SITE = f"{SUB}/Microsoft.Web/sites/shop-web"
QUEUE = f"{SUB}/Microsoft.ServiceBus/namespaces/orders"
RULE = {"metricTrigger": {"metricName": "CpuPercentage", "metricResourceUri": PLAN.upper(), "operator": "GreaterThan",
                          "statistic": "Average", "threshold": 70, "timeAggregation": "Average", "timeGrain": "PT1M",
                          "timeWindow": "PT10M"},
        "scaleAction": {"cooldown": "PT5M", "direction": "Increase", "type": "ChangeCount", "value": "2"}}
SETTING = {"name": "shop-autoscale", "enabled": True, "profiles": [
    {"name": '{"name":"Auto created default scale condition","for":"Business hours"}',
     "capacity": {"minimum": "2", "maximum": "10", "default": "2"}, "rules": [RULE, {
         "metricTrigger": {"metricName": "ActiveMessages", "metricResourceUri": QUEUE, "operator": "LessThan",
                           "threshold": 10.5, "timeAggregation": "Total", "timeWindow": "PT1H", "dividePerInstance": True,
                           "dimensions": [{"DimensionName": "EntityName", "Operator": "Equals", "Values": ["orders", "refunds"]}]},
         "scaleAction": {"cooldown": "PT1H", "direction": "Decrease", "type": "PercentChangeCount", "value": "20"}}]},
    {"name": "Business hours", "capacity": {"minimum": "4", "maximum": "20", "default": "4"},
     "recurrence": {"frequency": "Week", "schedule": {"timeZone": "Eastern Standard Time", "days": ["Monday", "Friday"],
                                                      "hours": [8], "minutes": [30]}},
     "rules": [{"metricTrigger": RULE["metricTrigger"], "scaleAction": {"direction": "Increase", "type": "ExactCount", "value": "1"}}]},
    {"name": "Black Friday", "capacity": {"minimum": "10", "maximum": "30", "default": "10"},
     "fixedDate": {"timeZone": "UTC", "start": "2026-11-27T00:00:00Z", "end": "2026-11-30T23:59:00Z"}, "rules": []}]}


def test_each_profile_says_when_it_applies_and_its_range():
    default, weekly, fixed = scale_rules.profiles(SETTING, PLAN)
    assert default["name"] == "Auto created default scale condition (used when “Business hours” doesn't apply)"
    assert default["when"] == "Always, when no scheduled profile applies"
    assert (default["min"], default["default"], default["max"]) == ("2", "2", "10")
    assert weekly["when"] == "Every Mon, Fri from 08:30 (Eastern Standard Time)"
    assert fixed["when"] == "From 2026-11-27 00:00 to 2026-11-30 23:59 (UTC)" and fixed["rules"] == []
    assert scale_rules.profile_name("{not json") == "{not json" and scale_rules.profile_name("Nights") == "Nights"


def test_each_rule_reads_as_metric_condition_action_and_wait():
    out, down = scale_rules.profiles(SETTING, PLAN)[0]["rules"]
    assert out == {"metric": "CpuPercentage", "of": "", "of_id": PLAN.upper(), "condition": "average over 10 min > 70",
                   "then": "add 2 instances", "cooldown": "5 min"}  # its own metric: no "read from" name
    assert down["of"] == "orders" and down["then"] == "remove 20% of instances" and down["cooldown"] == "1 h"
    assert down["condition"] == "total per instance over 1 h < 10.5, where EntityName is orders or refunds"
    assert scale_rules.profiles(SETTING, PLAN)[1]["rules"][0]["then"] == "set to 1 instance"
    assert scale_rules.action({"direction": "Decrease", "type": "ServiceAllowedNextValue"}) == "remove to the next size the service allows"


def test_an_autoscale_item_carries_its_profiles():
    [item] = scaling.items_for({"id": PLAN, "type": scale_own.PLAN, "sku": {"capacity": 10}}, [SETTING])
    assert item["max"] == 30 and [p["name"] for p in item["profiles"]][1:] == ["Business hours", "Black Friday"]


def _plan(**props):
    return {"id": PLAN, "type": scale_own.PLAN, "kind": "app", "sku": {"name": "P1v3", "capacity": 3}, "properties": props}


def test_a_plan_with_automatic_scaling_shows_its_range_and_an_ordinary_plan_shows_nothing_of_its_own():
    [item] = scale_own.items(_plan(elasticScaleEnabled=True, maximumElasticWorkerCount=20, currentNumberOfWorkers=5), "shop-plan")
    assert (item["kind"], item["current"], item["min"], item["max"]) == ("automatic scaling", 5, 3, 20)
    premium = {**_plan(maximumElasticWorkerCount=8), "kind": "elastic"}  # Elastic Premium scales without the flag
    assert scale_own.items(premium, "p")[0]["max"] == 8
    assert scale_own.items(_plan(maximumElasticWorkerCount=20), "p") == []


def test_an_app_shows_its_own_limits_only_where_they_mean_something():
    site = {"name": "shop-web", "properties": {"siteConfig": {"functionAppScaleLimit": 0, "minimumElasticInstanceCount": 2,
                                                              "preWarmedInstanceCount": 1, "appSettings": [{"name": "KEY", "value": "secret"}]}}}
    assert scale_own.site(site, _plan()) == [] and scale_own.site(site, None) == []  # every app carries a 1; only elastic plans use it
    [item] = scale_own.site(site, _plan(elasticScaleEnabled=True))
    assert (item["min"], item["max"]) == (2, None) and "2 always ready, 1 pre-warmed" in item["detail"] and "secret" not in str(item)
    site["properties"]["siteConfig"]["functionAppScaleLimit"] = 12
    assert scale_own.site(site, _plan(elasticScaleEnabled=True))[0]["max"] == 12
    flex = {"name": "jobs", "properties": {"functionAppConfig": {"scaleAndConcurrency": {
        "maximumInstanceCount": 40, "instanceMemoryMB": 2048, "alwaysReady": [{"name": "http", "instanceCount": 2}, {"instanceCount": 1}]}}}}
    assert [(i["kind"], i["min"], i["max"]) for i in scale_own.site(flex, None)] == [("Flex Consumption", 3, 40)]


def test_event_hubs_serverless_sql_kusto_and_container_apps_say_how_they_scale():
    hubs = {"type": "Microsoft.EventHub/namespaces", "sku": {"capacity": 4},
            "properties": {"isAutoInflateEnabled": True, "maximumThroughputUnits": 10}}
    assert [(i["kind"], i["current"], i["max"]) for i in scale_own.items(hubs, "h")] == [("auto-inflate", 4, 10)]
    assert scale_own.items({**hubs, "properties": {"isAutoInflateEnabled": False}}, "h") == []
    db = {"type": "microsoft.sql/servers/databases", "sku": {"name": "GP_S_Gen5", "capacity": 4},
          "properties": {"minCapacity": 0.5, "autoPauseDelay": 60}}
    [item] = scale_own.items(db, "orders")
    assert (item["min"], item["max"]) == (0.5, 4) and "pauses after 60 minutes" in item["detail"]
    assert "never pauses" in scale_own.items({**db, "properties": {"minCapacity": 1, "autoPauseDelay": -1}}, "o")[0]["detail"]
    assert scale_own.items({**db, "sku": {"name": "GP_Gen5", "capacity": 4}}, "o") == []
    kusto = {"type": "microsoft.kusto/clusters", "sku": {"capacity": 2},
             "properties": {"optimizedAutoscale": {"isEnabled": True, "minimum": 2, "maximum": 10}}}
    assert [(i["current"], i["min"], i["max"]) for i in scale_own.items(kusto, "k")] == [(2, 2, 10)]
    assert scale_own.items({**kusto, "properties": {"optimizedAutoscale": {"isEnabled": False, "minimum": 2, "maximum": 10}}}, "k") == []
    app = {"type": "microsoft.app/containerapps", "properties": {"template": {"scale": {"minReplicas": 1, "maxReplicas": 8, "rules": [
        {"name": "web", "http": {"metadata": {"concurrentRequests": "50"}}},
        {"name": "queue", "custom": {"type": "azure-servicebus", "metadata": {"queueName": "orders"},
                                     "auth": [{"secretRef": "sb-connection", "triggerParameter": "connection"}]}}]}}}}
    [item] = scale_own.items(app, "api")
    assert item["settings"] == [["web", "http concurrentRequests 50"], ["queue", "azure-servicebus queueName orders"]]
    assert "sb-connection" not in str(item) and (item["min"], item["max"]) == (1, 8)


def test_a_cluster_shows_its_autoscaler_settings_in_words_when_a_pool_autoscales():
    props = {"autoScalerProfile": {"scan-interval": "10s", "expander": "random", "new-future-flag": "x", "ignored": None},
             "agentPoolProfiles": [{"name": "user", "enableAutoScaling": True, "count": 3, "minCount": 1, "maxCount": 5}]}
    cluster = {"id": f"{SUB}/Microsoft.ContainerService/managedClusters/shop", "type": scale_own.AKS, "properties": props}
    props["agentPoolProfiles"].append({"name": "system", "mode": "System", "count": 2, "vmSize": "D4"})
    autoscaler, user, system = scaling.items_for(cluster, [])
    assert (autoscaler["kind"], autoscaler["status"]) == ("cluster autoscaler", None)  # set-up, not a finding: no pill
    assert autoscaler["detail"] == "On for 1 of 2 node pools; below, how it adds and removes their nodes."
    assert user["detail"] == "user pool: runs your workloads"  # no VM size read: left out
    assert system["detail"].startswith("D4, system pool: runs Kubernetes' own pods") and system["status"] == INFO
    assert system["detail"].endswith("; autoscaling disabled")
    props["agentPoolProfiles"][0].update(vmSize="D8", scaleSetPriority="Spot")
    assert scaling.items_for(cluster, [])[1]["detail"] == "D8, user pool: runs your workloads; Spot: Azure may take its nodes back"
    settings = scaling.items_for(cluster, [])[0]["settings"]
    assert settings == [["How often it checks for pending pods", "10s"], ["Which pool it grows first", "random"], ["new-future-flag", "x"]]
    props["agentPoolProfiles"][0]["enableAutoScaling"] = False
    assert [i["kind"] for i in scaling.items_for(cluster, [])] == ["node pool", "node pool"]


def test_an_app_on_an_elastic_plan_shows_its_limits_then_the_plan_s_scaling():
    site = {"id": SITE, "name": "shop-web", "type": scale_own.SITE,
            "properties": {"serverFarmId": PLAN, "siteConfig": {"minimumElasticInstanceCount": 2, "functionAppScaleLimit": 6}}}
    plan = _plan(elasticScaleEnabled=True, maximumElasticWorkerCount=20, currentNumberOfWorkers=20)
    client = FakeClient(query_handlers=[("autoscalesettings", lambda q: []),
                                        ("tolower(id) ==", lambda q: [site] if "sites" in q else [plan])])
    out = scaling.scaling(client, SITE)
    assert [(i["kind"], i["max"], i["status"]) for i in out["items"]] == [("app's own limits", 6, INFO), ("automatic scaling", 20, CRITICAL)]
    assert "shop-plan" in out["note"] and all("kind" in q for q in client.queries if "tolower(id) ==" in q)


def test_a_resource_nothing_scales_says_its_capacity_stays_put():
    db = {"id": f"{SUB}/Microsoft.Sql/servers/s/databases/orders", "type": "microsoft.sql/servers/databases",
          "sku": {"name": "GP_Gen5", "capacity": 4}, "properties": {}}
    client = FakeClient(query_handlers=[("autoscalesettings", lambda q: []), ("tolower(id) ==", lambda q: [db])])
    [item] = scaling.scaling(client, db["id"])["items"]
    assert item["kind"] == "fixed" and item["detail"] == "Nothing scales it: capacity stays at 4 (GP_Gen5) until someone changes it."
    hubs = {"id": "h", "type": "microsoft.eventhub/namespaces", "sku": {"capacity": 9},
            "properties": {"isAutoInflateEnabled": True, "maximumThroughputUnits": 10}}
    assert scaling.items_for(hubs, [])[0]["status"] == WARNING  # 9 of 10: near its maximum, like an autoscale setting


def test_what_runs_on_a_plan_is_every_app_that_names_it_with_health_now():
    web = {"id": SITE, "name": "shop-web", "type": "microsoft.web/sites", "kind": "app", "resourceGroup": "rg"}
    jobs = {**web, "id": f"{SUB}/Microsoft.Web/sites/shop-jobs", "name": "shop-jobs", "kind": "functionapp"}
    health = [{"target": jobs["id"].lower(), "state": "Degraded", "summary": "Slow", "since": ""}]
    client = FakeClient(query_handlers=[("HealthResources", lambda q: health), ("serverFarmId", lambda q: [web, jobs])])
    out = runs_on.hosted(client, PLAN.upper())
    assert [r["name"] for r in out["resources"]] == ["shop-jobs", "shop-web"]  # the problem first
    assert out["resources"][0]["health"] == "Degraded" and out["resources"][0]["group"] == "rg"
    assert f'tolower(tostring(properties.serverFarmId)) == "{PLAN.lower()}"' in client.queries[0]
    env = f"{SUB}/Microsoft.App/managedEnvironments/apps"
    runs_on.hosted(client, env)
    assert "properties.managedEnvironmentId" in client.queries[-1] and "properties.environmentId" in client.queries[-1]


def test_a_type_that_hosts_nothing_asks_azure_nothing_and_a_refusal_is_said():
    client = FakeClient()
    assert runs_on.hosted(client, SITE) == {"resources": [], "groups": [], "truncated": False, "errors": []}
    assert client.queries == []

    def refuse(q):
        raise ArmError("no access\nmore", 403)
    out = runs_on.hosted(FakeClient(query_handlers=[("serverFarmId", refuse)]), PLAN)
    assert out["errors"] == ["What runs on it: no access"]


def test_a_minimum_as_high_as_the_maximum_is_a_fixed_size_not_a_limit_reached():
    from healthconsole.core import health
    from healthconsole.core.model import Node
    fixed = _plan(elasticScaleEnabled=True, maximumElasticWorkerCount=3, currentNumberOfWorkers=3)
    [item] = scaling.items_for(fixed, [])
    assert item["status"] == INFO and "a fixed size, not a limit reached" in item["detail"]
    node = Node(id=PLAN.lower(), name="shop-plan", type=scale_own.PLAN, display_type="App Service plan", hop=0, properties=fixed)
    assert health._scaling_signals(node, []) == []
    grown = _plan(elasticScaleEnabled=True, maximumElasticWorkerCount=5, currentNumberOfWorkers=5)
    assert scaling.items_for(grown, [])[0]["status"] == CRITICAL
    pinned = {"name": "pinned", "enabled": True, "profiles": [{"capacity": {"minimum": "3", "maximum": "3"}}]}
    assert scaling.items_for(_plan(), [pinned])[0]["status"] == INFO
    pool = {"properties": {"agentPoolProfiles": [{"name": "user", "enableAutoScaling": True, "count": 4, "minCount": 4,
                                                  "maxCount": 4}]}}
    assert scaling.items_for(pool, [])[0]["status"] == INFO


def test_triage_leaves_out_an_autoscale_setting_whose_minimum_is_its_maximum():
    from healthconsole.core import triage
    sent = []
    triage._autoscale(FakeClient(query_handlers=[("autoscalesettings", lambda q: sent.append(q) or [])]), ["s"], "", {})
    assert "where minCap < maxCap" in sent[0]
