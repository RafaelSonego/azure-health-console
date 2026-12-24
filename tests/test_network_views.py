"""The Network tab for what sits in a virtual network: the network read around it (interfaces, NSGs, load balancers,
subnets) and each type's own settings, red where two values that must agree don't."""
from healthconsole.core.explore import network_path
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import FakeClient, metric_answer, rid

VNET = rid("net", "Microsoft.Network/virtualNetworks", "spoke")
APPS, NODES = f"{VNET}/subnets/apps", f"{VNET}/subnets/nodes"
TABLE = rid("net", "Microsoft.Network/routeTables", "to-firewall")
NSG = rid("app", "Microsoft.Network/networkSecurityGroups", "vm-nsg")
NIC, PIP = rid("app", "Microsoft.Network/networkInterfaces", "vm1-nic"), rid("app", "Microsoft.Network/publicIPAddresses", "vm1-ip")
LB = rid("app", "Microsoft.Network/loadBalancers", "web-lb")
POOL = f"{LB}/backendAddressPools/web"
VM = rid("app", "Microsoft.Compute/virtualMachines", "vm1")
VMSS = rid("app", "Microsoft.Compute/virtualMachineScaleSets", "web")
AKS = rid("app", "Microsoft.ContainerService/managedClusters", "shop")
ZONE = rid("dns", "Microsoft.Network/privateDnsZones", "abc.privatelink.canadacentral.azmk8s.io")


def row(resource_id, kind, properties, **extra):
    return {"id": resource_id, "name": resource_id.rsplit("/", 1)[-1], "type": kind, "properties": properties, **extra}


def network(default_route=None, nat=None):
    routes = [{"name": "default", "properties": {"addressPrefix": "0.0.0.0/0", **default_route}}] if default_route else []
    nodes = {"addressPrefix": "10.2.0.0/22", "routeTable": {"id": TABLE}, **({"natGateway": {"id": nat}} if nat else {})}
    return [
        row(VNET, "microsoft.network/virtualnetworks", {"subnets": [
            {"id": APPS, "name": "apps", "properties": {"addressPrefix": "10.2.8.0/24", "routeTable": {"id": TABLE}}},
            {"id": NODES, "name": "nodes", "properties": nodes}]}),
        row(TABLE, "microsoft.network/routetables", {"routes": routes}),
    ]


def vm_world():
    return [
        row(VM, "microsoft.compute/virtualmachines", {"networkProfile": {"networkInterfaces": [{"id": NIC}]}}),
        row(NIC, "microsoft.network/networkinterfaces", {
            "virtualMachine": {"id": VM}, "networkSecurityGroup": {"id": NSG}, "enableAcceleratedNetworking": True,
            "ipConfigurations": [{"name": "ipconfig1", "properties": {
                "privateIPAddress": "10.2.8.4", "subnet": {"id": APPS}, "publicIPAddress": {"id": PIP},
                "loadBalancerBackendAddressPools": [{"id": POOL}]}}]}),
        row(PIP, "microsoft.network/publicipaddresses", {"ipAddress": "20.1.2.3"}),
        row(NSG, "microsoft.network/networksecuritygroups", {"securityRules": [
            {"name": "deny-rdp", "properties": {"priority": 100, "direction": "Inbound", "access": "Deny", "protocol": "Tcp",
                                                "sourceAddressPrefix": "*", "destinationAddressPrefix": "*",
                                                "destinationPortRange": "3389"}}]}),
        row(LB, "microsoft.network/loadbalancers", {
            "frontendIPConfigurations": [{"id": f"{LB}/frontendIPConfigurations/front", "name": "front",
                                          "properties": {"privateIPAddress": "10.2.8.100"}}],
            "probes": [{"id": f"{LB}/probes/http", "properties": {"protocol": "Http", "port": 80, "requestPath": "/health"}}],
            "loadBalancingRules": [{"name": "http", "properties": {
                "frontendIPConfiguration": {"id": f"{LB}/frontendIPConfigurations/front"}, "frontendPort": 80,
                "backendPort": 8080, "probe": {"id": f"{LB}/probes/http"}}}]}, sku={"name": "Standard"}),
        *network(),
    ]


def probes(answers):
    return {"Microsoft.Insights/metrics": metric_answer({"DipAvailability": answers})}


def section(out, kind):
    return next(s for s in out["sections"] if s["kind"] == kind)


def facts(out):
    return {f["label"]: f for f in out["facts"]}


def test_a_vm_shows_its_interface_the_nsg_on_it_and_the_subnet_behind_it():
    fake = FakeClient(vm_world(), gets=probes({"10.2.8.4": [100, 100]}))
    out = network_path.network_path(fake, VM)
    nic = section(out, "nics")["rows"][0]["cells"]
    assert nic == ["vm1-nic", "10.2.8.4", "20.1.2.3", "apps", "vm-nsg", "on", "web-lb / web"]
    nsg = section(out, "nsg")
    assert "on the network interface" in nsg["title"] and nsg["rows"][0]["status"] == WARNING
    assert [s["name"] for s in out["subnets"]] == ["apps"] and out["firewall"] is None
    assert len(fake.queries) <= 6  # three hops, the address owners, changes


def test_a_backend_failing_its_health_probe_is_red_and_one_that_answers_is_green():
    answers = probes({"10.2.8.4": [100, 0], "10.2.8.5": [100, 50], "10.2.8.10": [100, 100]})
    out = network_path.network_path(FakeClient(vm_world(), gets=answers), LB)
    health = {r["cells"][0]: r for r in section(out, "lb-health")["rows"]}
    assert health["10.2.8.4"]["status"] == CRITICAL and health["10.2.8.4"]["cells"][1] == "0%"  # the latest value counts
    assert health["10.2.8.5"]["status"] == WARNING and health["10.2.8.10"]["status"] == HEALTHY
    assert list(health) == ["10.2.8.4", "10.2.8.5", "10.2.8.10"]  # in address order, not as text
    assert section(out, "lb-rules")["rows"][0]["cells"] == ["http", "10.2.8.100:80", "8080", "Http 80 /health"]
    assert {"names": [], "address": "10.2.8.100", "expect": "10.2.8.100", "port": 80, "unix": ["nc -vz 10.2.8.100 80"],
            "windows": ["Test-NetConnection 10.2.8.100 -Port 80"]} in out["commands"]


def test_a_vm_sees_the_probe_for_its_own_address_and_how_many_other_backends_there_are():
    out = network_path.network_path(FakeClient(vm_world(), gets=probes({"10.2.8.4": [0], "10.2.8.5": [100]})), VM)
    health = section(out, "lb-health")
    assert [r["cells"][0] for r in health["rows"]] == ["10.2.8.4"] and "1 other backend" in health["note"]


def test_a_basic_load_balancer_without_probe_data_says_so():
    out = network_path.network_path(FakeClient(vm_world()), VM)
    assert section(out, "lb-health")["rows"] == [] and "Basic" in section(out, "lb-health")["note"]


def test_a_scale_set_shows_what_every_instance_gets_and_each_instance_address():
    vmss = row(VMSS, "microsoft.compute/virtualmachinescalesets", {"orchestrationMode": "Uniform", "virtualMachineProfile": {
        "networkProfile": {"networkInterfaceConfigurations": [{"name": "nic", "properties": {
            "enableAcceleratedNetworking": False, "networkSecurityGroup": {"id": NSG},
            "ipConfigurations": [{"name": "ip", "properties": {"subnet": {"id": APPS},
                                                               "loadBalancerBackendAddressPools": [{"id": POOL}]}}]}}]}}})
    nics = {"value": [{"properties": {"virtualMachine": {"id": f"{VMSS}/virtualMachines/{i}"},
                                      "ipConfigurations": [{"properties": {"privateIPAddress": f"10.2.8.{10 + i}"}}]}}
                      for i in (10, 2)]}
    out = network_path.network_path(FakeClient([vmss, *vm_world()[3:]], gets={
        "/networkInterfaces": nics, **probes({})}), VMSS)
    assert section(out, "vmss-nics")["rows"][0]["cells"] == ["nic", "apps", "vm-nsg", "off", "no", "web-lb / web"]
    assert [r["cells"] for r in section(out, "vmss-ips")["rows"]] == [["2", "10.2.8.12"], ["10", "10.2.8.20"]]
    assert section(out, "lb-health")["note"].startswith("No probe data")
    assert "on the network interface" in section(out, "nsg")["title"] and out["subnets"][0]["name"] == "apps"


def cluster(outbound, **network_profile):
    return row(AKS, "microsoft.containerservice/managedclusters", {
        "fqdn": "shop-abc.hcp.canadacentral.azmk8s.io", "privateFQDN": "shop-abc.abc.privatelink.canadacentral.azmk8s.io",
        "agentPoolProfiles": [{"name": "system", "vnetSubnetID": NODES, "maxPods": 30, "count": 3}],
        "networkProfile": {"networkPlugin": "azure", "networkPluginMode": "overlay", "outboundType": outbound, **network_profile},
        "apiServerAccessProfile": {"enablePrivateCluster": True, "privateDNSZone": ZONE}})


def aks(outbound, default_route=None, nat=None):
    return network_path.network_path(FakeClient([cluster(outbound), *network(default_route, nat)]), AKS)


def test_aks_outbound_through_a_route_table_with_no_default_route_is_red():
    assert facts(aks("userDefinedRouting"))["Default route · nodes"]["status"] == CRITICAL
    fine = aks("userDefinedRouting", {"nextHopType": "VirtualAppliance", "nextHopIpAddress": "10.0.0.4"})
    assert "Default route · nodes" not in facts(fine)
    assert facts(fine)["Outbound traffic"]["value"].startswith("Through the node subnet's route table")


def test_aks_outbound_through_the_load_balancer_with_a_default_route_to_an_appliance_is_a_warning():
    out = aks("loadBalancer", {"nextHopType": "VirtualAppliance", "nextHopIpAddress": "10.0.0.4"})
    assert facts(out)["Default route · nodes"]["status"] == WARNING
    assert "Default route · nodes" not in facts(aks("loadBalancer", {"nextHopType": "Internet"}))


def test_aks_outbound_through_a_nat_gateway_the_node_subnet_lacks_is_red():
    assert facts(aks("userAssignedNATGateway"))["NAT gateway · nodes"]["status"] == CRITICAL
    nat = rid("net", "Microsoft.Network/natGateways", "egress")
    assert "NAT gateway · nodes" not in facts(aks("userAssignedNATGateway", nat=nat))


def test_aks_shows_api_server_access_its_pools_its_private_zone_and_a_check_for_the_api_server():
    out = aks("loadBalancer")
    assert facts(out)["API server access"]["value"].startswith("Private")
    assert section(out, "aks-pools")["rows"][0]["cells"] == ["system", "nodes", "–", "30", "3"]
    assert [z["name"] for z in out["zones"]] == ["abc.privatelink.canadacentral.azmk8s.io"]
    assert out["commands"][0]["names"] == ["shop-abc.abc.privatelink.canadacentral.azmk8s.io"]


def web(route_all, default_route=True, routing=None):
    app = row(rid("app", "Microsoft.Web/sites", "shop"), "microsoft.web/sites", {  # as Resource Graph returns it
        "defaultHostName": "shop.azurewebsites.net", "virtualNetworkSubnetId": APPS,
        "outboundVnetRouting": routing or {"allTraffic": False, "applicationTraffic": route_all, "imagePullTraffic": True}})
    world = network({"nextHopType": "VirtualAppliance", "nextHopIpAddress": "10.0.0.4"} if default_route else None)
    return network_path.network_path(FakeClient([app, *world]), app["id"])


def test_an_app_whose_internet_calls_skip_the_subnets_firewall_route_is_a_warning():
    assert facts(web(False))["Outbound internet traffic"]["status"] == WARNING
    assert facts(web(True))["Outbound internet traffic"]["status"] is None
    assert facts(web(False, default_route=False))["Outbound internet traffic"]["status"] is None
    off = facts(web(False, default_route=False))["Outbound internet traffic"]
    assert off["value"] == "off" and off["note"].startswith("Only private and service endpoint traffic")
    assert facts(web(False))["Outbound internet traffic"]["note"].endswith("turn on Outbound internet traffic.")
    assert facts(web(True))["Outbound internet traffic"] == {**facts(web(True))["Outbound internet traffic"], "value": "on", "note": ""}
    assert facts(web(False, routing={"allTraffic": True}))["Outbound internet traffic"]["status"] is None
    assert web(True)["commands"][0]["unix"] == ["nslookup shop.azurewebsites.net", "nc -vz shop.azurewebsites.net 443"]


def test_an_internal_container_apps_environment_without_a_zone_for_its_domain_is_a_warning():
    env = row(rid("app", "Microsoft.App/managedEnvironments", "env"), "microsoft.app/managedenvironments", {
        "vnetConfiguration": {"internal": True, "infrastructureSubnetId": APPS}, "staticIp": "10.2.8.200",
        "defaultDomain": "happy-sea.canadacentral.azurecontainerapps.io"})
    lonely = network_path.network_path(FakeClient([env, *network()]), env["id"])
    assert facts(lonely)["Private DNS zone for the domain"]["status"] == WARNING
    zone = rid("dns", "Microsoft.Network/privateDnsZones", "happy-sea.canadacentral.azurecontainerapps.io")
    fake = FakeClient([env, *network()], query_handlers=[("privatednszones' | where name", lambda kql: [{"id": zone}])])
    found = network_path.network_path(fake, env["id"])
    assert "Private DNS zone for the domain" not in facts(found) and found["zones"][0]["id"] == zone.lower()


def test_a_stopped_app_gateway_is_red_and_each_listener_gets_a_check():
    gateway_id = rid("app", "Microsoft.Network/applicationGateways", "agw")
    front, port = f"{gateway_id}/frontendIPConfigurations/private", f"{gateway_id}/frontendPorts/https"
    gateway = row(gateway_id, "microsoft.network/applicationgateways", {
        "operationalState": "Stopped", "sku": {"tier": "WAF_v2"},
        "gatewayIPConfigurations": [{"properties": {"subnet": {"id": APPS}}}],
        "frontendIPConfigurations": [{"id": front, "properties": {"privateIPAddress": "10.2.8.50"}}],
        "frontendPorts": [{"id": port, "properties": {"port": 443}}],
        "httpListeners": [{"name": "shop", "properties": {"frontendIPConfiguration": {"id": front}, "frontendPort": {"id": port},
                                                          "protocol": "Https", "hostNames": ["shop.contoso.example"]}}],
        "backendAddressPools": [{"name": "web", "properties": {"backendAddresses": [{"fqdn": "shop.azurewebsites.net"}]}}]})
    out = network_path.network_path(FakeClient([gateway, *network()]), gateway_id)
    assert facts(out)["State"]["status"] == CRITICAL
    assert section(out, "agw-listeners")["rows"][0]["cells"] == ["shop", "10.2.8.50:443", "Https", "shop.contoso.example"]
    assert out["commands"][0]["names"] == ["shop.contoso.example"] and out["commands"][0]["expect"] == "10.2.8.50"
    assert section(out, "agw-backends")["rows"][0]["cells"] == ["web", "shop.azurewebsites.net"]


def test_databases_in_a_network_get_their_own_port():
    server = row(rid("db", "Microsoft.DBforPostgreSQL/flexibleServers", "pg"), "microsoft.dbforpostgresql/flexibleservers", {
        "fullyQualifiedDomainName": "pg.postgres.database.azure.com",
        "network": {"delegatedSubnetResourceId": APPS, "privateDnsZoneArmResourceId": ZONE}})
    out = network_path.network_path(FakeClient([server, *network()]), server["id"])
    assert out["commands"][0]["port"] == 5432 and facts(out)["Network"]["value"] == "Private, in subnet apps"
    instance = row(rid("db", "Microsoft.Sql/managedInstances", "mi"), "microsoft.sql/managedinstances", {
        "fullyQualifiedDomainName": "mi.abc123.database.windows.net", "subnetId": APPS, "publicDataEndpointEnabled": True})
    ports = {c["names"][0]: c["port"] for c in network_path.network_path(FakeClient([instance, *network()]), instance["id"])["commands"]}
    assert ports == {"mi.abc123.database.windows.net": 1433, "mi.public.abc123.database.windows.net": 3342}


PLAN = rid("app", "Microsoft.Web/serverFarms", "shop-plan")
SQL = rid("data", "Microsoft.Sql/servers", "shop-sql")


def app(name, **properties):
    return row(rid("app", "Microsoft.Web/sites", name), "microsoft.web/sites", {"serverFarmId": PLAN, **properties})


FIREWALL = rid("hub", "Microsoft.Network/azureFirewalls", "hub-fw")
NAT = rid("net", "Microsoft.Network/natGateways", "spoke-egress")
TO_FIREWALL = {"nextHopType": "VirtualAppliance", "nextHopIpAddress": "10.0.0.4"}
ROUTE_ALL = {"outboundVnetRouting": {"applicationTraffic": True}}


def egress_world():
    """A firewall at the route's next hop and a NAT gateway, each with its public IP."""
    fw_ip, nat_ip = (rid("hub", "Microsoft.Network/publicIPAddresses", n) for n in ("fw-ip", "nat-ip"))
    return [row(FIREWALL, "microsoft.network/azurefirewalls", {"ipConfigurations": [{"properties": {
                "privateIPAddress": "10.0.0.4", "publicIPAddress": {"id": fw_ip}}}]}),
            row(fw_ip, "microsoft.network/publicipaddresses", {"ipAddress": "20.9.9.9"}),
            row(NAT, "microsoft.network/natgateways", {"publicIpAddresses": [{"id": nat_ip}]}),
            row(nat_ip, "microsoft.network/publicipaddresses", {"ipAddress": "20.8.8.8"})]


def plan_tab(*apps, default_route=TO_FIREWALL, nat=None, more=()):
    world = [row(PLAN, "microsoft.web/serverfarms", {}), *network(default_route=default_route, nat=nat), *egress_world(),
             *more]  # a row in `more` replaces the one with its ID
    on_plan = lambda kql: list(apps) if PLAN.lower() in kql and "microsoft.web/sites" in kql else []  # noqa: E731
    return network_path.network_path(FakeClient(world, query_handlers=[("serverFarmId", on_plan)]), PLAN)


def test_a_plan_shows_the_outbound_its_apps_share_and_each_app_with_its_route():
    out = plan_tab(app("web", virtualNetworkSubnetId=APPS, outboundIpAddresses="20.1.1.9,20.1.1.10",
                       possibleOutboundIpAddresses="20.1.1.9,20.1.1.10,20.1.1.11"),
                   app("jobs", outboundIpAddresses="20.1.1.10", publicNetworkAccess="Disabled",
                       privateEndpointConnections=[{"id": "pe"}]))
    facts = {f["label"]: f["value"] for f in out["facts"]}
    assert facts["Apps on it"] == "2" and facts["Outbound addresses"] == "20.1.1.9, 20.1.1.10"
    assert facts["More addresses it can move to"] == "20.1.1.11" and facts["Virtual network integration"] == "apps"
    more = next(f for f in out["facts"] if f["label"] == "More addresses it can move to")
    assert more["note"].startswith("After a scale up or down")  # an app uses the plan's addresses
    apps = {r["cells"][0]: r for r in section(out, "plan-apps")["rows"]}
    assert apps["web"]["cells"][1:3] == ["apps", "off"] and apps["web"]["status"] == WARNING
    assert section(out, "plan-apps")["columns"][1:] == ["Outbound through", "Outbound internet traffic", "Public access",
                                                        "Private endpoints"]  # both call out from the plan's addresses
    assert apps["jobs"]["cells"][1:] == ["App Service's addresses", "–", "off", "1"]
    integration = next(f for f in out["facts"] if f["label"] == "Virtual network integration")
    assert integration["note"].startswith("Each plan instance")  # jobs has none: not every app uses it
    assert apps["jobs"]["status"] is None
    assert apps["web"]["open"] == {"id": apps["web"]["open"]["id"], "tab": "network"} and "/sites/web" in apps["web"]["open"]["id"]
    assert [s["name"] for s in out["subnets"]] == ["apps"]  # walked from the apps' subnet: its routes show


def test_a_plan_says_where_each_apps_internet_calls_really_leave():
    out = plan_tab(app("web", virtualNetworkSubnetId=APPS, outboundIpAddresses="20.1.1.9", **ROUTE_ALL),
                   app("api", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9", **ROUTE_ALL),
                   app("jobs", outboundIpAddresses="20.1.1.9"), nat=NAT)
    apps = {r["cells"][0]: r["cells"][3] for r in section(out, "plan-apps")["rows"]}
    assert apps == {"web": "hub-fw", "api": "hub-fw", "jobs": "App Service's addresses"}  # the route beats the NAT gateway
    ways = [r["cells"] for r in section(out, "plan-egress")["rows"]]
    assert ways == [["hub-fw", "20.9.9.9", "2 of 3"], ["App Service's addresses", "20.1.1.9", "1 of 3"]]
    note = next(f for f in out["facts"] if f["label"] == "Outbound addresses")["note"]
    assert note.startswith("1 of 3 apps call the internet from these")


def test_without_a_default_route_calls_leave_through_the_nat_gateway_only_when_routing_all_traffic():
    out = plan_tab(app("api", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9", **ROUTE_ALL),
                   app("old", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9"),
                   app("web", virtualNetworkSubnetId=APPS, outboundIpAddresses="20.1.1.9", **ROUTE_ALL),
                   default_route=None, nat=NAT)
    apps = {r["cells"][0]: r["cells"][3] for r in section(out, "plan-apps")["rows"]}
    assert apps == {"api": "NAT gateway spoke-egress", "old": "App Service's addresses",
                    "web": "App Service's addresses"}  # no route and no NAT: App Service's own
    assert ["NAT gateway spoke-egress", "20.8.8.8", "1 of 3"] in [r["cells"] for r in section(out, "plan-egress")["rows"]]


def test_a_route_to_the_gateway_or_nowhere_and_an_unheld_hop_are_said_plainly():
    gateway = plan_tab(app("web", virtualNetworkSubnetId=APPS, **ROUTE_ALL), default_route={"nextHopType": "VirtualNetworkGateway"})
    assert section(gateway, "plan-egress")["rows"][0]["cells"][:2] == ["your own network, through the gateway", "–"]
    dropped = section(plan_tab(app("web", virtualNetworkSubnetId=APPS, **ROUTE_ALL), default_route={"nextHopType": "None"}),
                      "plan-egress")["rows"][0]
    assert dropped["cells"][0] == "nowhere" and dropped["status"] == WARNING
    gone = plan_tab(app("web", virtualNetworkSubnetId=APPS, **ROUTE_ALL),
                    default_route={"nextHopType": "VirtualAppliance", "nextHopIpAddress": "10.0.0.99"})
    assert section(gone, "plan-egress")["rows"][0]["cells"][:2] == ["the appliance at 10.0.0.99", "–"]


def test_an_app_says_where_its_internet_calls_come_from():
    web = app("web", virtualNetworkSubnetId=APPS, **ROUTE_ALL)
    out = network_path.network_path(FakeClient([web, *network(default_route=TO_FIREWALL), *egress_world()]), web["id"])
    assert facts(out)["Internet calls come from"]["value"] == "hub-fw" and facts(out)["Its public addresses"]["value"] == "20.9.9.9"


HUB = rid("hub", "Microsoft.Network/virtualHubs", "core-hub")
HUB_FW = rid("hub", "Microsoft.Network/azureFirewalls", "core-hub-fw")
HUB_VNET = ("/subscriptions/99999999-0000-0000-0000-000000000000/resourceGroups/RG_Core-Hub_0a1b2c3d-0000-4000-8000-"
            "00000000abcd/providers/Microsoft.Network/virtualNetworks/HV_core-hub_0a1b2c3d")


def hub_tab(*apps, internet_security=True, intent=None, table_route=True, hub=None, readable=True, more=()):
    """A plan whose network is a Virtual WAN spoke (its hub's group named as Azure does): no route table route, a NAT
    gateway, and the hub's firewall."""
    world = [row(PLAN, "microsoft.web/serverfarms", {}), *network(nat=NAT), *egress_world(), *more,
             row(HUB, "microsoft.network/virtualhubs", hub or {}),
             row(HUB_FW, "microsoft.network/azurefirewalls", {"hubIPAddresses": {"publicIPs": {"addresses": [
                 {"address": "20.7.7.2"}, {"address": "20.7.7.1"}]}}})]
    world[1]["properties"]["virtualNetworkPeerings"] = [{"properties": {"remoteVirtualNetwork": {"id": HUB_VNET}}}]
    table = f"{HUB}/hubRouteTables/defaultRouteTable"
    gets = {"hubVirtualNetworkConnections": {"value": [{"properties": {
                "remoteVirtualNetwork": {"id": VNET}, "enableInternetSecurity": internet_security,
                "routingConfiguration": {"associatedRouteTable": {"id": table}}}}]},
            "routingIntent": {"value": [{"properties": {"routingPolicies": [
                {"destinations": ["PrivateTraffic"], "nextHop": HUB}, {"destinations": ["Internet"], "nextHop": intent}]}}]
                if intent else []},
            "hubroutetables": {"properties": {"routes": [{"destinations": ["10.0.0.0/8"], "nextHop": HUB}] + (
                [{"destinations": ["0.0.0.0/0"], "nextHop": HUB_FW}] if table_route else [])}}}
    hubs = lambda kql: [world[-2]] if "core-hub" in kql and readable else []  # noqa: E731
    on_plan = lambda kql: list(apps) if PLAN.lower() in kql and "microsoft.web/sites" in kql else []  # noqa: E731
    return network_path.network_path(FakeClient(world, gets, query_handlers=[
        ("serverFarmId", on_plan), ("virtualhubs", hubs)]), PLAN)


def test_a_virtual_wan_hubs_default_route_beats_the_nat_gateway_for_apps_routing_all_traffic():
    apps = (app("api", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9", **ROUTE_ALL),
            app("old", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9"))
    every = hub_tab(app("api", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9",
                        possibleOutboundIpAddresses="20.1.1.9,20.1.1.12", **ROUTE_ALL))
    assert facts(every)["Outbound addresses"]["note"].startswith("No app on it calls the internet from these")
    assert facts(every)["More addresses it can move to"]["note"].startswith("Not used now")
    ways = [r["cells"] for r in section(hub_tab(*apps), "plan-egress")["rows"]]
    assert ways == [["core-hub-fw, in the Virtual WAN hub", "20.7.7.1, 20.7.7.2", "1 of 2"],
                    ["App Service's addresses", "20.1.1.9", "1 of 2"]]
    by_intent = section(hub_tab(*apps, intent=FIREWALL, table_route=False), "plan-egress")["rows"]
    assert by_intent[0]["cells"][:2] == ["hub-fw, in the Virtual WAN hub", "20.9.9.9"]  # routing intent over tables
    kept = {r["cells"][0] for r in section(hub_tab(*apps, internet_security=False), "plan-egress")["rows"]}
    assert kept == {"NAT gateway spoke-egress", "App Service's addresses"}  # the connection doesn't take the route
    assert {r["cells"][0] for r in section(hub_tab(*apps, table_route=False), "plan-egress")["rows"]} == kept
    closed = row(TABLE, "microsoft.network/routetables", {"routes": [], "disableBgpRoutePropagation": True})
    assert {r["cells"][0] for r in section(hub_tab(*apps, more=[closed]), "plan-egress")["rows"]} == kept  # learns nothing


def test_a_plan_with_no_apps_says_so():
    out = plan_tab()
    assert section(out, "plan-apps")["note"] == "No app runs on this plan." and out["subnets"] == []
    assert {f["label"]: f["value"] for f in out["facts"]}["Virtual network integration"] == "No app uses one"


def test_a_database_shows_its_servers_network_said_first():
    server = row(SQL, "microsoft.sql/servers", {"publicNetworkAccess": "Enabled"})
    database = row(f"{SQL}/databases/orders", "microsoft.sql/servers/databases", {"status": "Online"})
    assert network_path.shows_network(database)  # a child: its parent's network
    out = network_path.network_path(FakeClient([server, database]), database["id"])
    first = out["facts"][0]
    assert (first["label"], first["value"]) == ("Reached through", "its SQL Server shop-sql")
    assert out["firewall"] is not None  # the server's
    alone = network_path.network_path(FakeClient([row(SQL, "microsoft.sql/servers", {}), database]), database["id"])
    assert alone["facts"][0]["note"].startswith("It has no network settings of its own, and neither does it")
    assert alone["firewall"] is None and alone["sections"] == []


HUB_NET = rid("hub", "Microsoft.Network/virtualNetworks", "hub")
FW_SUBNET = f"{HUB_NET}/subnets/AzureFirewallSubnet"
FW_NAT, FW_TABLE = rid("hub", "Microsoft.Network/natGateways", "fw-egress"), rid("hub", "Microsoft.Network/routeTables", "fw-out")


def firewall_in_subnet(**subnet):
    """The route's firewall in its own subnet, with what that subnet has (a NAT gateway, a route table)."""
    nat_ip = rid("hub", "Microsoft.Network/publicIPAddresses", "fw-egress-ip")
    return [row(FIREWALL, "microsoft.network/azurefirewalls", {"ipConfigurations": [{"properties": {
                "privateIPAddress": "10.0.0.4", "subnet": {"id": FW_SUBNET},
                "publicIPAddress": {"id": rid("hub", "Microsoft.Network/publicIPAddresses", "fw-ip")}}}]}),
            row(HUB_NET, "microsoft.network/virtualnetworks", {"subnets": [
                {"id": FW_SUBNET, "name": "AzureFirewallSubnet", "properties": subnet}]}),
            row(FW_NAT, "microsoft.network/natgateways", {"publicIpAddresses": [{"id": nat_ip}]}),
            row(nat_ip, "microsoft.network/publicipaddresses", {"ipAddress": "20.6.6.6"}),
            row(FW_TABLE, "microsoft.network/routetables", {"routes": [{"properties": {
                "addressPrefix": "0.0.0.0/0", "nextHopType": "VirtualNetworkGateway"}}]})]


def test_a_firewall_behind_a_nat_gateway_sends_calls_from_the_nat_gateways_addresses():
    web = app("web", virtualNetworkSubnetId=APPS, **ROUTE_ALL)
    way = section(plan_tab(web, more=firewall_in_subnet(natGateway={"id": FW_NAT})), "plan-egress")["rows"][0]
    assert way["cells"][:2] == ["hub-fw, through NAT gateway fw-egress", "20.6.6.6"] and way["status"] is None
    plain = section(plan_tab(web, more=firewall_in_subnet()), "plan-egress")["rows"][0]
    assert plain["cells"][:2] == ["hub-fw", "20.9.9.9"]  # nothing on its subnet: its own public IP


def test_a_firewall_whose_subnet_sends_the_internet_elsewhere_says_your_own_network():
    web = app("web", virtualNetworkSubnetId=APPS, **ROUTE_ALL)
    way = section(plan_tab(web, more=firewall_in_subnet(routeTable={"id": FW_TABLE}, natGateway={"id": FW_NAT})),
                  "plan-egress")["rows"][0]
    assert way["cells"][:2] == ["hub-fw, then your own network", "–"] and "VirtualNetworkGateway" in way["note"]


def test_calls_a_gateways_routes_could_redirect_are_yellow_unless_the_subnet_takes_none():
    api = app("api", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9", **ROUTE_ALL)
    old = app("old", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9")
    peered = row(VNET, "microsoft.network/virtualnetworks", {**network(nat=NAT)[0]["properties"], "virtualNetworkPeerings": [
        {"properties": {"remoteVirtualNetwork": {"id": HUB_NET}, "useRemoteGateways": True}}]})
    ways = {r["cells"][0]: r for r in section(plan_tab(api, old, default_route=None, nat=NAT, more=[peered]),
                                              "plan-egress")["rows"]}
    assert ways["NAT gateway spoke-egress"]["status"] == WARNING and "gateway it uses" in ways["NAT gateway spoke-egress"]["note"]
    assert ways["App Service's addresses"]["status"] is None  # not sending all traffic: no route can catch it
    own = row(VNET, "microsoft.network/virtualnetworks", {"subnets": [*network(nat=NAT)[0]["properties"]["subnets"], {
        "id": f"{VNET}/subnets/GatewaySubnet", "name": "GatewaySubnet", "properties": {"ipConfigurations": [{"id": "gw"}]}}]})
    assert section(plan_tab(api, default_route=None, nat=NAT, more=[own]), "plan-egress")["rows"][0]["status"] == WARNING
    closed = row(TABLE, "microsoft.network/routetables", {"routes": [], "disableBgpRoutePropagation": True})
    assert section(plan_tab(api, default_route=None, nat=NAT, more=[peered, closed]), "plan-egress")["rows"][0]["status"] is None


def test_a_virtual_wan_hub_with_gateways_but_no_default_route_or_one_that_cant_be_read_is_yellow():
    api = app("api", virtualNetworkSubnetId=NODES, outboundIpAddresses="20.1.1.9", **ROUTE_ALL)
    learns = section(hub_tab(api, table_route=False, hub={"expressRouteGateway": {"id": "er"}}), "plan-egress")["rows"][0]
    assert learns["status"] == WARNING and "Virtual WAN hub's ExpressRoute gateway" in learns["note"]
    assert section(hub_tab(api, table_route=False), "plan-egress")["rows"][0]["status"] is None  # no gateway to learn from
    unread = section(hub_tab(api, readable=False), "plan-egress")["rows"][0]
    assert unread["cells"][0] == "NAT gateway spoke-egress" and unread["status"] == WARNING and "core-hub" in unread["note"]
    off = section(hub_tab(api, internet_security=False, hub={"expressRouteGateway": {"id": "er"}}), "plan-egress")
    assert off["rows"][0]["status"] is None  # the connection doesn't take the hub's default route


def test_settings_every_app_shares_are_said_once_not_on_every_row():
    same = [app(n, virtualNetworkSubnetId=APPS, **ROUTE_ALL) for n in ("a", "b")]
    out = plan_tab(*same)
    assert section(out, "plan-apps")["columns"] == ["App", "Public access", "Private endpoints"]
    assert facts(out)["Every app's outbound internet traffic"]["value"] == "on"
    assert facts(out)["Virtual network integration"]["note"].startswith("Every app on the plan uses it.")
    skipping = plan_tab(*(app(n, virtualNetworkSubnetId=APPS) for n in ("a", "b")))  # a route they all skip
    assert facts(skipping)["Every app's outbound internet traffic"]["status"] == WARNING
    assert all(r["status"] is None for r in section(skipping, "plan-apps")["rows"])  # said once, not per row
    assert len(section(plan_tab(same[0]), "plan-apps")["columns"]) == 6  # one app: nothing to say once
    mixed = plan_tab(same[0], app("c", virtualNetworkSubnetId=APPS))
    assert "Every app's outbound internet traffic" not in facts(mixed)
    assert section(mixed, "plan-apps")["columns"][1:3] == ["Outbound internet traffic", "Internet calls come from"]
