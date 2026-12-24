"""The demo's monitoring set-up: one alert rule pages the on-call group, one still watches a public IP deleted last
month, one sends nothing when it fires; an Application Insights component still points at a deleted workspace.
Failure Anomalies watches the shop's component (it fired twice) and a deleted one; the node group has an alert
processing rule that pages on Sev0/Sev1 and a weekend maintenance window that mutes it."""
from datetime import datetime, timedelta, timezone

from .base import NODE_RG, RG, SUBSCRIPTION_ID, resource, rid
from .edge import AI_ID
from .gateway import GW_ID

GROUP_ID = rid(RG, "Microsoft.Insights/actionGroups", "demo-shop-oncall")
STORE_ID = rid(RG, "Microsoft.Storage/storageAccounts", "demoshopst")
# Deleted: Resource Graph no longer lists them and Azure answers 404, as for the real thing.
OLD_IP = rid(RG, "Microsoft.Network/publicIPAddresses", "demo-shop-old-ip")
OLD_LOGS = rid(RG, "Microsoft.OperationalInsights/workspaces", "demo-shop-old-logs")
OLD_AI = rid(RG, "Microsoft.Insights/components", "demo-shop-old-ai")
GONE = {OLD_IP.lower(), OLD_LOGS.lower(), OLD_AI.lower()}
DETECTOR = "Microsoft.AlertsManagement/smartDetectorAlertRules"
ANOMALIES_ID = rid(RG, DETECTOR, "Failure Anomalies - demo-shop-ai")
OLD_ANOMALIES_ID = rid(RG, DETECTOR, "Failure Anomalies - demo-shop-old-ai")
NODE_SCOPE = f"/subscriptions/{SUBSCRIPTION_ID}/resourceGroups/{NODE_RG}"


def _anomalies(component):
    return resource(RG, DETECTOR, f"Failure Anomalies - {component.rsplit('/', 1)[-1]}", properties={
        "description": "Failure Anomalies notifies you of an unusual rise in the rate of failed HTTP requests or dependency calls.",
        "state": "Enabled", "severity": "Sev3", "frequency": "PT1M", "scope": [component],
        "detector": {"id": "FailureAnomaliesDetector", "name": "Failure Anomalies"},
        "actionGroups": {"groupIds": [GROUP_ID]}})


def _processing(name, actions, **props):
    return resource(RG, "Microsoft.AlertsManagement/actionRules", name, properties={
        "enabled": True, "scopes": [NODE_SCOPE], "actions": actions, **props})


def _fired(days, detected, normal):
    started = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": f"{AI_ID}/providers/Microsoft.AlertsManagement/alerts/anomaly-{days}", "name": "Failure Anomalies",
            "type": "microsoft.alertsmanagement/alerts", "subscriptionId": SUBSCRIPTION_ID, "properties": {
                "essentials": {"severity": "Sev3", "monitorCondition": "Resolved", "alertState": "New",
                               "startDateTime": started, "targetResource": AI_ID, "targetResourceName": "demo-shop-ai",
                               "targetResourceGroup": RG, "targetResourceType": "microsoft.insights/components",
                               "monitorService": "Smart Detector", "signalType": "Log", "alertRule": ANOMALIES_ID,
                               "actionStatus": {"isSuppressed": False}},
                "context": {"DetectedFailureRate": detected, "NormalFailureRate": normal}}}


ALERTS = [_fired(2, "6.1% (312/5,104 requests)", "0.4% (over the last 7 days)"),
          _fired(12, "3.0% (95/3,170 requests)", "0.4% (over the last 7 days)")]


def _alert(name, scope, metric, operator, threshold, groups=(), severity=2):
    return resource(RG, "Microsoft.Insights/metricAlerts", name, properties={
        "enabled": True, "severity": severity, "scopes": [scope], "evaluationFrequency": "PT1M", "windowSize": "PT5M",
        "criteria": {"odata.type": "Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria", "allOf": [
            {"name": "c1", "metricName": metric, "operator": operator, "threshold": threshold, "timeAggregation": "Average",
             "criterionType": "StaticThresholdCriterion"}]},
        "actions": [{"actionGroupId": g} for g in groups]})


RESOURCES = [
    resource(RG, "Microsoft.Insights/actionGroups", "demo-shop-oncall", properties={
        "enabled": True, "groupShortName": "shoponcall",
        "emailReceivers": [{"name": "lead", "emailAddress": "lead@contoso.example"},
                           {"name": "ops", "emailAddress": "ops@contoso.example"}],
        "webhookReceivers": [{"name": "itsm", "serviceUri": "https://hooks.contoso.example/alerts"}]}),
    _alert("demo-shop-agw-unhealthy", GW_ID, "UnhealthyHostCount", "GreaterThan", 0, [GROUP_ID], severity=1),
    _alert("demo-shop-old-ip-ddos", OLD_IP, "IfUnderDDoSAttack", "GreaterThan", 0, [GROUP_ID], severity=1),
    _alert("demo-shop-storage-availability", STORE_ID, "Availability", "LessThan", 99),
    resource(RG, "Microsoft.Insights/components", "demo-shop-jobs-ai", kind="web", properties={
        "Application_Type": "web", "WorkspaceResourceId": OLD_LOGS, "SamplingPercentage": 25, "RetentionInDays": 90}),
    _anomalies(AI_ID),
    _anomalies(OLD_AI),
    _processing("demo-shop-page-critical", [{"actionType": "AddActionGroups", "actionGroupIds": [GROUP_ID]}],
                conditions=[{"field": "Severity", "operator": "Equals", "values": ["Sev0", "Sev1"]}]),
    _processing("demo-shop-weekend-maintenance", [{"actionType": "RemoveAllActionGroups"}], schedule={
        "effectiveFrom": "2026-01-01T00:00:00", "timeZone": "Eastern Standard Time", "recurrences": [
            {"recurrenceType": "Weekly", "daysOfWeek": ["Saturday", "Sunday"], "startTime": "22:00:00", "endTime": "06:00:00"}]}),
]


def arm_get(lowered, query):
    """A deleted resource's 404, or None."""
    if lowered in GONE:
        return 404, {"error": {"code": "ResourceNotFound", "message": "The Resource was not found."}}
    return None
