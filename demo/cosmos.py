"""The Cosmos DB account's Details story (`demo-shop-cosmos`): its orders container is throttled in the last hour at
100% of its busiest partition (the jobs app's queries, named from the request logs), a server error earlier in the day,
autoscale shared by the database with one container on its own RU/s, and a second region a little behind."""

from .base import JOBS_MI, RG, ago, log_table, metric_payload, resource, rid, sends_logs

COSMOS_ID = rid(RG, "Microsoft.DocumentDB/databaseAccounts", "demo-shop-cosmos")
RESOURCES = [resource(RG, "Microsoft.DocumentDB/databaseAccounts", "demo-shop-cosmos", kind="GlobalDocumentDB", properties={
    "provisioningState": "Succeeded", "publicNetworkAccess": "Enabled", "enableAutomaticFailover": True,
    "enableMultipleWriteLocations": False, "disableLocalAuth": False, "backupPolicy": {"type": "Continuous"},
    "consistencyPolicy": {"defaultConsistencyLevel": "Session"}, "capabilities": [],
    "locations": [{"locationName": "Canada Central", "failoverPriority": 0, "isZoneRedundant": True},
                  {"locationName": "Canada East", "failoverPriority": 1, "isZoneRedundant": False}]})]
# {(status, database, container): 24 h of 5-minute points, oldest first}
FAILED = {("429", "shop", "orders"): [0] * 276 + [6, 9, 14, 11, 8, 12], ("503", "shop", "carts"): [0] * 100 + [3] + [0] * 187,
          ("404", "shop", "orders"): [20] * 288}
# One recommendation twice, as Advisor keeps it when a Well-Architected review also tracks it: the tab shows one row.
_ADVICE = {"category": "HighAvailability", "impact": "Medium", "recommendationTypeId": "5de9f2e6-087e-40da-863a-34b7943beed4",
           "resourceMetadata": {"resourceId": COSMOS_ID},
           "shortDescription": {"problem": "Enable service managed failover for Cosmos DB account",
                                "solution": "Enable service managed failover for Cosmos DB account"}}
_REVIEWED = {"learnMoreLink": "https://learn.microsoft.com/azure/cosmos-db/high-availability",
             "review": {"name": "Shop reliability review"}, "sourceSystem": "Review"}
ADVISOR = [{"id": f"{COSMOS_ID}/providers/Microsoft.Advisor/recommendations/{name}", "name": name,
            "type": "microsoft.advisor/recommendations", "subscriptionId": COSMOS_ID.split("/")[2],
            "properties": {**_ADVICE, **extra}}
           for name, extra in (("a1", {}), ("a2", _REVIEWED))]
CONTAINERS = [{"name": "orders", "properties": {"resource": {"partitionKey": {"paths": ["/storeId"]}}}},
              {"name": "carts", "properties": {"resource": {"partitionKey": {"paths": ["/cartId"]}, "defaultTtl": 86400}}},
              {"name": "sessions", "properties": {"resource": {"partitionKey": {"paths": ["/userId"]}, "defaultTtl": -1}}}]


LOGS = [{"code": 429, "mongo": "", "op": "Query", "db": "shop", "coll": "orders", "ip": "10.40.2.15",
         "agent": "azure-cosmos-js/4.1.0", "oid": JOBS_MI, "key": "AadToken", "hits": 60, "newest": ago(minutes=2),
         "charge": 0},
        {"code": 503, "mongo": "", "op": "Upsert", "db": "shop", "coll": "carts", "ip": "10.40.2.18",
         "agent": "azure-cosmos-dotnet/3.40", "oid": "", "key": "PrimaryMasterKey", "hits": 3, "newest": ago(hours=15),
         "charge": 31.5}]


def _metrics(query):
    name, grain = query.get("metricnames"), query.get("interval")
    if name == "TotalRequests" and "StatusCode" in (query.get("$filter") or ""):
        return metric_payload(name, query, {(("StatusCode", c), ("DatabaseName", d), ("CollectionName", k)): v
                                            for (c, d, k), v in FAILED.items()})
    series = {"TotalRequests": {"": [4200] * 24}, "ServiceAvailability": {"": [100] * 24},
              "NormalizedRUConsumption": {(("DatabaseName", "shop"), ("CollectionName", "orders")): [55] * 22 + [100, 100],
                                          (("DatabaseName", "shop"), ("CollectionName", "carts")): [18] * 24,
                                          (("DatabaseName", "shop"), ("CollectionName", "sessions")): [6] * 24},
              "ReplicationLatency": {(("SourceRegion", "Canada Central"), ("TargetRegion", "Canada East")): [12] * 23 + [240]}}
    return metric_payload(name, query, series.get(name, {})) if grain == "PT1H" else metric_payload(name, query, {})


def arm_get(lowered, query):
    """The account's metrics, databases, containers, throughput and diagnostic settings, or None."""
    base = COSMOS_ID.lower()
    if not lowered.startswith(base):
        return None
    rest = lowered[len(base):]
    return {"/providers/microsoft.insights/metrics": lambda: _metrics(query),
            "/providers/microsoft.insights/diagnosticsettings": lambda: sends_logs("DataPlaneRequests"),
            "/sqldatabases": lambda: {"value": [{"name": "shop"}]},
            "/sqldatabases/shop/throughputsettings/default": lambda: {"properties": {"resource": {
                "throughput": 1000, "autoscaleSettings": {"maxThroughput": 10000}}}},
            "/sqldatabases/shop/containers": lambda: {"value": CONTAINERS},
            "/sqldatabases/shop/containers/carts/throughputsettings/default": lambda: {"properties": {"resource": {
                "throughput": 400}}},
            "/sqldatabases/shop/containers/orders/throughputsettings/default": lambda: (404, {"code": "NotFound"}),
            "/sqldatabases/shop/containers/sessions/throughputsettings/default": lambda: (404, {"code": "NotFound"}),
            }.get(rest, lambda: None)()


def logs():
    columns = ["code", "mongo", "op", "db", "coll", "ip", "agent", "oid", "key", "hits", "newest", "charge"]
    return log_table(columns, LOGS, "")
