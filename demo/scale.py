"""What scales in the demo, for the Scaling tab: an autoscale setting with schedules and rules on the shop's plan, a plan
that scales by itself with an app on it, a serverless database, Event Hubs auto-inflate; the container app's replicas are in containers.py."""
from .base import RG, resource, rid
from .containers import APPS_ENV_ID  # noqa: F401 (the tests name it here)
from .network import PLAN_ID, SQL_ID

BUS_ID = rid(RG, "Microsoft.ServiceBus/namespaces", "demo-shop-bus")
EVENTS_PLAN_ID = rid(RG, "Microsoft.Web/serverFarms", "demo-shop-events-plan")
CPU = {"metricName": "CpuPercentage", "metricNamespace": "microsoft.web/serverfarms", "metricResourceUri": PLAN_ID,
       "operator": "GreaterThan", "statistic": "Average", "threshold": 70, "timeAggregation": "Average",
       "timeGrain": "PT1M", "timeWindow": "PT10M", "dimensions": [], "dividePerInstance": False}


def _rule(trigger, direction, kind, value, cooldown):
    return {"metricTrigger": trigger, "scaleAction": {"direction": direction, "type": kind, "value": value, "cooldown": cooldown}}


def _autoscale():
    out = _rule(CPU, "Increase", "ChangeCount", "2", "PT5M")
    back = _rule({**CPU, "operator": "LessThan", "threshold": 30, "timeWindow": "PT20M"}, "Decrease", "ChangeCount", "1", "PT10M")
    queue = _rule({**CPU, "metricName": "ActiveMessages", "metricNamespace": "microsoft.servicebus/namespaces",
                   "metricResourceUri": BUS_ID, "threshold": 500, "timeAggregation": "Total", "timeWindow": "PT5M",
                   "dimensions": [{"DimensionName": "EntityName", "Operator": "Equals", "Values": ["orders"]}]},
                  "Increase", "PercentChangeCount", "50", "PT5M")
    return resource(RG, "Microsoft.Insights/autoscalesettings", "demo-shop-plan-autoscale", properties={
        "enabled": True, "targetResourceUri": PLAN_ID, "profiles": [
            {"name": '{"name":"Auto created default scale condition","for":"Business hours"}',
             "capacity": {"minimum": "1", "maximum": "3", "default": "1"}, "rules": [out, back]},
            {"name": "Business hours", "capacity": {"minimum": "2", "maximum": "4", "default": "2"}, "rules": [out, back, queue],
             "recurrence": {"frequency": "Week", "schedule": {"timeZone": "Eastern Standard Time",
                                                              "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
                                                              "hours": [8], "minutes": [0]}}},
            {"name": "Black Friday", "capacity": {"minimum": "4", "maximum": "4", "default": "4"}, "rules": [],
             "fixedDate": {"timeZone": "Eastern Standard Time", "start": "2026-11-27T00:00:00", "end": "2026-11-30T23:59:00"}}]})


RESOURCES = [
    _autoscale(),
    resource(RG, "Microsoft.Web/serverFarms", "demo-shop-events-plan", kind="elastic", sku={"name": "EP1", "tier": "ElasticPremium",
             "capacity": 1}, properties={"status": "Ready", "numberOfSites": 1, "elasticScaleEnabled": True,
                                         "maximumElasticWorkerCount": 20, "currentNumberOfWorkers": 18}),
    resource(RG, "Microsoft.Web/sites", "demo-shop-events", kind="functionapp", properties={
        "state": "Running", "defaultHostName": "demo-shop-events.azurewebsites.net", "httpsOnly": True,
        "serverFarmId": EVENTS_PLAN_ID, "siteConfig": {"minimumElasticInstanceCount": 1, "functionAppScaleLimit": 10,
                                                       "preWarmedInstanceCount": 1}}),
    {**resource(RG, f"Microsoft.Sql/servers/{SQL_ID.rsplit('/', 1)[-1]}/databases", "reports",
                sku={"name": "GP_S_Gen5", "tier": "GeneralPurpose", "family": "Gen5", "capacity": 4},
                properties={"status": "Online", "minCapacity": 0.5, "autoPauseDelay": 60}), "type": "microsoft.sql/servers/databases"},
    resource(RG, "Microsoft.EventHub/namespaces", "demo-shop-hub", sku={"name": "Standard", "tier": "Standard", "capacity": 2},
             properties={"status": "Active", "isAutoInflateEnabled": True, "maximumThroughputUnits": 10}),
]
