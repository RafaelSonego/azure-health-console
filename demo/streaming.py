"""The streaming and search story: `demo-shop-orders-stream`, a degraded Stream Analytics job with errors and a backlog
in the last hour, streaming units near their limit and its execution log saying why; and `demo-shop-search`, an AI
Search service on one replica throttling queries, with a shared private link nobody approved."""
from .base import RG, ago, log_table, metric_payload, resource, rid, sends_logs

JOB_ID = rid(RG, "Microsoft.StreamAnalytics/streamingjobs", "demo-shop-orders-stream")
SEARCH_ID = rid(RG, "Microsoft.Search/searchServices", "demo-shop-search")
JOB_PROPS = {"jobState": "Degraded", "provisioningState": "Succeeded", "sku": {"name": "StandardV2"},
             "outputErrorPolicy": "Stop", "eventsOutOfOrderPolicy": "Adjust", "compatibilityLevel": "1.2",
             "lastOutputEventTime": ago(minutes=4)}
EVENT_HUB = {"serviceBusNamespace": "demo-shop-events", "eventHubName": "orders", "sharedAccessPolicyName": "listen",
             "sharedAccessPolicyKey": None, "consumerGroupName": "stream"}
BLOB = {"storageAccounts": [{"accountName": "demoshopst", "accountKey": None}], "container": "reference"}
INPUTS = [
    {"name": "orders-in", "properties": {"type": "Stream", "datasource": {"type": "Microsoft.ServiceBus/EventHub",
                                                                          "properties": EVENT_HUB}}},
    {"name": "stores-ref", "properties": {"type": "Reference", "datasource": {"type": "Microsoft.Storage/Blob",
                                                                              "properties": BLOB}}}]
OUTPUTS = [{"name": "orders-sql", "properties": {"datasource": {"type": "Microsoft.Sql/Server/Database", "properties": {
    "server": "demo-shop-sql", "database": "orders", "table": "OrderTotals", "user": "stream", "password": None}}}}]
QUERY_TEXT = "SELECT * INTO [orders-sql] FROM [orders-in] -- demo-query-secret"
RESOURCES = [resource(RG, "Microsoft.StreamAnalytics/streamingjobs", "demo-shop-orders-stream",
                      properties={k: v for k, v in JOB_PROPS.items() if k != "lastOutputEventTime"}),
             resource(RG, "Microsoft.Search/searchServices", "demo-shop-search", sku={"name": "standard"}, properties={
                 "status": "running", "replicaCount": 1, "partitionCount": 1, "publicNetworkAccess": "Enabled",
                 "disableLocalAuth": False, "authOptions": {"aadOrApiKey": {"aadAuthFailureMode": "http401WithBearerChallenge"}},
                 "semanticSearch": "free", "hostingMode": "default", "upgradeAvailable": "available",
                 "networkRuleSet": {"ipRules": [{"value": "203.0.113.0/24"}]}, "encryptionWithCmk": {"enforcement": "Unspecified"}})]
DAY = 288
LAST_HOUR = 12
JOB_METRICS = {"InputEvents": [900] * DAY, "OutputEvents": [900] * (DAY - LAST_HOUR) + [600] * LAST_HOUR,
               "Errors": [0] * (DAY - LAST_HOUR) + [0, 0, 4, 9, 12, 8, 6, 3, 2, 5, 7, 4],
               "ConversionErrors": [0] * (DAY - LAST_HOUR) + [0] * 10 + [2, 1], "DeserializationError": [0] * DAY,
               "InputEventsSourcesBacklogged": [0] * (DAY - LAST_HOUR) + [0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
               "OutputWatermarkDelaySeconds": [5] * (DAY - LAST_HOUR) + [40, 80, 120, 160, 200, 240, 260, 280, 300, 310,
                                                                         320, 330],
               "ResourceUtilization": [45] * (DAY - LAST_HOUR) + [70, 78, 84, 88, 90, 91, 90, 89, 88, 87, 86, 85]}
SEARCH_METRICS = {"SearchQueriesPerSecond": [12] * (DAY - LAST_HOUR) + [40] * LAST_HOUR,
                  "ThrottledSearchQueriesPercentage": [0] * (DAY - LAST_HOUR) + [0, 0, 2, 4, 7, 9, 8, 6, 5, 4, 3, 2],
                  "SearchLatency": [0.08] * (DAY - LAST_HOUR) + [0.9] * LAST_HOUR,
                  "DocumentsProcessedCount": [50] * DAY, "SkillExecutionCount": [0] * DAY}
LINKS = [{"name": "to-shop-sql", "properties": {"status": "Pending", "groupId": "sqlServer", "privateLinkResourceId":
          rid(RG, "Microsoft.Sql/servers", "demo-shop-sql")}}]
LOG_COLUMNS = ["level", "error", "source", "message", "n", "newest"]
LOG_ROWS = [["Error", "OutputDataConversionError.RequiredColumnMissing", "orders-sql",
             "The output record doesn't have the column OrderTotal, which the table requires.", 58, ago(minutes=3)],
            ["Warning", "InputDeserializerError.InvalidData", "orders-in", "Invalid JSON in an input event.", 3,
             ago(minutes=40)]]


def logs():
    return log_table(LOG_COLUMNS, LOG_ROWS)


def arm_get(lowered, query):
    job, search = JOB_ID.lower(), SEARCH_ID.lower()
    if lowered == job and "inputs" in (query.get("$expand") or ""):
        return {"id": JOB_ID, "name": "demo-shop-orders-stream", "properties": {
            **JOB_PROPS, "inputs": INPUTS, "outputs": OUTPUTS,
            "transformation": {"name": "Transformation", "properties": {"streamingUnits": 3, "query": QUERY_TEXT}}}}
    if lowered == f"{job}/providers/microsoft.insights/diagnosticsettings":
        return sends_logs("Execution")
    if lowered == f"{search}/sharedprivatelinkresources":
        return {"value": LINKS}
    for target, table in ((job, JOB_METRICS), (search, SEARCH_METRICS)):
        if lowered == f"{target}/providers/microsoft.insights/metrics":
            name = query.get("metricnames")
            return metric_payload(name, query, {"": table[name]} if name in table else {})
    return None
