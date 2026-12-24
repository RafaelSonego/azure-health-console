"""The Databricks story (`demo-shop-dbw`): the nightly load job failing on its schedule since this morning (its
notebook moved), an export that failed then recovered, a cluster create refused for vCPU quota, a cluster start
refused while it was already starting (normal), and Unity Catalog denying a table, all from its logs."""

from .base import RG, SUB, log_table, resource, rid, sends_logs, when
from .network import VNET_ID

DBW_ID = rid(RG, "Microsoft.Databricks/workspaces", "demo-shop-dbw")
RESOURCES = [resource(RG, "Microsoft.Databricks/workspaces", "demo-shop-dbw", sku={"name": "premium"}, properties={
    "provisioningState": "Succeeded", "workspaceUrl": "adb-1234567890123456.7.azuredatabricks.net",
    "managedResourceGroupId": f"{SUB}/resourceGroups/demo-shop-dbw-managed",
    "publicNetworkAccess": "Enabled", "requiredNsgRules": "AllRules", "createdDateTime": "2025-05-12T09:00:00Z",
    "accessConnector": {"id": rid(RG, "Microsoft.Databricks/accessConnectors", "demo-shop-dbw-ac"), "identityType": "SystemAssigned"},
    "parameters": {"customVirtualNetworkId": {"value": VNET_ID}, "customPublicSubnetName": {"value": "dbw-host"},
                   "customPrivateSubnetName": {"value": "dbw-container"}, "enableNoPublicIp": {"value": True},
                   "requireInfrastructureEncryption": {"value": True}, "storageAccountName": {"value": "dbstoragedemo1"},
                   "storageAccountSkuName": {"value": "Standard_GRS"}}})]
COLUMNS = ["part", "job", "task", "failed", "worked", "lastFail", "lastOk", "message", "state", "trigger", "action",
           "code", "recent", "area"]


NOTEBOOK_GONE = ('Unable to access the notebook "/Shared/etl/load_orders". Either it does not exist, or the identity '
                 "used to run this job lacks the required permissions.")


def _rows():
    return [{"part": "job", "job": "418203", "task": "load_orders", "failed": 6, "worked": 18, "lastFail": when(minutes=-12),
             "lastOk": when(hours=-7), "message": NOTEBOOK_GONE},
            {"part": "job", "job": "552901", "task": "export_daily", "failed": 1, "worked": 3, "lastFail": when(hours=-9),
             "lastOk": when(hours=-2), "message": "Workload failed, see run output for details"},
            {"part": "job", "job": "610044", "task": "refresh", "failed": 0, "worked": 24, "lastOk": when(minutes=-30)},
            {"part": "trigger", "job": "418203", "trigger": "cron", "failed": 0},
            {"part": "trigger", "job": "610044", "trigger": "periodic", "failed": 0},
            {"part": "cluster", "action": "create", "code": 400, "failed": 3, "recent": 2, "lastFail": when(minutes=-15),
             "message": "QUOTA_EXCEEDED: The VM size Standard_D8s_v5 needs 8 more vCPUs than the region's quota allows."},
            {"part": "cluster", "action": "start", "code": 500, "failed": 4, "recent": 0, "lastFail": when(hours=-6),
             "message": "DatabricksServiceException: INVALID_STATE: Cluster 1220-0900-abc is in unexpected state Pending."},
            {"part": "refused", "area": "unityCatalog", "action": "getTable", "code": 403, "failed": 9, "recent": 4,
             "lastFail": when(minutes=-8)}]


def arm_get(lowered, query):
    if lowered == f"{DBW_ID.lower()}/providers/microsoft.insights/diagnosticsettings":
        return sends_logs("jobs", "clusters", "accounts", "unityCatalog")
    return None


def logs():
    return log_table(COLUMNS, _rows())
