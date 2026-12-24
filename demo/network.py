"""The demo's network, so every Network tab has something wrong to find. The storage account's blob zone answers an old
IP (its endpoint was recreated) and its file zone is linked to no network; the NSG in front changed two hours ago. The
AKS nodes go out through the load balancer while their subnet sends 0.0.0.0/0 to the hub firewall, and the node on a
degraded host fails its load balancer probe. The web app's internet calls skip the firewall route (the checkout app's go
through it, ahead of the subnet's NAT gateway), the NAT gateway runs
out of SNAT ports, the firewall is close to it, the VPN to the office is down and a Traffic Manager endpoint fails its
check. A public IP left over from a failed deployment is attached to nothing. The Redis cache is nearly full with an
eviction policy that refuses writes when it is, failed over once in the last hour and has no patch schedule."""
from datetime import datetime, timedelta, timezone

from .base import JOBS_MI, NODE_RG, RG, SITE_THUMB, SUBSCRIPTION_ID, metric_payload, resource, rid

HUB_RG = "demo-hub-rg"
VNET_ID = rid(RG, "Microsoft.Network/virtualNetworks", "demo-shop-vnet")
NODES_SUBNET, ENDPOINTS_SUBNET, APPS_SUBNET = (f"{VNET_ID}/subnets/{n}" for n in ("aks-nodes", "endpoints", "apps-integration"))
STORAGE_ID = rid(RG, "Microsoft.Storage/storageAccounts", "demoshopst")
PE_ID = rid(RG, "Microsoft.Network/privateEndpoints", "demoshopst-pe")
PE_NIC_ID = rid(RG, "Microsoft.Network/networkInterfaces", "demoshopst-pe-nic")
NSG_ID = rid(RG, "Microsoft.Network/networkSecurityGroups", "demo-endpoints-nsg")
AKS_NSG_ID = rid(RG, "Microsoft.Network/networkSecurityGroups", "demo-aks-nodes-nsg")
ROUTES_ID = rid(RG, "Microsoft.Network/routeTables", "demo-to-firewall")
ZONES = {kind: rid(RG, "Microsoft.Network/privateDnsZones", f"privatelink.{kind}.core.windows.net") for kind in ("blob", "file")}
ENDPOINT_IPS = {"blob": "10.40.8.5", "file": "10.40.8.6", "queue": "10.40.8.7"}  # queue: answered by your own DNS
ZONE_ANSWERS = {"blob": "10.40.8.9", "file": "10.40.8.6"}
FIREWALL_ID, FIREWALL_IP = rid(HUB_RG, "Microsoft.Network/azureFirewalls", "demo-hub-fw"), "10.0.0.4"
LB_ID = rid(NODE_RG, "Microsoft.Network/loadBalancers", "kubernetes")
LB_POOL, LB_FRONT = f"{LB_ID}/backendAddressPools/kubernetes", f"{LB_ID}/frontendIPConfigurations/ingress"
NAT_ID = rid(RG, "Microsoft.Network/natGateways", "demo-shop-egress")
VPN_ID = rid(HUB_RG, "Microsoft.Network/virtualNetworkGateways", "demo-hub-vpn")
NODE_SUBNET_USED = 61
PLAN_ID = rid(RG, "Microsoft.Web/serverFarms", "demo-shop-plan")
CACHE_ID = rid(RG, "Microsoft.Cache/redis", "demo-shop-cache")
JOBS_ID = rid(RG, "Microsoft.Web/sites", "demo-shop-jobs")
SQL_ID = rid(RG, "Microsoft.Sql/servers", "demo-shop-sql")
SQL_DB_ID = f"{SQL_ID}/databases/orders"
OUTBOUND = "20.48.2.10,20.48.2.11"
WEB_ASG_ID = rid(RG, "Microsoft.Network/applicationSecurityGroups", "demo-shop-web-asg")  # named by a rule, holds no NIC


def node_address(index):
    """The private IP of the index-th node across every pool's scale set."""
    return f"10.40.0.{4 + index}"


def scale_set_properties():
    """What every AKS node scale set gets: a NIC in the node subnet, in the cluster load balancer's pool."""
    return {"orchestrationMode": "Uniform", "virtualMachineProfile": {"networkProfile": {"networkInterfaceConfigurations": [
        {"name": "aks-nic", "properties": {"primary": True, "enableAcceleratedNetworking": True, "ipConfigurations": [
            {"name": "ipconfig1", "properties": {"subnet": {"id": NODES_SUBNET},
                                                 "loadBalancerBackendAddressPools": [{"id": LB_POOL}]}}]}}]}}}


def instance_nics(set_id, numbered):
    """A scale set's NIC list: [(instance number, node index)]."""
    return {"value": [{"properties": {"virtualMachine": {"id": f"{set_id}/virtualMachines/{n}"},
                                      "ipConfigurations": [{"properties": {"privateIPAddress": node_address(i)}}]}}
                      for n, i in numbered]}


def _storage():
    fqdn = {kind: f"demoshopst.{kind}.core.windows.net" for kind in ENDPOINT_IPS}
    return [
        resource(RG, "Microsoft.Storage/storageAccounts", "demoshopst", kind="StorageV2", sku={"name": "Standard_GZRS"},
                 properties={"provisioningState": "Succeeded", "statusOfPrimary": "available", "publicNetworkAccess": "Enabled",
                             "secondaryLocation": "canadaeast", "statusOfSecondary": "available",
                             "networkAcls": {"defaultAction": "Deny", "bypass": "AzureServices",
                                             "ipRules": [{"value": "203.0.113.50", "action": "Allow"}], "virtualNetworkRules": []},
                             "privateEndpointConnections": [{"properties": {
                                 "privateEndpoint": {"id": PE_ID},
                                 "privateLinkServiceConnectionState": {"status": "Approved"}}}]}),
        resource(RG, "Microsoft.Network/privateEndpoints", "demoshopst-pe", properties={
            "provisioningState": "Succeeded", "subnet": {"id": ENDPOINTS_SUBNET}, "networkInterfaces": [{"id": PE_NIC_ID}],
            "customDnsConfigs": [{"fqdn": fqdn[kind], "ipAddresses": [ip]} for kind, ip in ENDPOINT_IPS.items()],
            "privateLinkServiceConnections": [{"properties": {"groupIds": ["blob", "file", "queue"], "privateLinkServiceId": STORAGE_ID,
                                                              "privateLinkServiceConnectionState": {"status": "Approved"}}}]}),
        resource(RG, "Microsoft.Network/networkInterfaces", "demoshopst-pe-nic", properties={
            "privateEndpoint": {"id": PE_ID}, "ipConfigurations": [
                {"name": kind, "properties": {"privateIPAddress": ip, "subnet": {"id": ENDPOINTS_SUBNET},
                                              "privateLinkConnectionProperties": {"groupId": kind, "fqdns": [fqdn[kind]]}}}
                for kind, ip in ENDPOINT_IPS.items()]}),
        resource(RG, "Microsoft.Network/networkSecurityGroups", "demo-endpoints-nsg", properties={
            "subnets": [{"id": ENDPOINTS_SUBNET}], "securityRules": [
                {"name": "deny-internet-443", "properties": {"priority": 100, "direction": "Inbound", "access": "Deny",
                                                             "protocol": "Tcp", "sourceAddressPrefix": "Internet",
                                                             "destinationAddressPrefix": "*", "destinationPortRange": "443"}},
                {"name": "allow-vnet", "properties": {"priority": 200, "direction": "Inbound", "access": "Allow", "protocol": "*",
                                                      "sourceAddressPrefix": "VirtualNetwork", "destinationAddressPrefix": "*",
                                                      "destinationPortRange": "*"}},
                {"name": "allow-web-to-endpoints", "properties": {
                    "priority": 300, "direction": "Inbound", "access": "Allow", "protocol": "Tcp", "destinationPortRange": "443",
                    "sourceApplicationSecurityGroups": [{"id": WEB_ASG_ID}], "destinationAddressPrefix": "*"}}]}),
        *[resource(RG, "Microsoft.Network/privateDnsZones", f"privatelink.{kind}.core.windows.net",
                   properties={"numberOfRecordSets": 2}) for kind in ZONES],
        {**resource(RG, "Microsoft.Network/privateDnsZones", "privatelink.blob.core.windows.net/virtualNetworkLinks/demo-shop-vnet",
                    properties={"virtualNetwork": {"id": VNET_ID}, "registrationEnabled": False,
                                "virtualNetworkLinkState": "Completed"}),
         "type": "microsoft.network/privatednszones/virtualnetworklinks", "name": "demo-shop-vnet"},
    ]


def _vnet():
    def subnet(name, prefix, **more):
        return {"name": name, "id": f"{VNET_ID}/subnets/{name}",
                "properties": {"addressPrefix": prefix, "provisioningState": "Succeeded", **more}}
    return resource(RG, "Microsoft.Network/virtualNetworks", "demo-shop-vnet", properties={
        "provisioningState": "Succeeded", "addressSpace": {"addressPrefixes": ["10.40.0.0/16"]},
        "subnets": [subnet("aks-nodes", "10.40.0.0/22", routeTable={"id": ROUTES_ID}, networkSecurityGroup={"id": AKS_NSG_ID},
                           ipConfigurations=[{"id": f"{NODES_SUBNET}/ip/{i}"} for i in range(NODE_SUBNET_USED)]),
                    subnet("endpoints", "10.40.8.0/24", networkSecurityGroup={"id": NSG_ID}, routeTable={"id": ROUTES_ID},
                           privateEndpointNetworkPolicies="Enabled", ipConfigurations=[{"id": PE_NIC_ID}]),
                    subnet("apps-integration", "10.40.12.0/26", routeTable={"id": ROUTES_ID}, natGateway={"id": NAT_ID},
                           delegations=[{"properties": {"serviceName": "Microsoft.Web/serverFarms"}}])],
        "dhcpOptions": {"dnsServers": [FIREWALL_IP]},
        "virtualNetworkPeerings": [{"name": "to-hub", "properties": {  # the hub's address space changed: not synced yet
            "peeringState": "Connected", "peeringSyncLevel": "LocalNotInSync", "useRemoteGateways": True,
            "remoteVirtualNetwork": {"id": rid(HUB_RG, "Microsoft.Network/virtualNetworks", "demo-hub-vnet")}}}]})


def _rule(name, direction, priority, access, source, destination, ports, protocol="Tcp"):
    many = {"destinationPortRanges": ports} if isinstance(ports, list) else {"destinationPortRange": ports}
    return {"name": name, "properties": {"priority": priority, "direction": direction, "access": access, "protocol": protocol,
                                         "sourceAddressPrefix": source, "destinationAddressPrefix": destination, **many}}


def _routing():
    return [
        resource(RG, "Microsoft.Network/networkSecurityGroups", "demo-aks-nodes-nsg", properties={
            "subnets": [{"id": NODES_SUBNET}], "securityRules": [
                _rule("allow-web-in", "Inbound", 100, "Allow", "Internet", "*", "80"),
                _rule("allow-mesh-in", "Inbound", 110, "Allow", "VirtualNetwork", "*", ["15012", "15017", "15020-15021"]),
                _rule("allow-nodeports-in", "Inbound", 120, "Allow", "AzureLoadBalancer", "*", "30000-32767"),
                _rule("allow-agents-in", "Inbound", 130, "Allow", "VirtualNetwork", "*", ["10250", "10255", "24321"]),
                _rule("allow-vendor-ssh-in", "Inbound", 150, "Allow", "Internet", "*", "22"),  # above the deny: SSH is open
                _rule("deny-ssh-in", "Inbound", 200, "Deny", "Internet", "*", "22"),
                _rule("allow-azure-out", "Outbound", 100, "Allow", "*", "AzureCloud", "443"),
                _rule("deny-smtp-out", "Outbound", 200, "Deny", "*", "Internet", "25")]}),
        resource(RG, "Microsoft.Network/routeTables", "demo-to-firewall", properties={
            "subnets": [{"id": s} for s in (NODES_SUBNET, ENDPOINTS_SUBNET, APPS_SUBNET)], "routes": [
                {"name": "default", "properties": {"addressPrefix": "0.0.0.0/0", "nextHopType": "VirtualAppliance",
                                                   "nextHopIpAddress": FIREWALL_IP}},
                {"name": "old-nva", "properties": {"addressPrefix": "192.168.0.0/16", "nextHopType": "VirtualAppliance",
                                                   "nextHopIpAddress": "10.0.0.36"}}]}),  # the appliance was removed
        resource(HUB_RG, "Microsoft.Network/azureFirewalls", "demo-hub-fw", properties={
            "provisioningState": "Succeeded", "sku": {"name": "AZFW_VNet", "tier": "Standard"}, "threatIntelMode": "Alert",
            "firewallPolicy": {"id": rid(HUB_RG, "Microsoft.Network/firewallPolicies", "demo-hub-policy")},
            "ipConfigurations": [{"name": "ipconfig", "properties": {
                "privateIPAddress": FIREWALL_IP, "publicIPAddress": {"id": rid(HUB_RG, "Microsoft.Network/publicIPAddresses", "demo-hub-fw-ip")}}}]}),
        resource(HUB_RG, "Microsoft.Network/publicIPAddresses", "demo-hub-fw-ip", sku={"name": "Standard"}, properties={
            "ipAddress": "20.48.1.30", "publicIPAllocationMethod": "Static", "provisioningState": "Succeeded",
            "ipConfiguration": {"id": f"{FIREWALL_ID}/azureFirewallIpConfigurations/ipconfig"}}),
        resource(RG, "Microsoft.Network/natGateways", "demo-shop-egress", sku={"name": "Standard"}, properties={
            "idleTimeoutInMinutes": 4, "subnets": [{"id": APPS_SUBNET}],
            "publicIpAddresses": [{"id": rid(RG, "Microsoft.Network/publicIPAddresses", "demo-shop-egress-ip")}]}),
        resource(RG, "Microsoft.Network/publicIPAddresses", "demo-shop-egress-ip", sku={"name": "Standard"}, properties={
            "ipAddress": "20.48.1.20", "publicIPAllocationMethod": "Static", "provisioningState": "Succeeded",
            "natGateway": {"id": NAT_ID}}),
        resource(RG, "Microsoft.Network/publicIPAddresses", "demo-shop-ingress-ip", sku={"name": "Standard"},
                 properties={"provisioningState": "Failed", "publicIPAllocationMethod": "Static"}),  # a deployment that failed
    ]


def _edges():
    """The cluster's load balancer, the web app, Traffic Manager in front, and the VPN to the office."""
    return [
        resource(NODE_RG, "Microsoft.Network/loadBalancers", "kubernetes", sku={"name": "Standard"}, properties={
            "frontendIPConfigurations": [{"id": LB_FRONT, "name": "ingress", "properties": {
                "publicIPAddress": {"id": rid(NODE_RG, "Microsoft.Network/publicIPAddresses", "kubernetes-ingress")}}}],
            "backendAddressPools": [{"name": "kubernetes", "id": LB_POOL, "properties": {
                "backendIPConfigurations": [{"id": f"{LB_POOL}/member/{i}"} for i in range(NODE_SUBNET_USED)]}}],
            "probes": [{"id": f"{LB_ID}/probes/http", "name": "http", "properties": {"protocol": "Tcp", "port": 80}}],
            "loadBalancingRules": [{"name": "http", "properties": {
                "frontendIPConfiguration": {"id": LB_FRONT}, "frontendPort": 80, "backendPort": 80,
                "probe": {"id": f"{LB_ID}/probes/http"}}}]}),
        resource(NODE_RG, "Microsoft.Network/publicIPAddresses", "kubernetes-ingress", sku={"name": "Standard"}, properties={
            "ipAddress": "20.48.1.10", "publicIPAllocationMethod": "Static", "provisioningState": "Succeeded",
            "ipConfiguration": {"id": LB_FRONT}}),
        resource(RG, "Microsoft.Web/serverFarms", "demo-shop-plan", kind="app", sku={"name": "P1v3", "capacity": 2},
                 properties={"status": "Ready", "numberOfSites": 3}),
        resource(RG, "Microsoft.Web/sites", "demo-shop-web", kind="app", properties={
            "state": "Running", "defaultHostName": "demo-shop-web.azurewebsites.net", "virtualNetworkSubnetId": APPS_SUBNET,
            "outboundVnetRouting": {"allTraffic": False, "applicationTraffic": False, "imagePullTraffic": True},
            "httpsOnly": True, "serverFarmId": PLAN_ID, "outboundIpAddresses": OUTBOUND,
            "possibleOutboundIpAddresses": f"{OUTBOUND},20.48.2.12,20.48.2.13"}),
        resource(RG, "Microsoft.Web/sites", "demo-shop-checkout", kind="app", properties={  # all traffic: via the firewall
            "state": "Running", "defaultHostName": "demo-shop-checkout.azurewebsites.net", "virtualNetworkSubnetId": APPS_SUBNET,
            "outboundVnetRouting": {"allTraffic": True, "applicationTraffic": True, "imagePullTraffic": True},
            "httpsOnly": True, "serverFarmId": PLAN_ID, "outboundIpAddresses": OUTBOUND, "possibleOutboundIpAddresses": OUTBOUND,
            "hostNameSslStates": [{"name": "demo-shop-checkout.azurewebsites.net", "sslState": "Disabled"},
                                  {"name": "shop.contoso.example", "sslState": "SniEnabled", "thumbprint": SITE_THUMB}]}),
        {**resource(RG, "Microsoft.Web/sites", "demo-shop-jobs", kind="functionapp", properties={
            "state": "Running", "defaultHostName": "demo-shop-jobs.azurewebsites.net", "httpsOnly": True,
            "publicNetworkAccess": "Disabled", "serverFarmId": PLAN_ID, "outboundIpAddresses": OUTBOUND,
            "possibleOutboundIpAddresses": OUTBOUND}), "identity": {"type": "SystemAssigned", "principalId": JOBS_MI}},
        resource(RG, "Microsoft.Sql/servers", "demo-shop-sql", properties={
            "publicNetworkAccess": "Enabled", "fullyQualifiedDomainName": "demo-shop-sql.database.windows.net",
            "minimalTlsVersion": "1.2", "state": "Ready"}),
        {**resource(RG, "Microsoft.Sql/servers/demo-shop-sql/databases", "orders",
                    sku={"name": "Standard", "tier": "Standard", "capacity": 20},
                    properties={"status": "Online", "currentServiceObjectiveName": "S1", "maxSizeBytes": 250 * 2**30,
                                "currentBackupStorageRedundancy": "Geo"}), "type": "microsoft.sql/servers/databases"},
        resource(RG, "Microsoft.Network/trafficManagerProfiles", "demo-shop-tm", properties={
            "profileStatus": "Enabled", "trafficRoutingMethod": "Priority",
            "dnsConfig": {"relativeName": "demo-shop", "fqdn": "demo-shop.trafficmanager.net", "ttl": 60},
            "monitorConfig": {"profileMonitorStatus": "Online", "protocol": "HTTPS", "port": 443, "path": "/health"},
            "endpoints": [
                {"name": "canada-central", "properties": {"target": "demo-shop-web.azurewebsites.net", "endpointStatus": "Enabled",
                                                          "endpointMonitorStatus": "Online"}},
                {"name": "canada-east", "properties": {"target": "demo-shop-east.azurewebsites.net", "endpointStatus": "Enabled",
                                                       "endpointMonitorStatus": "Degraded"}}]}),
        resource(HUB_RG, "Microsoft.Network/virtualNetworkGateways", "demo-hub-vpn", properties={
            "gatewayType": "Vpn", "vpnType": "RouteBased", "sku": {"name": "VpnGw1"}, "activeActive": False,
            "enableBgp": False}),
        resource(HUB_RG, "Microsoft.Network/connections", "to-office", properties={
            "connectionType": "IPsec", "connectionStatus": "NotConnected", "virtualNetworkGateway1": {"id": VPN_ID},
            "localNetworkGateway2": {"id": rid(HUB_RG, "Microsoft.Network/localNetworkGateways", "office")},
            "ingressBytesTransferred": 0, "egressBytesTransferred": 0}),
    ]


def _cache():
    return resource(RG, "Microsoft.Cache/redis", "demo-shop-cache", properties={
        "provisioningState": "Succeeded", "redisVersion": "6.0", "sku": {"name": "Standard", "family": "C", "capacity": 1},
        "hostName": "demo-shop-cache.redis.cache.windows.net", "enableNonSslPort": False, "publicNetworkAccess": "Enabled",
        "replicasPerPrimary": 1, "redisConfiguration": {"maxclients": "1000", "maxmemory-policy": "noeviction"}})


RESOURCES = _storage() + [_cache(), _vnet()] + _routing() + _edges()
# The NSG in front of the storage account's private endpoint changed two hours ago (its Network tab, Changes).
CHANGES = [{"id": f"{NSG_ID}/providers/Microsoft.Resources/changes/demo-nsg-change", "subscriptionId": SUBSCRIPTION_ID,
            "properties": {"targetResourceId": NSG_ID, "changeType": "Update", "changeAttributes": {
                "timestamp": (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "changedBy": "deploy-pipeline", "clientType": "Azure Resource Manager"},
                "changes": {"properties.securityRules[0].properties.access": {"previousValue": "Allow", "newValue": "Deny"}}}}]


def _zone_groups():
    return {"value": [{"name": "default", "properties": {"privateDnsZoneConfigs": [
        {"name": kind, "properties": {"privateDnsZoneId": zone, "recordSets": [
            {"recordType": "A", "recordSetName": "demoshopst", "fqdn": f"demoshopst.privatelink.{kind}.core.windows.net",
             "ipAddresses": [ENDPOINT_IPS[kind]]}]}} for kind, zone in ZONES.items()]}}]}


def _record(kind):
    return {"name": "demoshopst", "properties": {"aRecords": [{"ipv4Address": ZONE_ANSWERS[kind]}]}}


def _metrics(resource_id, query, backends):
    """Half an hour of 5-minute points: the degraded node's probe fails, NAT drops connections, the firewall's SNAT
    ports run high."""
    name, wanted = query.get("metricnames"), resource_id.lower()
    series = {}
    if wanted == LB_ID.lower() and name == "DipAvailability":
        series = {ip: [100] * 5 + [0 if down else 100] for ip, down in backends}
    elif wanted == LB_ID.lower() and name == "VipAvailability":
        series = {"": [100] * 6}
    elif wanted == NAT_ID.lower() and name == "SNATConnectionCount":
        series = {"Failed": [0, 0, 4, 9, 12, 7]}
    elif wanted == STORAGE_ID.lower() and name == "Availability":
        series = {"": [100, 100, 99.1, 97.4, 100, 100]}
    elif wanted == CACHE_ID.lower():
        series = {"0": {"serverLoad": [31, 35, 42, 58, 64, 61], "usedmemorypercentage": [79, 81, 83, 85, 86, 87],
                        "connectedclients": [212, 230, 241, 238, 226, 219]}.get(name, [])}
        series = {"expiredkeys": {"": [5130]}, "evictedkeys": {"": [0]}, "errors": {"Failover": [1]}}.get(name, series)
    elif wanted == FIREWALL_ID.lower():
        series = {"": {"FirewallHealth": [100] * 6, "SNATPortUtilization": [61, 70, 78, 86, 84, 80]}.get(name, [])}
    return metric_payload(name, query, series)


def arm_get(lowered, query, backends):
    """The network's GET answers, or None; `backends` is [(node IP, whether its host is degraded)]."""
    if lowered == f"{PE_ID.lower()}/privatednszonegroups":
        return _zone_groups()
    for kind, zone in ZONES.items():
        if lowered == f"{zone.lower()}/a/demoshopst":
            return _record(kind)
        if lowered == f"{zone.lower()}/a":
            return {"value": [_record(kind)]}
    if lowered == f"{SQL_ID.lower()}/firewallrules":
        return {"value": [{"name": "office", "properties": {"startIpAddress": "203.0.113.50", "endIpAddress": "203.0.113.50"}},
                          {"name": "AllowAllWindowsAzureIps", "properties": {"startIpAddress": "0.0.0.0", "endIpAddress": "0.0.0.0"}}]}
    if lowered.endswith("/providers/microsoft.insights/metrics"):
        return _metrics(lowered[:-len("/providers/microsoft.insights/metrics")], query, backends)
    return _storage_reads(lowered) or {f"{CACHE_ID.lower()}/patchschedules/default": {"properties": {"scheduleEntries": []}},
                                       f"{CACHE_ID.lower()}/linkedservers": {"value": []}}.get(lowered)


def _storage_reads(lowered):
    """The storage account's Details: soft delete off for blobs, a rule deleting old logs, the secondary 25 minutes
    behind (Azure aims for 15)."""
    behind = (datetime.now(timezone.utc) - timedelta(minutes=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {STORAGE_ID.lower(): {"properties": {"geoReplicationStats": {"status": "Live", "lastSyncTime": behind,
                                                                        "canFailover": True}}},
            f"{STORAGE_ID.lower()}/blobservices/default": {"properties": {
                "deleteRetentionPolicy": {"enabled": False}, "containerDeleteRetentionPolicy": {"enabled": True, "days": 7},
                "isVersioningEnabled": False, "restorePolicy": {"enabled": False}}},
            f"{STORAGE_ID.lower()}/fileservices/default": {"properties": {"shareDeleteRetentionPolicy": {"enabled": True,
                                                                                                         "days": 7}}},
            f"{STORAGE_ID.lower()}/managementpolicies/default": {"properties": {"policy": {"rules": [
                {"name": "expire-logs", "enabled": True, "definition": {"filters": {"prefixMatch": ["logs/"]}, "actions": {
                    "baseBlob": {"tierToCool": {"daysAfterModificationGreaterThan": 7},
                                 "delete": {"daysAfterModificationGreaterThan": 30}}}}}]}}}}.get(lowered)
