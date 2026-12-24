"""The App Configuration story (`demo-shop-config`): requests refused for its limit in the last hour with the quota
near full, the jobs app's identity and the deploy pipeline holding data roles, some requests made with an access key,
and its request log naming who asked."""
from .base import RG, ago, log_table, metric_payload, resource, rid, sends_logs

CONFIG_ID = rid(RG, "Microsoft.AppConfiguration/configurationStores", "demo-shop-config")
RESOURCES = [resource(RG, "Microsoft.AppConfiguration/configurationStores", "demo-shop-config", sku={"name": "standard"},
                      properties={"provisioningState": "Succeeded", "publicNetworkAccess": "Enabled",
                                  "disableLocalAuth": False, "softDeleteRetentionInDays": 7, "enablePurgeProtection": False,
                                  "defaultKeyValueRevisionRetentionPeriodInSeconds": 2592000, "encryption": {}})]
DATA_READER, DATA_OWNER = "516239f1-63e1-4d78-a4de-a74fb236a071", "5ae67dd6-50cb-40e7-96ff-dc2bfa4b606b"
ROLES = [(DATA_READER, "App Configuration Data Reader", ["Microsoft.AppConfiguration/configurationStores/*/read"]),
         (DATA_OWNER, "App Configuration Data Owner", ["Microsoft.AppConfiguration/configurationStores/*/read",
                                                       "Microsoft.AppConfiguration/configurationStores/*/write"])]
DAY = 288  # 5-minute points
STEADY = [300] * (DAY - 12)
METRICS = {"ThrottledHttpRequestCount": {"": [0] * (DAY - 12) + [0, 0, 0, 40, 120, 260, 300, 280, 150, 60, 20, 0]},
           "RequestQuotaUsage": {"": [35] * (DAY - 12) + [60, 70, 85, 96, 99, 99, 98, 97, 90, 80, 70, 60]},
           "HttpIncomingRequestDuration": {"": [12] * (DAY - 12) + [40] * 12}}
REQUESTS = {"": STEADY + [2500] * 12,
            "Authentication": {(("Authentication", "Bearer"),): STEADY + [2400] * 12,
                               (("Authentication", "HMAC"),): [0] * (DAY - 12) + [100] * 12},
            "StatusCode": {(("StatusCode", "200"),): STEADY + [1400] * 12,
                           (("StatusCode", "304"),): [0] * DAY,
                           (("StatusCode", "429"),): [0] * (DAY - 12) + [0, 0, 0, 40, 120, 260, 300, 280, 150, 60, 20, 0],
                           (("StatusCode", "500"),): [0] * (DAY - 2) + [0, 3]}}
CALLER_COLUMNS = ["oid", "key", "ip", "hits", "limited", "failed", "refused", "newest", "agent"]


def callers(jobs_mi):
    return [{"oid": jobs_mi, "key": False, "ip": "10.40.2.10", "hits": 61200, "limited": 1150, "failed": 3, "refused": 0,
             "newest": ago(minutes=2), "agent": "Microsoft.Extensions.Configuration.AzureAppConfiguration/8.0.0"},
            {"oid": "", "key": True, "ip": "203.0.113.24", "hits": 1200, "limited": 80, "failed": 0, "refused": 0,
             "newest": ago(minutes=9), "agent": "python-requests/2.32"},
            {"oid": "", "key": False, "ip": "198.51.100.7", "hits": 40, "limited": 0, "failed": 0, "refused": 40,
             "newest": ago(hours=3), "agent": "curl/8.4.0"}]


def assignments(scope_role):
    """Role assignments as ARM lists them, for (principal, type, role, scope)."""
    return [{"id": f"{scope}/providers/Microsoft.Authorization/roleAssignments/cfg-{n}", "name": f"cfg-{n}", "properties": {
        "principalId": who, "principalType": kind, "scope": scope,
        "roleDefinitionId": f"/providers/Microsoft.Authorization/roleDefinitions/{role}"}}
        for n, (who, kind, role, scope) in enumerate(scope_role)]


def logs(jobs_mi):
    return log_table(CALLER_COLUMNS, callers(jobs_mi))


def arm_get(lowered, query):
    base = CONFIG_ID.lower()
    if lowered == f"{base}/replicas":
        return {"value": []}
    if lowered == f"{base}/providers/microsoft.insights/diagnosticsettings":
        return sends_logs("HttpRequest")
    if lowered == f"{base}/providers/microsoft.insights/metrics":
        name, split = query.get("metricnames"), (query.get("$filter") or "").split(" eq ")[0]
        series = REQUESTS.get(split or "", {"": REQUESTS[""]}) if name == "HttpIncomingRequestCount" else METRICS.get(name, {})
        return metric_payload(name, query, series if isinstance(series, dict) else {"": series})
    return None
