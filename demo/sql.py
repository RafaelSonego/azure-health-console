"""The SQL server's and its databases' Details story (`demo-shop-sql`): orders (a DTU database) is at 92% of its DTUs in
the last hour, with sign-in failures from an app, a deadlock and blocking in its logs and an index Azure suggests;
reports (serverless) is quiet and sends no logs; archive and billing share an elastic pool now at 88% of its eDTUs, with
billing held at its own cap; a failover group copies orders."""

from .base import RG, ago, log_table, metric_payload, resource, rid, sends_logs
from .network import SQL_DB_ID, SQL_ID

SERVER = SQL_ID.rsplit("/", 1)[-1]
POOL_ID = f"{SQL_ID}/elasticPools/demo-shop-pool"
ARCHIVE_ID = f"{SQL_ID}/databases/archive"
REPORTS_ID = f"{SQL_ID}/databases/reports"
BILLING_ID = f"{SQL_ID}/databases/billing"
RESOURCES = [
    {**resource(RG, f"Microsoft.Sql/servers/{SERVER}/elasticPools", "demo-shop-pool",
                sku={"name": "StandardPool", "tier": "Standard", "capacity": 50},
                properties={"state": "Ready", "perDatabaseSettings": {"minCapacity": 0, "maxCapacity": 25}}),
     "type": "microsoft.sql/servers/elasticpools"},
    {**resource(RG, f"Microsoft.Sql/servers/{SERVER}/databases", "archive", sku={"name": "ElasticPool", "tier": "Standard"},
                properties={"status": "Online", "elasticPoolId": POOL_ID, "maxSizeBytes": 50 * 2**30}),
     "type": "microsoft.sql/servers/databases"},
    {**resource(RG, f"Microsoft.Sql/servers/{SERVER}/databases", "billing", sku={"name": "ElasticPool", "tier": "Standard"},
                properties={"status": "Online", "elasticPoolId": POOL_ID, "maxSizeBytes": 20 * 2**30}),
     "type": "microsoft.sql/servers/databases"}]
# The pool's last 24 h in 5-minute points: quiet, then billing at its 25-eDTU cap (50% of the pool) and archive's load.
POOL_FIVE = {"dtu_consumption_percent": [20] * 276 + [60, 75, 82, 86, 88, 85, 87, 88, 84, 86, 88, 85],
             "cpu_percent": [18] * 276 + [55, 70, 78, 80, 82, 80, 81, 82, 79, 80, 82, 80],
             "storage_percent": [31] * 288, "workers_percent": [4] * 288, "sessions_percent": [2] * 288,
             "log_write_percent": [6] * 288, "physical_data_read_percent": [5] * 288}
POOL_SPLIT = {(("DatabaseResourceId", BILLING_ID),): [5] * 276 + [35, 45, 49, 50, 50, 50, 50, 50, 49, 50, 50, 50],
              (("DatabaseResourceId", ARCHIVE_ID),): [15] * 276 + [25, 30, 33, 36, 38, 35, 37, 38, 35, 36, 38, 35]}
# 24 h of 5-minute points, oldest first, for orders.
FIVE = {"dtu_consumption_percent": [35] * 276 + [70, 84, 92, 90, 88, 91, 86, 92, 89, 90, 87, 85],
        "cpu_percent": [30] * 276 + [60, 72, 78, 75, 74, 77, 70, 76, 73, 74, 71, 69],
        "physical_data_read_percent": [8] * 288, "log_write_percent": [12] * 270 + [40] * 18,
        "workers_percent": [6] * 288, "sessions_percent": [3] * 288, "storage_percent": [62] * 288,
        "connection_failed_user_error": [0] * 280 + [4, 3, 5, 4, 3, 4, 4, 3],
        "deadlock": [0] * 200 + [1] + [0] * 60 + [1] + [0] * 26}
HOURLY = {"connection_successful": [5200] * 24, "availability": [100] * 24, "dtu_consumption_percent": [35] * 23 + [92]}


DEADLOCK = ("<deadlock><victim-list><victimProcess id='p1'/></victim-list><process-list>"
            "<process id='p1' clientapp='demo-shop-api' transactionname='UPDATE' lockMode='S' "
            "isolationlevel='read committed (2)'/><process id='p2' clientapp='demo-shop-jobs' transactionname='DELETE' "
            "lockMode='X' isolationlevel='read committed (2)'/></process-list><resource-list>"
            "<keylock objectname='filtered' indexname='filtered'/></resource-list></deadlock>")
LOGS = [{"what": "deadlocks", "n": 2, "recent": 0, "seen": ago(hours=2)},
        {"what": "deadlock", "seen": ago(hours=2), "xml": DEADLOCK},
        {"what": "block", "mode": "X", "n": 6, "recent": 2, "longest": 41_000_000, "seen": ago(minutes=12)},
        {"what": "timeout", "n": 4, "recent": 0, "distinct": 1, "seen": ago(hours=5)},
        {"what": "error", "code": 2627, "sev": 14, "n": 12, "recent": 1, "seen": ago(minutes=20),
         "msg": "Violation of PRIMARY KEY constraint 'PK_OrderLines'. Cannot insert duplicate key in object "
                "'dbo.OrderLines'. The duplicate key value is (88412, 3)."},
        {"what": "error", "code": 1205, "sev": 13, "n": 2, "recent": 0, "seen": ago(hours=2), "msg": "deadlock victim"}]
LOG_COLUMNS = ["what", "code", "sev", "n", "recent", "seen", "msg", "mode", "longest", "distinct", "xml"]


def _metrics(target, query):
    name, grain = query.get("metricnames"), query.get("interval")
    if target == SQL_DB_ID.lower():
        found = FIVE if grain == "PT5M" else HOURLY
        return metric_payload(name, query, {"": found[name]} if name in found else {})
    if target == POOL_ID.lower() and grain == "PT5M":
        split = "DatabaseResourceId" in (query.get("$filter") or "")
        return metric_payload(name, query, POOL_SPLIT if split else {"": POOL_FIVE[name]} if name in POOL_FIVE else {})
    hourly = {REPORTS_ID.lower(): {"cpu_percent": [4] * 24},
              ARCHIVE_ID.lower(): {"dtu_consumption_percent": [2] * 24},
              POOL_ID.lower(): {"dtu_consumption_percent": [20] * 24, "storage_percent": [31] * 24}}.get(target, {})
    return metric_payload(name, query, {"": hourly[name]} if name in hourly and grain == "PT1H" else {})


def _orders(rest):
    size = {"displayName": "Database Size", "currentValue": 155, "limit": 250}
    return {"/usages": {"value": [{"name": "database_size", "properties": size}]},
            "/advisors": [{"name": "CreateIndex", "properties": {"autoExecuteStatus": "Disabled", "recommendedActions": [
                {"name": "IR_dbo_OrderLines", "properties": {
                    "state": {"currentValue": "Active"}, "validSince": ago(days=6),
                    "estimatedImpact": [{"dimensionName": "AffectedQueriesCpuUtilization", "absoluteValue": 38},
                                        {"dimensionName": "SpaceChange", "absoluteValue": 120.5}],
                    "details": {"indexName": "nci_OrderLines_OrderId", "schema": "[dbo]", "table": "[OrderLines]",
                                "indexColumns": "[OrderId]"}}}]}}],
            "/automatictuning/current": {"properties": {"options": {
                "forceLastGoodPlan": {"actualState": "On"}, "createIndex": {"actualState": "Off"},
                "dropIndex": {"actualState": "Off"}}}},
            "/replicationlinks": {"value": []},
            "/providers/microsoft.insights/diagnosticsettings": sends_logs("Errors", "Deadlocks", "Blocks", "Timeouts"),
            }.get(rest)


def _quiet(rest):
    """reports and archive: no usages to speak of, no suggestions, no logs sent."""
    return {"/usages": {"value": []}, "/advisors": (404, {"code": "NotFound"}),
            "/automatictuning/current": {"properties": {"options": {}}}, "/replicationlinks": {"value": []},
            "/providers/microsoft.insights/diagnosticsettings": {"value": []}}.get(rest)


def _server(rest):
    from . import network, scale
    databases = [r for r in [*network.RESOURCES, *scale.RESOURCES, *RESOURCES] if r["type"] == "microsoft.sql/servers/databases"]
    return {"/databases": {"value": databases}, "/elasticpools": {"value": [RESOURCES[0]]},
            "/failovergroups": {"value": [{"name": "demo-shop-fog", "properties": {
                "replicationRole": "Primary", "replicationState": "CATCH_UP", "databases": [SQL_DB_ID],
                "partnerServers": [{"id": rid(RG, "Microsoft.Sql/servers", "demo-shop-sql-dr"), "replicationRole": "Secondary"}],
                "readWriteEndpoint": {"failoverPolicy": "Automatic", "failoverWithDataLossGracePeriodMinutes": 60}}}]},
            "/auditingsettings/default": {"properties": {"state": "Enabled"}}}.get(rest)


def arm_get(lowered, query):
    """The server's and its databases' reads, or None (its firewall rules stay with network.py)."""
    base = SQL_ID.lower()
    if not lowered.startswith(base):
        return None
    if lowered.endswith("/providers/microsoft.insights/metrics"):
        return _metrics(lowered[:-len("/providers/microsoft.insights/metrics")], query)
    for db_id, answer in ((SQL_DB_ID, _orders), (REPORTS_ID, _quiet), (ARCHIVE_ID, _quiet), (BILLING_ID, _quiet)):
        if lowered.startswith(db_id.lower() + "/"):
            return answer(lowered[len(db_id):])
    return _server(lowered[len(base):])


def logs():
    return log_table(LOG_COLUMNS, LOGS)
