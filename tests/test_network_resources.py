"""The Network tab for network resources themselves: what each does and what it applies to, red where the data says
traffic breaks."""
from healthconsole.core.explore import network_path, network_reads
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import FakeClient, metric_answer, rid

VNET = rid("net", "Microsoft.Network/virtualNetworks", "spoke")
APPS = f"{VNET}/subnets/apps"
NSG = rid("net", "Microsoft.Network/networkSecurityGroups", "apps-nsg")
TABLE = rid("net", "Microsoft.Network/routeTables", "to-firewall")
NIC = rid("app", "Microsoft.Network/networkInterfaces", "vm1-nic")
VM = rid("app", "Microsoft.Compute/virtualMachines", "vm1")
FIREWALL = rid("hub", "Microsoft.Network/azureFirewalls", "hub-fw")


def row(resource_id, kind, properties, **extra):
    return {"id": resource_id, "name": resource_id.rsplit("/", 1)[-1], "type": kind, "properties": properties, **extra}


def section(out, kind):
    return next(s for s in out["sections"] if s["kind"] == kind)


def facts(out):
    return {f["label"]: f for f in out["facts"]}


def holders(*rows):
    """Answers the address-owner query with these rows, as Resource Graph would for the IPs they hold."""
    def answer(kql):
        return [r for r in rows if any(f'"{ip}"' in kql for ip in network_reads.private_ips(r["properties"]))]
    return [("tostring(properties) contains", answer)]


def test_a_vnet_lists_subnets_with_how_full_they_are_its_peerings_and_the_zones_it_resolves():
    vnet = row(VNET, "microsoft.network/virtualnetworks", {
        "addressSpace": {"addressPrefixes": ["10.2.0.0/16"]},
        "subnets": [{"id": APPS, "name": "apps", "properties": {"addressPrefix": "10.2.8.0/29", "networkSecurityGroup": {"id": NSG},
                                                                "ipConfigurations": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}},
                    {"id": f"{VNET}/subnets/spare", "name": "spare", "properties": {"addressPrefix": "10.2.9.0/24"}}],
        "virtualNetworkPeerings": [{"name": "to-hub", "properties": {"peeringState": "Connected", "peeringSyncLevel": "FullyInSync"}}]})
    link = {"id": rid("dns", "Microsoft.Network/privateDnsZones", "privatelink.blob.core.windows.net") + "/virtualNetworkLinks/spoke",
            "properties": {"virtualNetwork": {"id": VNET}, "registrationEnabled": False, "virtualNetworkLinkState": "Completed"}}
    fake = FakeClient([vnet, row(NSG, "microsoft.network/networksecuritygroups", {})],
                      query_handlers=[("virtualNetwork.id", lambda kql: [link] if VNET.lower() in kql else [])])
    out = network_path.network_path(fake, VNET)
    subnets = {r["cells"][0]: r for r in section(out, "vnet-subnets")["rows"]}
    assert subnets["apps"]["status"] == CRITICAL and subnets["apps"]["cells"][2:4] == ["3 of 3 (100.0%)", "apps-nsg"]
    assert subnets["spare"]["status"] == HEALTHY and subnets["spare"]["cells"][3] == "none"
    assert section(out, "peerings")["rows"][0]["status"] == HEALTHY
    assert section(out, "vnet-zones")["rows"][0]["cells"] == ["privatelink.blob.core.windows.net", "off", "Completed"]
    assert facts(out)["DNS servers"]["value"] == "Azure-provided" and out["subnets"] == []


def test_an_nsg_lists_its_rules_and_everything_it_applies_to():
    nsg = row(NSG, "microsoft.network/networksecuritygroups", {
        "subnets": [{"id": APPS}], "networkInterfaces": [{"id": NIC}],
        "securityRules": [{"name": "deny-all", "properties": {"priority": 4000, "direction": "Inbound", "access": "Deny"}}]})
    nic = row(NIC, "microsoft.network/networkinterfaces", {"virtualMachine": {"id": VM}})
    out = network_path.network_path(FakeClient([nsg, nic]), NSG)
    assert section(out, "nsg")["rows"][0]["status"] == WARNING
    assert [r["cells"][:2] for r in section(out, "applies")["rows"]] == [["apps", "subnet"], ["vm1-nic on vm1", "network interface"]]
    lonely = network_path.network_path(FakeClient([row(NSG, "microsoft.network/networksecuritygroups", {})]), NSG)
    assert "applies nowhere" in section(lonely, "applies")["note"]


def test_nsg_rules_come_inbound_then_outbound_each_by_priority_with_the_defaults_after():
    rule = lambda name, direction, priority: {"name": name, "properties": {  # noqa: E731
        "priority": priority, "direction": direction, "access": "Allow"}}
    nsg = row(NSG, "microsoft.network/networksecuritygroups", {"securityRules": [
        rule("out-b", "Outbound", 300), rule("in-b", "Inbound", 200), rule("out-a", "Outbound", 100), rule("in-a", "Inbound", 100)]})
    inbound, outbound = [s for s in network_path.network_path(FakeClient([nsg]), NSG)["sections"] if s["kind"] == "nsg"]
    assert (inbound["title"], [r["cells"][1] for r in inbound["rows"]]) == ("Inbound rules · apps-nsg", ["in-a", "in-b"])
    assert (outbound["title"], [r["cells"][1] for r in outbound["rows"]]) == ("Outbound rules · apps-nsg", ["out-a", "out-b"])
    assert "Direction" not in inbound["columns"] and "After these, Azure's defaults: allow from inside" in inbound["note"]
    only_in = row(NSG, "microsoft.network/networksecuritygroups", {"securityRules": [rule("in-a", "Inbound", 100)]})
    empty = [s for s in network_path.network_path(FakeClient([only_in]), NSG)["sections"] if s["kind"] == "nsg"][1]
    assert empty["rows"] == [] and empty["note"].startswith("No rules of its own: only Azure's defaults: allow to")


def test_a_route_to_an_appliance_nothing_holds_is_flagged_and_a_held_one_names_its_holder():
    table = row(TABLE, "microsoft.network/routetables", {"subnets": [{"id": APPS}], "routes": [
        {"name": "default", "properties": {"addressPrefix": "0.0.0.0/0", "nextHopType": "VirtualAppliance", "nextHopIpAddress": "10.0.0.4"}},
        {"name": "onprem", "properties": {"addressPrefix": "192.168.0.0/16", "nextHopType": "VirtualAppliance",
                                          "nextHopIpAddress": "10.0.0.9"}}]})
    firewall = row(FIREWALL, "microsoft.network/azurefirewalls", {"ipConfigurations": [{"properties": {"privateIPAddress": "10.0.0.4"}}]})
    out = network_path.network_path(FakeClient([table], query_handlers=holders(firewall)), TABLE)
    routes = {r["cells"][0]: r for r in section(out, "routes")["rows"]}
    assert routes["default"]["cells"][3] == "10.0.0.4 (hub-fw)" and routes["default"]["status"] is None
    assert routes["onprem"]["status"] == WARNING
    assert section(out, "applies")["rows"][0]["cells"][0] == "apps"


def test_a_privatelink_record_no_endpoint_holds_is_red():
    zone = rid("dns", "Microsoft.Network/privateDnsZones", "privatelink.blob.core.windows.net")
    records = {"value": [{"name": "shopst", "properties": {"aRecords": [{"ipv4Address": "10.1.2.5"}]}},
                         {"name": "oldst", "properties": {"aRecords": [{"ipv4Address": "10.1.2.9"}]}}]}
    nic = row(rid("app", "Microsoft.Network/networkInterfaces", "shopst-pe-nic"), "microsoft.network/networkinterfaces", {
        "privateEndpoint": {"id": rid("app", "Microsoft.Network/privateEndpoints", "shopst-pe")},
        "ipConfigurations": [{"properties": {"privateIPAddress": "10.1.2.5"}}]})
    fake = FakeClient([row(zone, "microsoft.network/privatednszones", {"numberOfRecordSets": 3})], gets={"/A": records},
                      query_handlers=holders(nic))
    out = network_path.network_path(fake, zone)
    found = {r["cells"][0]: r for r in section(out, "dns-records")["rows"]}
    assert found["shopst.privatelink.blob.core.windows.net"]["status"] == HEALTHY
    assert found["shopst.privatelink.blob.core.windows.net"]["cells"][2] == "shopst-pe-nic on shopst-pe"
    assert found["oldst.privatelink.blob.core.windows.net"]["status"] == CRITICAL
    assert out["zones"][0]["status"] == CRITICAL  # and it's linked to no network


def test_a_record_in_an_ordinary_zone_nothing_holds_is_not_red():
    zone = rid("dns", "Microsoft.Network/privateDnsZones", "corp.example")
    fake = FakeClient([row(zone, "microsoft.network/privatednszones", {})],
                      gets={"/A": {"value": [{"name": "app", "properties": {"aRecords": [{"ipv4Address": "192.168.1.5"}]}}]}})
    assert section(network_path.network_path(fake, zone), "dns-records")["rows"][0]["status"] is None


def test_owners_are_read_a_hundred_addresses_a_query():
    fake = FakeClient([])
    owners = network_reads.ip_owners(fake, [f"10.0.{i // 250}.{i % 250}" for i in range(150)] + ["not-an-ip"], [])
    assert len(fake.queries) == 2 and len(owners) == 150


def test_a_public_ip_attached_to_nothing_is_a_warning_and_a_failed_one_is_red():
    pip = rid("app", "Microsoft.Network/publicIPAddresses", "ingress")
    lonely = facts(network_path.network_path(FakeClient([row(pip, "microsoft.network/publicipaddresses", {
        "ipAddress": "20.1.2.3", "provisioningState": "Failed"})]), pip))
    assert lonely["Attached to"]["status"] == WARNING and lonely["State"]["status"] == CRITICAL
    attached = facts(network_path.network_path(FakeClient([row(pip, "microsoft.network/publicipaddresses", {
        "ipAddress": "20.1.2.3", "ipConfiguration": {"id": f"{NIC}/ipConfigurations/ipconfig1"}})]), pip))
    assert attached["Attached to"]["value"].startswith("vm1-nic") and attached["Attached to"]["status"] is None


def test_a_nat_gateway_dropping_connections_for_lack_of_ports_is_red():
    nat = rid("net", "Microsoft.Network/natGateways", "egress")
    gateway = row(nat, "microsoft.network/natgateways", {"subnets": [{"id": APPS}]})
    failing = metric_answer({"SNATConnectionCount": {"Failed": [0, 12, 3]}}, "total")
    out = facts(network_path.network_path(FakeClient([gateway], gets={"Microsoft.Insights/metrics": failing}), nat))
    assert out["Failed connections, last 30 minutes"]["value"] == "15" and out["Failed connections, last 30 minutes"]["status"] == CRITICAL
    quiet = metric_answer({"SNATConnectionCount": {"Failed": [0, 0]}}, "total")
    assert facts(network_path.network_path(FakeClient([gateway], gets={"Microsoft.Insights/metrics": quiet}), nat))[
        "Failed connections, last 30 minutes"]["status"] == HEALTHY


def test_a_degraded_firewall_or_one_close_to_running_out_of_ports_is_a_warning():
    firewall = row(FIREWALL, "microsoft.network/azurefirewalls", {"ipConfigurations": [{"properties": {"privateIPAddress": "10.0.0.4"}}]})
    answers = metric_answer({"FirewallHealth": {"": [100, 80]}, "SNATPortUtilization": {"": [40, 90]}})
    out = facts(network_path.network_path(FakeClient([firewall], gets={"Microsoft.Insights/metrics": answers}), FIREWALL))
    assert out["Health now"]["status"] == WARNING and out["SNAT ports in use, peak"]["status"] == WARNING
    assert out["Private address"]["value"] == "10.0.0.4"
    healthy = metric_answer({"FirewallHealth": {"": [100]}, "SNATPortUtilization": {"": [10]}})
    out = facts(network_path.network_path(FakeClient([firewall], gets={"Microsoft.Insights/metrics": healthy}), FIREWALL))
    assert out["Health now"]["status"] == HEALTHY and out["SNAT ports in use, peak"]["status"] == HEALTHY


def test_a_gateway_connection_with_no_tunnel_is_red_as_arm_reports_it_now():
    gateway_id = rid("hub", "Microsoft.Network/virtualNetworkGateways", "vpn")
    connection_id = rid("hub", "Microsoft.Network/connections", "to-office")
    listed = {"id": connection_id, "name": "to-office", "properties": {"connectionStatus": "Connected"}}
    now = {**listed, "properties": {"connectionStatus": "NotConnected", "connectionType": "IPsec",
                                    "localNetworkGateway2": {"id": rid("hub", "Microsoft.Network/localNetworkGateways", "office")}}}
    fake = FakeClient([row(gateway_id, "microsoft.network/virtualnetworkgateways", {"gatewayType": "Vpn"})],
                      gets={"connections/to-office": now}, query_handlers=[("microsoft.network/connections", lambda kql: [listed])])
    line = section(network_path.network_path(fake, gateway_id), "connections")["rows"][0]
    assert line["status"] == CRITICAL and line["cells"][:4] == ["to-office", "IPsec", "office", "NotConnected"]


def test_a_traffic_manager_endpoint_failing_its_check_is_red():
    profile_id = rid("app", "Microsoft.Network/trafficManagerProfiles", "shop")
    profile = row(profile_id, "microsoft.network/trafficmanagerprofiles", {
        "dnsConfig": {"relativeName": "shop", "fqdn": "shop.trafficmanager.net"}, "trafficRoutingMethod": "Priority",
        "monitorConfig": {"profileMonitorStatus": "Online", "protocol": "HTTPS", "port": 443, "path": "/health"},
        "endpoints": [{"name": "east", "properties": {"target": "shop-east.azurewebsites.net", "endpointStatus": "Enabled",
                                                      "endpointMonitorStatus": "Degraded"}},
                      {"name": "west", "properties": {"target": "shop-west.azurewebsites.net", "endpointStatus": "Enabled",
                                                      "endpointMonitorStatus": "Online"}}]})
    out = network_path.network_path(FakeClient([profile]), profile_id)
    assert [r["status"] for r in section(out, "tm-endpoints")["rows"]] == [CRITICAL, HEALTHY]
    assert facts(out)["Health check"]["value"] == "HTTPS 443 /health"
    assert out["commands"][0]["unix"] == ["nslookup shop.trafficmanager.net", "nc -vz shop.trafficmanager.net 443"]


def test_a_load_balancer_shows_its_pools_and_whether_its_frontend_answers():
    lb = rid("app", "Microsoft.Network/loadBalancers", "web-lb")
    balancer = row(lb, "microsoft.network/loadbalancers", {"backendAddressPools": [
        {"name": "web", "properties": {"backendIPConfigurations": [{"id": "a"}, {"id": "b"}]}}]}, sku={"name": "Standard"})
    answers = metric_answer({"VipAvailability": {"": [100, 0]}, "DipAvailability": {"10.2.8.4": [100]}})
    out = network_path.network_path(FakeClient([balancer], gets={"Microsoft.Insights/metrics": answers}), lb)
    assert section(out, "lb-pools")["rows"][0]["cells"] == ["web", "2"]
    assert facts(out)["Frontend answering (data path)"]["status"] == CRITICAL
    assert section(out, "lb-health")["rows"][0]["status"] == HEALTHY
