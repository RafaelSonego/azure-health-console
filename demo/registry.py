"""The container registry story (`demoshopacr`): pulls failing in the last hour, storage past what Premium includes, a
replica in Canada East still syncing, a purge task run that failed this morning, and what pulls from it: the cluster
(its kubelet identity holds AcrPull), the API (its managed identity) and the sync job, whose admin password is refused
because the admin user is off."""

from .base import CLUSTER, RG, SUBSCRIPTION_ID, metric_payload, resource, rid, when

ACR_ID = rid(RG, "Microsoft.ContainerRegistry/registries", "demoshopacr")
KUBELET = "6b1f2e3d-4c5a-4b6c-9d7e-8f9a0b1c2d3e"
ACRPULL = "7f951dda-4ed3-4680-a7ca-43fe172d538d"
GIB = 1024 ** 3
RESOURCES = [resource(RG, "Microsoft.ContainerRegistry/registries", "demoshopacr", sku={"name": "Premium"}, properties={
    "loginServer": "demoshopacr.azurecr.io", "adminUserEnabled": False, "anonymousPullEnabled": False,
    "publicNetworkAccess": "Enabled", "zoneRedundancy": "Enabled", "provisioningState": "Succeeded",
    "creationDate": "2025-03-02T10:00:00Z", "policies": {"retentionPolicy": {"status": "enabled", "days": 7},
                                                         "softDeletePolicy": {"status": "disabled"},
                                                         "trustPolicy": {"status": "disabled"}}})]
# The cluster's kubelet identity holds AcrPull on the registry (Resource Graph's authorizationresources).
ASSIGNMENTS = [{"id": f"{ACR_ID}/providers/Microsoft.Authorization/roleAssignments/acr-pull",
                "type": "microsoft.authorization/roleassignments", "subscriptionId": SUBSCRIPTION_ID,
                "properties": {"scope": ACR_ID, "principalId": KUBELET, "principalType": "ServicePrincipal",
                               "roleDefinitionId": f"/subscriptions/{SUBSCRIPTION_ID}/providers/Microsoft.Authorization/roleDefinitions/{ACRPULL}"}}]
DAY = 288
PULLS = {"TotalPullCount": [40] * DAY, "SuccessfulPullCount": [40] * (DAY - 12) + [28] * 12,
         "TotalPushCount": [0] * 280 + [2] * 8, "SuccessfulPushCount": [0] * 280 + [2] * 8}
USAGES = [{"name": "Size", "limit": 500 * GIB, "currentValue": 523 * GIB, "unit": "Bytes"},
          {"name": "MaximumStorageCapacity", "limit": 100 * 1024 * GIB, "currentValue": 523 * GIB, "unit": "Bytes"},
          {"name": "Webhooks", "limit": 500, "currentValue": 3, "unit": "Count"},
          {"name": "Geo-replications", "limit": -1, "currentValue": 2, "unit": "Count"}]
REPLICAS = [{"name": where, "location": where, "properties": {
    "provisioningState": "Succeeded", "regionEndpointEnabled": True, "status": {"displayStatus": status}}}
    for where, status in (("canadacentral", "Ready"), ("canadaeast", "Syncing"))]
TASKS = [{"name": "nightly-purge", "properties": {"status": "Enabled", "isSystemTask": False,
                                                  "trigger": {"timerTriggers": [{"schedule": "0 3 * * *", "name": "t1"}]},
                                                  "step": {"type": "EncodedTask", "encodedTaskContent": "never-shown"}}}]


RUNS = [{"properties": {"runId": "cb7", "status": "Failed", "task": "nightly-purge", "runType": "AutoRun",
                        "createTime": when(hours=-5), "finishTime": when(hours=-5),
                        "runErrorMessage": "failed to delete shop/api:1.6.0: context deadline exceeded"}},
        {"properties": {"runId": "cb6", "status": "Succeeded", "task": "nightly-purge", "runType": "AutoRun",
                        "createTime": when(days=-1, hours=-5), "finishTime": when(days=-1, hours=-5)}}]


def arm_get(lowered, query):
    base = ACR_ID.lower()
    name = query.get("metricnames")
    answers = {f"{base}/providers/microsoft.insights/metrics": lambda: metric_payload(name, query, {"": PULLS.get(name, [])}),
               f"{base}/listusages": lambda: {"value": USAGES}, f"{base}/replications": lambda: {"value": REPLICAS},
               f"{base}/tasks": lambda: {"value": TASKS}, f"{base}/runs": lambda: {"value": RUNS},
               f"{base}/webhooks": lambda: {"value": []}}
    found = answers.get(lowered)
    return found() if found else None


def kubelet_identity():
    """The cluster's identityProfile, naming the kubelet identity that holds AcrPull."""
    return {"kubeletidentity": {"objectId": KUBELET, "clientId": "kubelet-client",
                                "resourceId": rid(f"MC_{RG}_{CLUSTER}_canadacentral", "Microsoft.ManagedIdentity/userAssignedIdentities",
                                                  f"{CLUSTER}-agentpool")}}
