"""The Data Factory story (`demo-shop-etl`): the nightly load failed twice in its copy activity (the error in its
activity log: the storage account refused it), the self-hosted runtime on the warehouse server has no node online, a
managed private endpoint to the storage account waits for approval, and one trigger is stopped."""

from .base import RG, log_table, metric_payload, resource, rid, sends_logs, when
from .network import STORAGE_ID

ADF_ID = rid(RG, "Microsoft.DataFactory/factories", "demo-shop-etl")
RESOURCES = [resource(RG, "Microsoft.DataFactory/factories", "demo-shop-etl", properties={
    "provisioningState": "Succeeded", "publicNetworkAccess": "Enabled", "version": "2018-06-01",
    "repoConfiguration": {"type": "FactoryGitHubConfiguration", "repositoryName": "shop-etl", "collaborationBranch": "main"}})]
QUIET = [0] * 276
METRICS = {
    "PipelineFailedRuns": {(("Name", "NightlyLoad"), ("FailureType", "UserError")): [0] * 200 + [1] + [0] * 80 + [1] + [0] * 6},
    "PipelineSucceededRuns": {"": [1] * 288},
    "ActivityFailedRuns": {(("PipelineName", "NightlyLoad"), ("Name", "CopyOrders"), ("ActivityType", "Copy"),
                            ("FailureType", "UserError")): [0] * 200 + [1] + [0] * 80 + [1] + [0] * 6},
    "IntegrationRuntimeAvailableNodeNumber": {(("IntegrationRuntimeName", "warehouse-ir"),): [1] * 250 + [0] * 38},
    "IntegrationRuntimeCpuPercentage": {(("IntegrationRuntimeName", "warehouse-ir"),): [35] * 250},
    "ResourceCount": {"": [142] * 24}, "MaxAllowedResourceCount": {"": [5000] * 24},
    "FactorySizeInGbUnits": {"": [0.2] * 24}, "MaxAllowedFactorySizeInGbUnits": {"": [2] * 24}}
RUNTIMES = [{"name": "AutoResolveIntegrationRuntime", "properties": {"type": "Managed"}},
            {"name": "warehouse-ir", "properties": {"type": "SelfHosted", "description": "On the warehouse server"}}]
ENDPOINTS = [{"name": "shop-storage-blob", "properties": {"provisioningState": "Succeeded", "groupId": "blob",
                                                          "privateLinkResourceId": STORAGE_ID,
                                                          "connectionState": {"status": "Pending"}}}]
TRIGGERS = [{"name": "nightly", "properties": {"type": "ScheduleTrigger", "runtimeState": "Started"}},
            {"name": "hourly-stock", "properties": {"type": "ScheduleTrigger", "runtimeState": "Stopped"}}]
LOG_COLUMNS = ["pipeline", "activity", "kind", "code", "message", "n", "seen"]


def arm_get(lowered, query):
    base = ADF_ID.lower()
    name = query.get("metricnames")
    answers = {f"{base}/providers/microsoft.insights/metrics": lambda: metric_payload(name, query, METRICS.get(name, {})),
               f"{base}/integrationruntimes": lambda: {"value": RUNTIMES},
               f"{base}/managedvirtualnetworks/default/managedprivateendpoints": lambda: {"value": ENDPOINTS},
               f"{base}/triggers": lambda: {"value": TRIGGERS},
               f"{base}/providers/microsoft.insights/diagnosticsettings": lambda: sends_logs("ActivityRuns")}
    found = answers.get(lowered)
    return found() if found else None


def logs():
    rows = [["NightlyLoad", "CopyOrders", "Copy", "2200", "ErrorCode=AdlsGen2OperationFailed, 'Operation returned an invalid "
             "status code 'Forbidden'. Account: 'demoshopst'. This request is not authorized to perform this operation.'",
             2, when(minutes=-40)]]
    return log_table(LOG_COLUMNS, rows)
