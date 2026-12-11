"""The made-up Azure the demo answers from: one tenant, subscription and resource group around one AKS cluster whose
Kubernetes side is the kind cluster (its pools come from cluster/fake_cluster.py, so both sides agree)."""
import re
from datetime import datetime, timedelta, timezone

from . import kql
from .cluster.fake_cluster import IMAGE, POOLS, node_names

TENANT_ID = "7d0c3e10-5a1b-4c2d-9e8f-0a1b2c3d4e5f"
TENANT_NAME = "Contoso Demo"
SUBSCRIPTION_ID = "3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c"
SUBSCRIPTION_NAME = "demo-prod-001"
USER_OID = "0a9b8c7d-6e5f-4a3b-2c1d-0e9f8a7b6c5d"
USER_NAME = "demo.user@contoso.example"
LOCATION = "canadacentral"
RG = "demo-shop-rg"
CLUSTER = "demo-shop-aks"
NODE_RG = f"MC_{RG}_{CLUSTER}_{LOCATION}"
# The node Azure flags as on a degraded host, with a redeploy date ahead (Nodes → Azure host events).
DEGRADED_NODE_INDEX = 4

SUB = f"/subscriptions/{SUBSCRIPTION_ID}"
TAGS = {"workload": "shop", "env": "prod", "costcenter": "1234567"}
AUTOSCALE = {"system": (3, 5), "web": (5, 22), "orders": (8, 14), "catalog": (7, 17), "reports": (3, 5),
             "search": (3, 6), "gpu": (1, 5)}


class Unknown(Exception):
    """A request the scenario has no answer for yet."""


def rid(group, provider, name):
    return f"{SUB}/resourceGroups/{group}/providers/{provider}/{name}"


def _resource(group, provider, name, kind=None, properties=None, sku=None, tags=None):
    return {"id": rid(group, provider, name), "name": name, "type": provider.lower(), "location": LOCATION,
            "resourceGroup": group.lower(), "subscriptionId": SUBSCRIPTION_ID, "tenantId": TENANT_ID,
            "kind": kind or "", "tags": TAGS if tags is None else tags, "sku": sku, "properties": properties or {},
            "identity": None, "zones": None, "managedBy": ""}


WORKSPACE_ID = rid(RG, "Microsoft.OperationalInsights/workspaces", "demo-shop-logs")
VNET_ID = rid(RG, "Microsoft.Network/virtualNetworks", "demo-shop-vnet")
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
            "type": "VirtualMachineScaleSets", "vnetSubnetID": f"{VNET_ID}/subnets/aks-nodes",
            "nodeTaints": ["sku=gpu:NoSchedule"] if pool == "gpu" else None,
        })
    profiles.append({**profiles[-1], "name": KIND_POOL, "count": 1, "vmSize": KIND_SIZE, "maxPods": 110,
                     "enableAutoScaling": False, "minCount": None, "maxCount": None, "availabilityZones": ["1"],
                     "nodeTaints": None})
    return profiles


def _cluster():
    properties = {
        "provisioningState": "Succeeded", "powerState": {"code": "Running"}, "kubernetesVersion": "1.36.3",
        "currentKubernetesVersion": "1.36.3", "dnsPrefix": "demo-shop", "fqdn": "127.0.0.1",
        "azurePortalFQDN": "", "nodeResourceGroup": NODE_RG, "enableRBAC": True,
        "agentPoolProfiles": _pool_profiles(),
        "addonProfiles": {"omsagent": {"enabled": True, "config": {"logAnalyticsWorkspaceResourceID": WORKSPACE_ID}},
                          "azureKeyvaultSecretsProvider": {"enabled": False}},
        "aadProfile": {"managed": True, "enableAzureRBAC": True, "tenantID": TENANT_ID},
        "disableLocalAccounts": True,
        "networkProfile": {"networkPlugin": "azure", "networkPluginMode": "overlay", "networkPolicy": "cilium",
                           "loadBalancerSku": "standard", "outboundType": "loadBalancer"},
        "autoUpgradeProfile": {"upgradeChannel": "patch", "nodeOSUpgradeChannel": "NodeImage"},
        "apiServerAccessProfile": {"enablePrivateCluster": False},
        "securityProfile": {"defender": {"securityMonitoring": {"enabled": True}}},
    }
    return _resource(RG, "Microsoft.ContainerService/managedClusters", CLUSTER, kind="Base",
                     sku={"name": "Base", "tier": "Standard"}, properties=properties)


def _node_sets():
    """One scale set per pool in the node resource group, each instance named like its Kubernetes node."""
    sets, instances = [], {}
    for pool, name in [*node_names(), (KIND_POOL, KIND_NODE)]:
        scale_set = name.rsplit("-", 1)[0] + "-vmss"
        set_id = rid(NODE_RG, "Microsoft.Compute/virtualMachineScaleSets", scale_set)
        size, count = (POOLS[pool][0], POOLS[pool][5]) if pool in POOLS else (KIND_SIZE, 1)
        if set_id not in instances:
            sets.append({**_resource(NODE_RG, "Microsoft.Compute/virtualMachineScaleSets", scale_set,
                                     sku={"name": size, "capacity": count}, tags={"aks-managed-poolName": pool}),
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
    _resource(RG, "Microsoft.OperationalInsights/workspaces", "demo-shop-logs",
              properties={"provisioningState": "Succeeded", "retentionInDays": 30, "sku": {"name": "PerGB2018"},
                          "customerId": "5c4b3a29-1807-4f6e-8d5c-4b3a29180716"}),
    _resource(RG, "Microsoft.Network/virtualNetworks", "demo-shop-vnet", properties={
        "provisioningState": "Succeeded", "addressSpace": {"addressPrefixes": ["10.40.0.0/16"]},
        "subnets": [{"name": "aks-nodes", "id": f"{VNET_ID}/subnets/aks-nodes",
                     "properties": {"addressPrefix": "10.40.0.0/22", "provisioningState": "Succeeded"}}]}),
    _resource(RG, "Microsoft.ContainerRegistry/registries", "demoshopacr", sku={"name": "Premium", "tier": "Premium"},
              properties={"provisioningState": "Succeeded", "loginServer": "demoshopacr.azurecr.io",
                          "adminUserEnabled": False, "publicNetworkAccess": "Enabled"}),
    _resource(RG, "Microsoft.KeyVault/vaults", "demo-shop-kv", properties={
        "provisioningState": "Succeeded", "enableRbacAuthorization": True, "enableSoftDelete": True,
        "enablePurgeProtection": True, "publicNetworkAccess": "Enabled", "tenantId": TENANT_ID,
        "vaultUri": "https://demo-shop-kv.vault.azure.net/", "sku": {"family": "A", "name": "standard"}}),
    _resource(RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-shop-aks-identity", properties={
        "principalId": "6b5a4938-2716-4e5d-9c8b-7a6948372615", "clientId": "1f2e3d4c-5b6a-4978-8695-a4b3c2d1e0f9",
        "tenantId": TENANT_ID}),
    _resource(RG, "Microsoft.ServiceBus/namespaces", "demo-shop-bus", sku={"name": "Standard", "tier": "Standard"},
              properties={"provisioningState": "Succeeded", "status": "Active", "minimumTlsVersion": "1.2",
                          "publicNetworkAccess": "Enabled", "disableLocalAuth": True}),
    _resource(RG, "Microsoft.Network/publicIPAddresses", "demo-shop-ingress-ip", sku={"name": "Standard"},
              properties={"provisioningState": "Failed", "publicIPAllocationMethod": "Static"}),  # a deployment that failed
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
TABLES = {"resources": RESOURCES, "resourcecontainers": CONTAINERS, "healthresources": HEALTH,
          "alertsmanagementresources": ALERTS}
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
    node = [v for vs in NODE_INSTANCES.values() for v in vs][DEGRADED_NODE_INDEX]
    return node, node["id"].rsplit("/virtualMachines/", 1)[0]


def _host_events(resource_uri):
    """Read per scale set, as Azure's Activity Log names each instance: a degraded host under one node with a redeploy
    date ten days ahead, and a node the pool already replaced after a host failure. Nothing for the other sets."""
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
    "Microsoft.Network": {"virtualNetworks": "2024-07-01"},
    "Microsoft.ContainerRegistry": {"registries": "2025-04-01"},
    "Microsoft.KeyVault": {"vaults": "2024-11-01"},
    "Microsoft.ManagedIdentity": {"userAssignedIdentities": "2024-11-30"},
    "Microsoft.Compute": {"virtualMachineScaleSets": "2024-07-01"},
    "Microsoft.ServiceBus": {"namespaces": "2021-11-01"},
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
    node_rg = f"{SUB}/resourceGroups/{NODE_RG}/providers/Microsoft.Compute".lower()
    if lowered == f"{node_rg}/virtualmachinescalesets":
        return {"value": NODE_SETS}
    if lowered == f"{node_rg}/virtualmachines":
        return {"value": []}
    if lowered.endswith("/virtualmachines") and lowered[:-len("/virtualmachines")] in {k.lower() for k in NODE_INSTANCES}:
        return {"value": next(v for k, v in NODE_INSTANCES.items() if k.lower() == lowered[:-len("/virtualmachines")])}
    if lowered.endswith("/providers/microsoft.authorization/roleassignments") and lowered.startswith(SUB.lower()):
        return {"value": [_reader_assignment()]}
    if lowered == "/providers/microsoft.authorization/roledefinitions":
        return {"value": [{"id": f"/providers/Microsoft.Authorization/roleDefinitions/{READER_ROLE}", "name": READER_ROLE,
                           "properties": {"roleName": "Reader", "type": "BuiltInRole",
                                          "permissions": [{"actions": ["*/read"], "notActions": [],
                                                           "dataActions": [], "notDataActions": []}]}}]}
    if lowered.endswith("/providers/microsoft.resourcehealth/availabilitystatuses") and lowered.startswith(SUB.lower()):
        return {"value": _health_history(path.rsplit("/providers/", 1)[0])}
    if lowered.endswith("/providers/microsoft.resourcehealth/availabilitystatuses/current") and lowered.startswith(SUB.lower()):
        return {"id": path, "properties": {"availabilityState": "Available", "summary": "There aren't any known Azure "
                                           "platform problems affecting this resource.", "reasonType": "",
                                           "occuredTime": _iso(datetime.now(timezone.utc) - timedelta(days=3))}}
    if lowered.startswith(BUS_ID.lower() + "/"):
        found = _bus_lists().get(path[len(BUS_ID):].rstrip("/"))
        if found is not None:
            return {"value": found}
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
    if host == "management.azure.com":
        if method == "POST" and path.lower().endswith("/providers/microsoft.resourcegraph/resources"):
            return resource_graph(body or {})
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
