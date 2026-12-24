"""The storage account's Details story (`demoshopst`, defined in network.py): its queues refuse the jobs app at the
firewall in the last hour, Azure asked blob callers to slow down earlier in the day, a file share is 86% full and the
order queue's backlog has only grown all day."""

from .base import JOBS_MI, ago, log_table, metric_payload, sends_logs
from .network import STORAGE_ID

GIB = 1024 ** 3
# {(service, operation, result): 24 h of 5-minute points, oldest first}; totals per service as hourly points.
FAILED = {("blob", "GetBlobProperties", "ClientOtherError"): [3] * 288,
          ("blob", "PutBlob", "ServerBusyError"): [0] * 200 + [12] * 8 + [0] * 80,
          ("queue", "GetMessages", "AuthorizationError"): [0] * 276 + [4] * 12}
ANSWERED = {"blob": [760] * 24, "file": [42] * 24, "queue": [310] * 24, "table": [18] * 24}
SHARES = {"exports": (100, 86 * GIB), "home": (500, 12 * GIB)}


LOGS = [{"service": "StorageQueueLogs", "status": "AuthorizationFailure", "auth": "OAuth", "oid": JOBS_MI, "upn": "",
         "ip": "20.48.12.7", "op": "GetMessages", "hits": 48, "newest": ago(minutes=3)},
        {"service": "StorageBlobLogs", "status": "ServerBusy", "auth": "AccountKey", "oid": "", "upn": "",
         "ip": "10.40.2.15", "op": "PutBlob", "hits": 96, "newest": ago(hours=6)}]


def _metrics(service, query):
    name = query.get("metricnames")
    if name == "Transactions" and "ApiName" in (query.get("$filter") or ""):
        return metric_payload(name, query, {(("ApiName", op), ("ResponseType", result)): values
                                            for (s, op, result), values in FAILED.items() if s == service})
    if name == "Transactions":
        return metric_payload(name, query, {(("ResponseType", "Success"),): ANSWERED[service]})
    if name == "QueueMessageCount" and service == "queue":
        return metric_payload(name, query, {"": [120 + 35 * h for h in range(24)]})
    return metric_payload(name, query, {})


def arm_get(lowered, query):
    """The account's per-service metrics, containers, shares (with their usage) and queues, or None."""
    base = STORAGE_ID.lower()
    for service in ("blob", "file", "queue", "table"):
        if lowered == f"{base}/{service}services/default/providers/microsoft.insights/metrics":
            return _metrics(service, query)
        if lowered == f"{base}/{service}services/default/providers/microsoft.insights/diagnosticsettings":
            return sends_logs("StorageRead", "StorageWrite", "StorageDelete") if service == "blob" else {"value": []}
    if lowered == f"{base}/blobservices/default/containers":
        return {"value": [{"name": "orders", "properties": {"publicAccess": "None", "lastModifiedTime": ago(days=40)}},
                          {"name": "public-assets", "properties": {"publicAccess": "Blob", "lastModifiedTime": ago(days=3)}},
                          {"name": "audit", "properties": {"publicAccess": "None", "hasImmutabilityPolicy": True,
                                                           "lastModifiedTime": ago(days=200)}}]}
    if lowered == f"{base}/fileservices/default/shares":
        return {"value": [{"id": f"{STORAGE_ID}/fileServices/default/shares/{name}", "name": name,
                           "properties": {"shareQuota": quota, "accessTier": "TransactionOptimized",
                                          "enabledProtocols": "SMB"}} for name, (quota, _) in SHARES.items()]}
    for name, (quota, used) in SHARES.items():
        if lowered == f"{base}/fileservices/default/shares/{name}":
            return {"name": name, "properties": {"shareQuota": quota, "shareUsageBytes": used}}
    if lowered == f"{base}/queueservices/default/queues":
        return {"value": [{"name": "orders"}, {"name": "emails"}]}
    return None


def logs():
    columns = ["service", "status", "auth", "oid", "upn", "ip", "op", "hits", "newest"]
    return log_table(columns, LOGS, "")
