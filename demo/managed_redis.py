"""The Azure Managed Redis story (`demo-shop-sessions`, a Redis Enterprise cache): memory filling with keys evicted,
server load past 80% on one node, a shard's replica link down for a while in the last hour, and a database without
persistence that still accepts access keys."""
from .base import RG, metric_payload, resource, rid

AMR_ID = rid(RG, "Microsoft.Cache/redisEnterprise", "demo-shop-sessions")
RESOURCES = [{**resource(RG, "Microsoft.Cache/redisEnterprise", "demo-shop-sessions", kind="v2",
                         sku={"name": "Balanced_B5"}, properties={
                             "provisioningState": "Succeeded", "resourceState": "Running", "highAvailability": "Enabled",
                             "redundancyMode": "ZR", "minimumTlsVersion": "1.2", "publicNetworkAccess": "Disabled",
                             "hostName": "demo-shop-sessions.canadacentral.redis.azure.net"}), "zones": ["1", "2", "3"]}]
DATABASES = [{"name": "default", "id": f"{AMR_ID}/databases/default", "type": "Microsoft.Cache/redisEnterprise/databases",
              "properties": {"resourceState": "Running", "clientProtocol": "Encrypted", "port": 10000,
                             "clusteringPolicy": "OSSCluster", "evictionPolicy": "AllKeysLRU", "redisVersion": "7.4",
                             "persistence": {"aofEnabled": False, "rdbEnabled": False},
                             "accessKeysAuthentication": "Enabled"}}]
NODE = "InstanceId"
METRICS = {"serverLoad": {"": [40, 45, 52, 60, 66, 71, 77, 83, 86, 84, 82, 85]},
           "usedmemorypercentage": {"": [70, 74, 79, 84, 88, 91, 93, 94, 95, 95, 94, 95]},
           "percentProcessorTime": {((NODE, "0"),): [30, 32, 35, 38, 40, 41, 43, 45, 44, 42, 41, 43],
                                    ((NODE, "1"),): [40, 45, 52, 60, 66, 71, 77, 83, 86, 84, 82, 85]},
           "connectedclients": {((NODE, "0"),): [120] * 12, ((NODE, "1"),): [180] * 12},
           "evictedkeys": {"": [0, 1840]},
           "cacheLatency": {"": [420, 450, 480, 600, 900, 1500, 2100, 2600, 2900, 2700, 2500, 2800]},
           "ShardReplicationLinkUp": {"": [1, 1, 1, 1, 0, 0, 1, 1, 1, 1, 1, 1]}}


def arm_get(lowered, query):
    base = AMR_ID.lower()
    if lowered == f"{base}/databases":
        return {"value": DATABASES}
    if lowered == f"{base}/providers/microsoft.insights/metrics":
        return metric_payload(query.get("metricnames"), query, METRICS.get(query.get("metricnames"), {}))
    return None
