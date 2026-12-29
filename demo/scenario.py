"""The made-up Azure the demo answers from: one tenant, subscription and resource group around one AKS cluster whose
Kubernetes side is the kind cluster (its pools come from cluster/fake_cluster.py, so both sides agree)."""
import re
from datetime import datetime, timedelta, timezone

from . import (apim, appconfig, apps, automation, backup, capacity, compute, containers, costs, managed_redis, cosmos, databricks, directory, edge, factory,
               openai, event_hubs, gateway, kql, monitoring, network, registry, scale, sql, storage, streaming, vault)
from .base import (AUTOSCALE, CLUSTER, DANA, DEGRADED_NODE_INDEX, JOBS_MI, LOCATION, LOGS_WORKSPACE, NODE_RG, PIPELINE_SP, RG,  # noqa: F401
                   STORAGE_ADMINS, SUB, SUBSCRIPTION_ID, SUBSCRIPTION_NAME, TAGS, TENANT_ID, TENANT_NAME, TERRAFORM_SP, USER_NAME,
                   USER_OID, resource, rid)
from .cluster.fake_cluster import IMAGE, POOLS, node_names


class Unknown(Exception):
    """A request the scenario has no answer for yet."""


WORKSPACE_ID = LOGS_WORKSPACE
COST_QUERY, BUDGETS = "/providers/microsoft.costmanagement/query", "/providers/microsoft.consumption/budgets"
CLUSTER_ID = rid(RG, "Microsoft.ContainerService/managedClusters", CLUSTER)


# The kind worker (kind.yaml) is a real node in pool "apps"; Azure has a scale set for it, as for every AKS pool.
KIND_POOL, KIND_SIZE, KIND_NODE = "apps", "Standard_D4ds_v5", "healthconsole-demo-worker"


def _pool_profiles():
    profiles = []
    for pool, (size, mode, _cores, _gib, max_pods, count, zones) in POOLS.items():
        low, high = AUTOSCALE[pool]
        profiles.append({
            "name": pool, "count": count, "vmSize": size, "mode": mode.capitalize(), "osType": "Linux",
            "osSKU": "Ubuntu", "maxPods": max_pods, "enableAutoScaling": True, "minCount": low, "maxCount": high,
            "availabilityZones": list(zones), "orchestratorVersion": "1.36.3", "currentOrchestratorVersion": "1.36.3",
            "nodeImageVersion": IMAGE, "provisioningState": "Succeeded", "powerState": {"code": "Running"},
            "type": "VirtualMachineScaleSets", "vnetSubnetID": network.NODES_SUBNET,
            "nodeTaints": ["sku=gpu:NoSchedule"] if pool == "gpu" else None,
        })
    profiles.append({**profiles[-1], "name": KIND_POOL, "count": 1, "vmSize": KIND_SIZE, "maxPods": 110,
                     "enableAutoScaling": False, "minCount": None, "maxCount": None, "availabilityZones": ["1"],
                     "nodeTaints": None})
    return profiles


OIDC_ISSUER = f"https://canadacentral.oic.prod-aks.azure.com/{TENANT_ID}/4d5e6f70-8192-4a3b-9c4d-5e6f70819203/"
AKS_IDENTITY_ID = rid(RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-shop-aks-identity")
FEDERATED = [{"name": "orders-api", "properties": {"issuer": OIDC_ISSUER, "subject": "system:serviceaccount:shop:orders-api",
                                                   "audiences": ["api://AzureADTokenExchange"]}},
             {"name": "shop-prod-deploy", "properties": {"issuer": "https://vstoken.dev.azure.com/0a1b2c3d",
                                                         "subject": "sc://contoso/shop/shop-prod-deploy",
                                                         "audiences": ["api://AzureADTokenExchange"]}}]


def _cluster():
    properties = {
        "provisioningState": "Succeeded", "powerState": {"code": "Running"}, "kubernetesVersion": "1.36.3",
        "currentKubernetesVersion": "1.36.3", "dnsPrefix": "demo-shop", "fqdn": "127.0.0.1",
        "azurePortalFQDN": "", "nodeResourceGroup": NODE_RG, "enableRBAC": True,
        "agentPoolProfiles": _pool_profiles(),
        "autoScalerProfile": {"scan-interval": "10s", "scale-down-delay-after-add": "10m", "scale-down-unneeded-time": "10m",
                              "scale-down-utilization-threshold": "0.5", "expander": "least-waste",
                              "max-node-provision-time": "15m", "skip-nodes-with-system-pods": "true",
                              "balance-similar-node-groups": "false"},
        "addonProfiles": {"omsagent": {"enabled": True, "config": {"logAnalyticsWorkspaceResourceID": WORKSPACE_ID}},
                          "azureKeyvaultSecretsProvider": {"enabled": False}},
        "aadProfile": {"managed": True, "enableAzureRBAC": True, "tenantID": TENANT_ID},
        "disableLocalAccounts": True,
        "networkProfile": {"networkPlugin": "azure", "networkPluginMode": "overlay", "networkPolicy": "cilium",
                           "loadBalancerSku": "standard", "outboundType": "loadBalancer"},
        "autoUpgradeProfile": {"upgradeChannel": "patch", "nodeOSUpgradeChannel": "NodeImage"},
        "apiServerAccessProfile": {"enablePrivateCluster": False},
        "securityProfile": {"defender": {"securityMonitoring": {"enabled": True}}},
        "identityProfile": registry.kubelet_identity(),
        "oidcIssuerProfile": {"enabled": True, "issuerURL": OIDC_ISSUER},
    }
    return resource(RG, "Microsoft.ContainerService/managedClusters", CLUSTER, kind="Base",
                    sku={"name": "Base", "tier": "Standard"}, properties=properties)


def _node_sets():
    """One scale set per pool in the node resource group, each instance named like its Kubernetes node."""
    sets, instances = [], {}
    for pool, name in [*node_names(), (KIND_POOL, KIND_NODE)]:
        scale_set = name.rsplit("-", 1)[0] + "-vmss"
        set_id = rid(NODE_RG, "Microsoft.Compute/virtualMachineScaleSets", scale_set)
        size, count = (POOLS[pool][0], POOLS[pool][5]) if pool in POOLS else (KIND_SIZE, 1)
        if set_id not in instances:
            sets.append({**resource(NODE_RG, "Microsoft.Compute/virtualMachineScaleSets", scale_set,
                                    sku={"name": size, "capacity": count}, tags={"aks-managed-poolName": pool},
                                    properties=network.scale_set_properties()),
                         "id": set_id})
            instances[set_id] = []
        index = len(instances[set_id])
        instances[set_id].append({"id": f"{set_id}/virtualMachines/{index}", "name": f"{scale_set}_{index}",
                                  "instanceId": str(index), "properties": {
                                      "osProfile": {"computerName": name}, "provisioningState": "Succeeded",
                                      "instanceView": {"statuses": [{"code": "ProvisioningState/succeeded"},
                                                                    {"code": "PowerState/running"}]}}})
    return sets, instances


NODE_SETS, NODE_INSTANCES = _node_sets()

RESOURCES = [
    _cluster(),
    *network.RESOURCES,
    *apps.RESOURCES,
    *scale.RESOURCES,
    *containers.RESOURCES,
    *openai.RESOURCES,
    *registry.RESOURCES,
    *factory.RESOURCES,
    *databricks.RESOURCES,
    *backup.RESOURCES,
    *compute.RESOURCES,
    *managed_redis.RESOURCES,
    *automation.RESOURCES,
    *appconfig.RESOURCES,
    *streaming.RESOURCES,
    *edge.RESOURCES,
    *gateway.RESOURCES,
    *monitoring.RESOURCES,
    *cosmos.RESOURCES,
    *sql.RESOURCES,
    *apim.RESOURCES,
    resource(RG, "Microsoft.OperationalInsights/workspaces", "demo-shop-logs",
             properties={"provisioningState": "Succeeded", "retentionInDays": 30, "sku": {"name": "PerGB2018"},
                         "workspaceCapping": {"dailyQuotaGb": 5, "dataIngestionStatus": "ApproachingQuota"},
                         "customerId": "5c4b3a29-1807-4f6e-8d5c-4b3a29180716", "publicNetworkAccessForIngestion": "Enabled",
                         "publicNetworkAccessForQuery": "Enabled", **edge.in_scope("logs")}),
    resource(RG, "Microsoft.KeyVault/vaults", "demo-shop-kv", properties={
        "provisioningState": "Succeeded", "enableRbacAuthorization": True, "enableSoftDelete": True,
        "enablePurgeProtection": True, "publicNetworkAccess": "Enabled", "tenantId": TENANT_ID,
        "vaultUri": "https://demo-shop-kv.vault.azure.net/", "sku": {"family": "A", "name": "standard"},
        "accessPolicies": vault.POLICIES}),
    resource(RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-shop-aks-identity", properties={
        "principalId": "6b5a4938-2716-4e5d-9c8b-7a6948372615", "clientId": "1f2e3d4c-5b6a-4978-8695-a4b3c2d1e0f9",
        "tenantId": TENANT_ID}),
    resource(RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-old-deploy-id", properties={
        "principalId": "2c3d4e5f-6a7b-4c8d-9e0f-1a2b3c4d5e6f", "clientId": "7e8f9a0b-1c2d-4e3f-8a4b-5c6d7e8f9a0b",
        "tenantId": TENANT_ID}),
    resource(RG, "Microsoft.ServiceBus/namespaces", "demo-shop-bus", sku={"name": "Standard", "tier": "Standard"},
             properties={"provisioningState": "Succeeded", "status": "Active", "minimumTlsVersion": "1.2",
                         "publicNetworkAccess": "Enabled", "disableLocalAuth": True}),
] + NODE_SETS

# One alert still firing on the cluster, so Triage's Fired alerts card has something to show.
ALERTS = [{"id": f"{CLUSTER_ID}/providers/Microsoft.AlertsManagement/alerts/7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f",
           "name": "Pods restarting in shop-demo", "type": "microsoft.alertsmanagement/alerts", "subscriptionId": SUBSCRIPTION_ID,
           "properties": {"essentials": {
               "severity": "Sev1", "monitorCondition": "Fired", "alertState": "New", "isStatefulAlert": True,
               "startDateTime": (datetime.now(timezone.utc) - timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "targetResource": CLUSTER_ID, "targetResourceGroup": RG,
               "targetResourceType": "microsoft.containerservice/managedclusters", "signalType": "Metric",
               "alertRule": rid(RG, "Microsoft.Insights/metricAlerts", "pods-restarting")}}}]

CONTAINERS = [
    {"id": SUB, "name": SUBSCRIPTION_NAME, "type": "microsoft.resources/subscriptions", "subscriptionId": SUBSCRIPTION_ID,
     "tenantId": TENANT_ID, "location": "", "resourceGroup": "", "tags": {}, "properties": {"state": "Enabled"}},
] + [{"id": f"{SUB}/resourceGroups/{group}", "name": group, "type": "microsoft.resources/subscriptions/resourcegroups",
      "subscriptionId": SUBSCRIPTION_ID, "tenantId": TENANT_ID, "location": LOCATION, "resourceGroup": group.lower(),
      "tags": tags, "managedBy": managed, "properties": {"provisioningState": "Succeeded"}}
     for group, tags, managed in ((RG, TAGS, ""), (NODE_RG, {"aks-managed-cluster-name": CLUSTER}, CLUSTER_ID))]

HEALTH = [{"id": f"{target}/providers/Microsoft.ResourceHealth/availabilityStatuses/current",
           "type": "microsoft.resourcehealth/availabilitystatuses", "subscriptionId": SUBSCRIPTION_ID,
           "properties": {"targetResourceId": target, "availabilityState": "Available", "occurredTime": "2026-11-01T00:00:00Z",
                          "summary": f"There aren't any known Azure platform problems affecting this {what}."}}
          for set_id, vms in NODE_INSTANCES.items()
          for target, what in [(set_id, "virtual machine scale set")] + [(vm["id"], "virtual machine") for vm in vms]]
# One app on the shop's plan is degraded, so the plan's What runs on it card has a problem to show.
HEALTH.append({**HEALTH[0], "id": f"{network.JOBS_ID}/providers/Microsoft.ResourceHealth/availabilityStatuses/current",
               "properties": {"targetResourceId": network.JOBS_ID, "availabilityState": "Degraded", "occurredTime": "2026-12-16T08:00:00Z",
                              "summary": "Some requests to this app are failing because an instance is restarting."}})
TABLES = {"resources": RESOURCES, "resourcecontainers": CONTAINERS, "healthresources": HEALTH, "resourcechanges": network.CHANGES,
          "alertsmanagementresources": ALERTS + backup.ALERTS + monitoring.ALERTS, "insightsresources": edge.INSIGHTS, "advisorresources": cosmos.ADVISOR,
          "securityresources": [], "authorizationresources": registry.ASSIGNMENTS,
          "recoveryservicesresources": backup.records(), "patchassessmentresources": compute.PATCHES}
BY_ID = {r["id"].lower(): r for r in RESOURCES + CONTAINERS}


# ---------------------------------------------------------------- Resource Graph

def resource_graph(body):
    parts = kql.split_pipes(re.sub(r"\s+", " ", body.get("query") or "").strip())
    table = TABLES.get(parts[0].lower())
    if table is None:
        raise Unknown(f"table {parts[0]}")
    subscriptions = {s.lower() for s in body.get("subscriptions") or []}
    rows = [dict(r) for r in table if not subscriptions or r["subscriptionId"].lower() in subscriptions]
    try:
        rows = kql.run(rows, parts[1:])
    except kql.Unsupported as error:
        raise Unknown(f"KQL: {error}") from error
    return {"data": rows, "count": len(rows), "totalRecords": len(rows), "resultTruncated": "false"}


# ---------------------------------------------------------------- ARM

def _iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


def _degraded():
    """The node on a degraded host, and its scale set."""
    node = _nodes()[DEGRADED_NODE_INDEX]
    return node, node["id"].rsplit("/virtualMachines/", 1)[0]


def _nodes():
    return [vm for vms in NODE_INSTANCES.values() for vm in vms]


def _backends():
    """Every node's IP behind the cluster's load balancer, the one on a degraded host failing its probe."""
    degraded = _degraded()[0]
    return [(network.node_address(i), vm is degraded) for i, vm in enumerate(_nodes())]


def _node_network(lowered):
    """A node scale set's NIC list, each instance numbered across every pool as the load balancer sees it."""
    set_id = next((k for k in NODE_INSTANCES if f"{k.lower()}/networkinterfaces" == lowered), None)
    if set_id is None:
        return None
    index = {vm["id"]: i for i, vm in enumerate(_nodes())}
    return network.instance_nics(set_id, [(vm["instanceId"], index[vm["id"]]) for vm in NODE_INSTANCES[set_id]])


def _host_events(resource_uri):
    """Read per scale set, as Azure's Activity Log names each instance: a degraded host under one node with a redeploy
    date ten days ahead, one healthy again after a problem, and a node the pool already replaced after a host failure. Nothing for the other sets."""
    node, set_id = _degraded()
    if (resource_uri or "").lower() != set_id.lower():
        return []
    now = datetime.now(timezone.utc)
    gone = f"{set_id}/virtualMachines/{len(NODE_INSTANCES[set_id]) + 4}"
    ahead, past = ((now + timedelta(days=d)).strftime("%m/%d/%Y %I:%M %p") for d in (10, -7))
    message = ("We have identified that your virtual machine is running on a host with degraded hardware. To avoid an "
               "unplanned restart, redeploy your VM before {} UTC; after that Azure moves it for you.")

    def event(vm, days, title, cause="PlatformInitiated", details="Unknown", state="Degraded"):
        return {"eventTimestamp": _iso(now - timedelta(days=days)), "resourceId": vm.upper(),
                "category": {"value": "ResourceHealth"},
                "properties": {"title": title, "cause": cause, "currentHealthStatus": state, "details": details}}
    events = [event(node["id"], d, "Degraded performance detected", details=message.format(ahead)) for d in (20, 13, 6, 1)]
    was = NODE_INSTANCES[set_id][-1]["id"]  # had a problem four days ago, healthy again since
    events += [event(was, 4, "Redeploying due to host failure", details="We're sorry, your virtual machine isn't available because "
                     "of an unexpected failure on the host server.", state="Unavailable"),
               event(was, 3.9, "Available", cause="Unknown", state="Available")]
    events += [event(gone, 9.5, "Degraded performance detected", details=message.format(past)),
               *(event(gone, 8 - h / 24, "Unknown: Virtual machines health status has been unknown for 15 minutes")
                 for h in range(0, 24, 3)),
               event(gone, 7, "Redeploying due to host failure", details="We're sorry, your virtual machine isn't "
                     "available because of an unexpected failure on the host server.", state="Unavailable"),
               event(gone, 6.9, "Stopping and deallocating", cause="UserInitiated", details="The Virtual Machine is "
                     "in the process of being stopped and deallocated as requested by an authorized user or process.")]
    return [{**e, "eventDataId": f"demo-host-{i}"} for i, e in enumerate(events)]


def _health_history(set_id):
    """The scale set's Resource Health now, then its history while the replaced node went up and down (that set only)."""
    current = {"id": f"{set_id}/providers/Microsoft.ResourceHealth/availabilityStatuses/current",
               "properties": {"availabilityState": "Available", "title": "Available", "summary": "There aren't any known "
                              "Azure platform problems affecting this virtual machine scale set.",
                              "occuredTime": _iso(datetime.now(timezone.utc) - timedelta(days=3))}}
    if set_id.lower() != _degraded()[1].lower():
        return [current]
    now, size = datetime.now(timezone.utc), len(NODE_INSTANCES[_degraded()[1]])
    rows = [{"properties": {"occuredTime": _iso(now - timedelta(days=9.5 - h / 24)), "title": title, "summary":
                            f"Your virtual machine scale set is {title.lower()} because 1 out of {size} virtual "
                            "machines are unavailable."}}
            for h in range(0, 60, 2) for title in ("Degraded", "Unhealthy")]
    back = {"properties": {"occuredTime": _iso(now - timedelta(days=6.8)), "title": "Available", "availabilityState": "Available",
                           "summary": "There aren't any known Azure platform problems affecting this virtual machine scale set."}}
    return [current] + rows + [back]


PROVIDER_VERSIONS = {
    "Microsoft.ContainerService": {"managedClusters": "2025-08-01"},
    "Microsoft.OperationalInsights": {"workspaces": "2025-02-01"},
    "Microsoft.Insights": {"metricAlerts": "2018-03-01", "actionGroups": "2023-01-01", "components": "2020-02-02"},
    "Microsoft.AlertsManagement": {"smartDetectorAlertRules": "2021-04-01", "actionRules": "2021-08-08"},
    "Microsoft.Network": {"virtualNetworks": "2024-07-01", "privateEndpoints": "2024-07-01", "applicationGateways": "2024-07-01",
                          "publicIPAddresses": "2024-07-01",
                          "ApplicationGatewayWebApplicationFirewallPolicies": "2024-07-01"},
    "Microsoft.ContainerRegistry": {"registries": "2025-04-01"},
    "Microsoft.CognitiveServices": {"accounts": "2024-10-01"},
    "Microsoft.App": {"containerApps": "2025-07-01", "managedEnvironments": "2025-07-01", "jobs": "2025-07-01"},
    "Microsoft.KeyVault": {"vaults": "2024-11-01"},
    "Microsoft.ManagedIdentity": {"userAssignedIdentities": "2024-11-30"},
    "Microsoft.Compute": {"virtualMachineScaleSets": "2024-07-01", "virtualMachines": "2024-07-01", "disks": "2024-03-02",
                          "snapshots": "2024-03-02"},
    "Microsoft.ServiceBus": {"namespaces": "2021-11-01"},
    "Microsoft.EventHub": {"namespaces": "2024-01-01"},
    "Microsoft.Storage": {"storageAccounts": "2025-01-01"},
    "Microsoft.Cache": {"redis": "2024-11-01", "redisEnterprise": "2025-07-01"},
    "Microsoft.Automation": {"automationAccounts": "2024-10-23"},
    "Microsoft.AppConfiguration": {"configurationStores": "2024-06-01"},
    "Microsoft.StreamAnalytics": {"streamingjobs": "2020-03-01"},
    "Microsoft.Search": {"searchServices": "2025-05-01"},
    "Microsoft.DocumentDB": {"databaseAccounts": "2024-11-15"},
    "Microsoft.ApiManagement": {"service": "2024-05-01"},
    "Microsoft.Cdn": {"profiles": "2024-02-01"},
    "Microsoft.Sql": {"servers": "2023-08-01", "servers/databases": "2023-08-01", "servers/elasticPools": "2023-08-01"},
    "Microsoft.Web": {"sites": "2024-04-01", "connections": "2016-06-01"},
    "Microsoft.DataFactory": {"factories": "2018-06-01"},
    "Microsoft.Databricks": {"workspaces": "2024-05-01"},
    "Microsoft.RecoveryServices": {"vaults": "2025-02-01"},
    "Microsoft.Logic": {"workflows": "2019-05-01"},
}
BUS_ID = rid(RG, "Microsoft.ServiceBus/namespaces", "demo-shop-bus")


def _bus_entity(name, minutes_ago, active=0, dead=0, transfer_dead=0, **props):
    """A queue, topic or subscription as ARM lists it; `minutes_ago` is its accessedAt."""
    used = _iso(datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))
    counts = {"activeMessageCount": active, "deadLetterMessageCount": dead, "scheduledMessageCount": 0,
              "transferDeadLetterMessageCount": transfer_dead}
    return {"name": name, "properties": {"status": "Active", "accessedAt": used, "maxDeliveryCount": 10, "lockDuration": "PT1M",
                                         "defaultMessageTimeToLive": "P10675199DT2H48M5.4775807S", "countDetails": counts,
                                         **props}}


def _bus_lists():
    """A stuck reader (orders), a nearly full queue with dead letters (payments), and a topic whose billing
    subscription dead-letters and fails to forward, so every Needs attention rule has a case."""
    gb = 1024
    return {
        "/queues": [_bus_entity("orders", 180, active=1240, sizeInBytes=40 * 2**20, maxSizeInMegabytes=gb),
                    _bus_entity("payments", 2, active=12, dead=37, sizeInBytes=870 * 2**20, maxSizeInMegabytes=gb,
                                deadLetteringOnMessageExpiration=True, defaultMessageTimeToLive="P1D"),
                    _bus_entity("email", 1, sizeInBytes=2 * 2**20, maxSizeInMegabytes=gb)],
        "/topics": [_bus_entity("order-events", 1, subscriptionCount=2, sizeInBytes=12 * 2**20, maxSizeInMegabytes=gb)],
        "/topics/order-events/subscriptions": [
            _bus_entity("billing", 1, dead=5, transfer_dead=3, forwardTo="ledger", lockDuration="PT30S"),
            _bus_entity("analytics", 1)],
    }


def arm_get(path, query):
    lowered = path.lower().rstrip("/")
    if lowered == "/tenants":
        return {"value": [{"tenantId": TENANT_ID, "displayName": TENANT_NAME, "defaultDomain": "contoso.example"}]}
    if lowered == "/subscriptions":
        return {"value": [{"subscriptionId": SUBSCRIPTION_ID, "displayName": SUBSCRIPTION_NAME, "state": "Enabled",
                           "tenantId": TENANT_ID}]}
    found = re.match(rf"^{SUB.lower()}/providers/([\w.]+)$", lowered)
    if found:
        namespace = next((n for n in PROVIDER_VERSIONS if n.lower() == found.group(1)), None)
        if namespace:
            return {"namespace": namespace, "resourceTypes": [{"resourceType": t, "apiVersions": [v]}
                                                              for t, v in PROVIDER_VERSIONS[namespace].items()]}
    if lowered == f"{SUB.lower()}/providers/microsoft.insights/eventtypes/management/values":
        uri = re.search(r"resourceUri eq '([^']+)'", query.get("$filter") or "")
        return {"value": _host_events(uri.group(1) if uri else "")}
    if lowered.endswith(BUDGETS):
        return costs.budgets(lowered[:-len(BUDGETS)], RESOURCES)
    node_rg = f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.Compute".lower()
    if lowered == f"{node_rg}/virtualmachinescalesets":
        return {"value": NODE_SETS}
    if lowered == f"{node_rg}/virtualmachines":
        return {"value": []}
    if lowered.endswith("/virtualmachines") and lowered[:-len("/virtualmachines")] in {k.lower() for k in NODE_INSTANCES}:
        return {"value": next(v for k, v in NODE_INSTANCES.items() if k.lower() == lowered[:-len("/virtualmachines")])}
    if lowered.endswith("/providers/microsoft.authorization/roleassignments") and lowered.startswith(SUB.lower()):
        return {"value": [_reader_assignment(), *_app_assignments(), *_config_assignments()]}
    if lowered == "/providers/microsoft.authorization/roledefinitions":
        return {"value": [_role(READER_ROLE, "Reader", ["*/read"], []),
                          _role(CONTRIBUTOR_ROLE, "Contributor", ["*"], ["Microsoft.Authorization/*/Write",
                                                                         "Microsoft.Authorization/*/Delete"]),
                          _role(registry.ACRPULL, "AcrPull", ["Microsoft.ContainerRegistry/registries/pull/read"], []),
                          *[_role(guid, name, [], [], data) for guid, name, data in appconfig.ROLES]]}
    if lowered.endswith("/providers/microsoft.resourcehealth/availabilitystatuses") and lowered.startswith(SUB.lower()):
        return {"value": _health_history(path.rsplit("/providers/", 1)[0])}
    if lowered.endswith("/providers/microsoft.resourcehealth/availabilitystatuses/current") and lowered.startswith(SUB.lower()):
        return {"id": path, "properties": {"availabilityState": "Available", "summary": "There aren't any known Azure "
                                           "platform problems affecting this resource.", "reasonType": "",
                                           "occuredTime": _iso(datetime.now(timezone.utc) - timedelta(days=3))}}
    if lowered == f"{AKS_IDENTITY_ID.lower()}/federatedidentitycredentials":
        return {"value": FEDERATED}
    if lowered.endswith("/federatedidentitycredentials"):
        return {"value": []}
    if lowered.startswith(BUS_ID.lower() + "/"):
        found = _bus_lists().get(path[len(BUS_ID):].rstrip("/"))
        if found is not None:
            return {"value": found}
    found = (monitoring.arm_get(lowered, query) or _node_network(lowered) or edge.arm_get(lowered, query)
             or gateway.arm_get(lowered, query)
             or apps.arm_get(lowered, query) or event_hubs.arm_get(lowered, query) or vault.arm_get(lowered, query)
             or storage.arm_get(lowered, query) or cosmos.arm_get(lowered, query) or sql.arm_get(lowered, query)
             or apim.arm_get(lowered, query) or containers.arm_get(lowered, query)
             or openai.arm_get(lowered, query) or registry.arm_get(lowered, query) or factory.arm_get(lowered, query)
             or databricks.arm_get(lowered, query) or backup.arm_get(lowered, query) or compute.arm_get(lowered, query)
             or capacity.arm_get(lowered, query)
             or managed_redis.arm_get(lowered, query) or automation.arm_get(lowered, query)
             or appconfig.arm_get(lowered, query) or streaming.arm_get(lowered, query)
             or network.arm_get(lowered, query, _backends()))
    if found is not None:
        return found
    if lowered in BY_ID:
        return BY_ID[lowered]
    raise Unknown(f"GET {path}")


READER_ROLE = "acdd72a7-3385-48ef-bd42-f606fba81ae7"


def _reader_assignment():
    return {"id": f"{SUB}/providers/Microsoft.Authorization/roleAssignments/9e8d7c6b-5a49-4382-a716-f5e4d3c2b1a0",
            "name": "9e8d7c6b-5a49-4382-a716-f5e4d3c2b1a0",
            "properties": {"principalId": USER_OID, "principalType": "User", "scope": SUB,
                           "roleDefinitionId": f"{SUB}/providers/Microsoft.Authorization/roleDefinitions/{READER_ROLE}"}}


def answer(method, host, path, query, body):
    if host == "prices.azure.com" and method == "GET" and path == "/api/retail/prices":
        return capacity.prices(query)
    found = directory.answer(method, path, query) if host == "graph.microsoft.com" else None
    if found is not None:
        return found
    if host == "graph.microsoft.com" and method == "GET" and path.lower() == "/v1.0/serviceprincipals":
        field = "appId" if (query.get("$filter") or "").startswith("appId") else "id"
        wanted = set(re.findall(r"'([0-9a-f-]{36})'", query.get("$filter") or ""))
        return {"value": [sp for sp in SERVICE_PRINCIPALS if sp[field] in wanted]}
    if host == "graph.microsoft.com" and method == "GET" and path.lower() == "/v1.0/users" \
            and " in (" in (query.get("$filter") or ""):
        wanted = set(re.findall(r"'([0-9a-f-]{36})'", query.get("$filter") or ""))
        return {"value": [o for o in USERS if o["id"] in wanted]}
    if host == "graph.microsoft.com" and method == "GET" and re.fullmatch(r"/v1\.0/groups/[0-9a-f-]{36}", path.lower()):
        found = next((g for g in GROUPS if g["id"] == path.rsplit("/", 1)[-1].lower()), None)
        return found or (404, {"error": {"code": "Request_ResourceNotFound", "message": "Resource does not exist."}})
    if host == "graph.microsoft.com" and method == "GET" and path.lower().startswith("/v1.0/directoryobjects/"):
        found = next((sp for sp in SERVICE_PRINCIPALS if sp["id"] == path.rsplit("/", 1)[-1].lower()), None)
        return ({**found, "@odata.type": "#microsoft.graph.servicePrincipal"} if found else
                (404, {"error": {"code": "Request_ResourceNotFound", "message": "Resource does not exist."}}))
    if host == "management.azure.com":
        if method == "POST" and path.lower().endswith("/providers/microsoft.resourcegraph/resources"):
            return resource_graph(body or {})
        if method == "POST" and path.lower().endswith(COST_QUERY):
            return costs.query(path[:-len(COST_QUERY)], body, RESOURCES)
        if method == "POST" and path.lower() == f"{CLUSTER_ID.lower()}/providers/microsoft.insights/logs" \
                and (found := capacity.cluster_logs(body)) is not None:
            return found
        if method == "POST" and path.lower() == f"{vault.KV_ID.lower()}/providers/microsoft.insights/logs":
            return vault.audit_log()
        if method == "POST" and path.lower() == f"{network.STORAGE_ID.lower()}/providers/microsoft.insights/logs":
            return storage.logs()
        if method == "POST" and path.lower() == f"{cosmos.COSMOS_ID.lower()}/providers/microsoft.insights/logs":
            return cosmos.logs()
        if method == "POST" and path.lower() == f"{network.SQL_DB_ID.lower()}/providers/microsoft.insights/logs":
            return sql.logs()
        if method == "POST" and path.lower() == f"{edge.FD_ID.lower()}/providers/microsoft.insights/logs":
            return edge.logs()
        if method == "POST" and path.lower() == f"{apim.APIM_ID.lower()}/providers/microsoft.insights/logs":
            return apim.logs()
        if method == "POST" and path.lower() == f"{containers.APPS_ENV_ID.lower()}/providers/microsoft.insights/logs":
            return containers.logs(body)
        if method == "POST" and path.lower() == f"{openai.OPENAI_ID.lower()}/providers/microsoft.insights/logs":
            return openai.logs()
        if method == "POST" and path.lower() == f"{factory.ADF_ID.lower()}/providers/microsoft.insights/logs":
            return factory.logs()
        if method == "POST" and path.lower() == f"{databricks.DBW_ID.lower()}/providers/microsoft.insights/logs":
            return databricks.logs()
        if method == "POST" and path.lower() == f"{appconfig.CONFIG_ID.lower()}/providers/microsoft.insights/logs":
            return appconfig.logs(JOBS_MI)
        if method == "POST" and path.lower() == f"{streaming.JOB_ID.lower()}/providers/microsoft.insights/logs":
            return streaming.logs()
        if method == "GET":
            return arm_get(path, query)
    raise Unknown(f"{method} {host}{path}")


def empty_for(method, path, body):
    lowered = path.lower()
    if lowered.endswith("/microsoft.resourcegraph/resources"):
        return {"data": [], "count": 0, "totalRecords": 0}
    if lowered.endswith("/providers/microsoft.insights/logs"):
        return {"tables": []}
    return {"value": []} if method == "GET" else {}


CONTRIBUTOR_ROLE = "b24988ac-6180-42a0-ab88-20f7382dd24c"
# Who can act on demoshopst: the jobs app's identity on it; Terraform and a pipeline above it (subscription, group).
SERVICE_PRINCIPALS = [
    {"id": JOBS_MI, "appId": "8e4b3f5a-6c7d-4e8f-b09a-0c1d2e3f4a5b", "displayName": "demo-shop-jobs",
     "servicePrincipalType": "ManagedIdentity", "appOwnerOrganizationId": None, "accountEnabled": True,
     "alternativeNames": ["isExplicit=False", apps.JOBS_ID]},
    {"id": TERRAFORM_SP, "appId": "9f5c4a6b-7d8e-4f9a-a1b0-1d2e3f4a5b6c", "displayName": "terraform-platform",
     "servicePrincipalType": "Application", "appOwnerOrganizationId": TENANT_ID, "accountEnabled": True,
     "alternativeNames": []},
    {"id": PIPELINE_SP, "appId": "0a6d5b7c-8e9f-4a0b-b2c1-2e3f4a5b6c7d", "displayName": "shop-deploy-pipeline",
     "servicePrincipalType": "Application", "appOwnerOrganizationId": TENANT_ID, "accountEnabled": True,
     "alternativeNames": []},
    {"id": directory.OLD_WEBHOOK_SP, "appId": directory.APPS[2]["appId"], "displayName": "shop-old-webhook",
     "servicePrincipalType": "Application", "appOwnerOrganizationId": TENANT_ID, "accountEnabled": True,
     "alternativeNames": []}]


def _role(role_id, name, actions, not_actions, data_actions=()):
    return {"id": f"/providers/Microsoft.Authorization/roleDefinitions/{role_id}", "name": role_id,
            "properties": {"roleName": name, "type": "BuiltInRole", "permissions": [
                {"actions": actions, "notActions": not_actions, "dataActions": list(data_actions), "notDataActions": []}]}}


def _config_assignments():
    """The config store: the jobs app's identity reads its settings, the deploy pipeline owns them."""
    return appconfig.assignments([(JOBS_MI, "ServicePrincipal", appconfig.DATA_READER, appconfig.CONFIG_ID),
                                  (PIPELINE_SP, "ServicePrincipal", appconfig.DATA_OWNER, appconfig.CONFIG_ID)])


def _app_assignments():
    def one(n, principal, role, scope, kind="ServicePrincipal"):
        name = f"1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5{n}"
        return {"id": f"{scope}/providers/Microsoft.Authorization/roleAssignments/{name}", "name": name, "properties": {
            "principalId": principal, "principalType": kind, "scope": scope,
            "roleDefinitionId": f"{SUB}/providers/Microsoft.Authorization/roleDefinitions/{role}"}}
    return [one(1, JOBS_MI, READER_ROLE, network.STORAGE_ID), one(2, TERRAFORM_SP, CONTRIBUTOR_ROLE, SUB),
            one(3, PIPELINE_SP, CONTRIBUTOR_ROLE, f"{SUB}/resourceGroups/{RG}"),
            one(4, DANA, CONTRIBUTOR_ROLE, network.STORAGE_ID, "User"),
            one(5, STORAGE_ADMINS, READER_ROLE, network.STORAGE_ID, "Group")]


# People and groups with roles in the demo, as Microsoft Graph answers for them.
USERS = [{"id": USER_OID, "displayName": "Demo User", "userPrincipalName": USER_NAME, "accountEnabled": True,
          "userType": "Member"},
         {"id": DANA, "displayName": "Dana Silva", "userPrincipalName": "dana@contoso.example", "accountEnabled": True,
          "userType": "Member"}]
GROUPS = [{"id": STORAGE_ADMINS, "displayName": "shop-storage-admins"}]


# Resource Graph lists the config store's data roles too, so its dependency graph shows the jobs app and the pipeline.
TABLES["authorizationresources"] = registry.ASSIGNMENTS + [
    {**a, "type": "microsoft.authorization/roleassignments", "subscriptionId": SUBSCRIPTION_ID} for a in _config_assignments()]
