"""The Network tab: a resource's private endpoints, their DNS, subnets and firewall, side by side, with red where two
values that must agree don't."""
from healthconsole.core import exposure
from healthconsole.core.arm import AccessDenied
from healthconsole.core.explore import network_path
from healthconsole.core.model import CRITICAL, HEALTHY, INFO, WARNING

from tests.conftest import FakeClient

SUB = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg/providers"
HUB = "/subscriptions/99999999-8888-7777-6666-555555555555/resourceGroups/dns/providers/Microsoft.Network/privateDnsZones"
STORAGE = f"{SUB}/Microsoft.Storage/storageAccounts/shopst"
PE, NIC = f"{SUB}/Microsoft.Network/privateEndpoints/shopst-pe", f"{SUB}/Microsoft.Network/networkInterfaces/shopst-pe-nic"
VNET = f"{SUB}/Microsoft.Network/virtualNetworks/spoke"
SUBNET = f"{VNET}/subnets/endpoints"
NSG, TABLE = f"{SUB}/Microsoft.Network/networkSecurityGroups/endpoints-nsg", f"{SUB}/Microsoft.Network/routeTables/to-firewall"
BLOB_ZONE, FILE_ZONE = f"{HUB}/privatelink.blob.core.windows.net", f"{HUB}/privatelink.file.core.windows.net"


def resources(public="Enabled"):
    return [
        {"id": STORAGE, "name": "shopst", "type": "microsoft.storage/storageaccounts", "pna": public.lower(), "acl": "deny",
         "properties": {"publicNetworkAccess": public, "privateEndpointConnections": [
             {"properties": {"privateEndpoint": {"id": PE}, "privateLinkServiceConnectionState": {"status": "Approved"}}}],
             "networkAcls": {"defaultAction": "Deny", "bypass": "AzureServices", "ipRules": [{"value": "198.51.100.25"}],
                             "virtualNetworkRules": [{"id": SUBNET}]}}},
        {"id": PE, "name": "shopst-pe", "type": "microsoft.network/privateendpoints", "properties": {
            "subnet": {"id": SUBNET}, "networkInterfaces": [{"id": NIC}],
            "privateLinkServiceConnections": [{"properties": {"groupIds": ["blob"],
                                                              "privateLinkServiceConnectionState": {"status": "Approved"}}}]}},
        {"id": NIC, "name": "shopst-pe-nic", "type": "microsoft.network/networkinterfaces", "properties": {"ipConfigurations": [
            {"properties": {"privateIPAddress": "10.1.2.5", "privateLinkConnectionProperties": {
                "fqdns": ["shopst.blob.core.windows.net"]}}},
            {"properties": {"privateIPAddress": "10.1.2.6", "privateLinkConnectionProperties": {
                "fqdns": ["shopst.file.core.windows.net"]}}}]}},
        {"id": VNET, "name": "spoke", "type": "microsoft.network/virtualnetworks", "properties": {
            "dhcpOptions": {"dnsServers": ["10.0.0.4"]},
            "subnets": [{"id": SUBNET, "name": "endpoints", "properties": {
                "addressPrefix": "10.1.2.0/24", "networkSecurityGroup": {"id": NSG}, "routeTable": {"id": TABLE},
                "privateEndpointNetworkPolicies": "Enabled"}}],
            "virtualNetworkPeerings": [{"name": "to-hub", "properties": {
                "peeringState": "Disconnected", "peeringSyncLevel": "LocalNotInSync",
                "remoteVirtualNetwork": {"id": "/subscriptions/hub/x/virtualNetworks/hub"}}}]}},
        {"id": NSG, "name": "endpoints-nsg", "type": "microsoft.network/networksecuritygroups", "properties": {"securityRules": [
            {"name": "deny-443", "properties": {"priority": 100, "direction": "Inbound", "access": "Deny", "protocol": "Tcp",
                                                "sourceAddressPrefix": "*", "destinationAddressPrefix": "*",
                                                "destinationPortRange": "443"}}]}},
        {"id": TABLE, "name": "to-firewall", "type": "microsoft.network/routetables", "properties": {"routes": [
            {"name": "default", "properties": {"addressPrefix": "0.0.0.0/0", "nextHopType": "VirtualAppliance",
                                               "nextHopIpAddress": "10.0.0.4"}}]}},
    ]


ZONE_GROUP = {"value": [{"properties": {"privateDnsZoneConfigs": [
    {"properties": {"privateDnsZoneId": BLOB_ZONE, "recordSets": [
        {"recordType": "A", "recordSetName": "shopst", "fqdn": "shopst.privatelink.blob.core.windows.net",
         "ipAddresses": ["10.1.2.5"]}]}},
    {"properties": {"privateDnsZoneId": FILE_ZONE, "recordSets": [
        {"recordType": "A", "recordSetName": "shopst", "fqdn": "shopst.file.core.windows.net", "ipAddresses": ["10.1.2.6"]}]}}]}}]}


def client(blob_record=("10.1.2.9",), links=None, changes=None, **extra):
    record = None if blob_record is None else {"properties": {"aRecords": [{"ipv4Address": ip} for ip in blob_record]}}
    link_rows = links if links is not None else [{
        "id": f"{BLOB_ZONE}/virtualNetworkLinks/spoke", "name": "spoke",
        "properties": {"virtualNetwork": {"id": VNET}, "registrationEnabled": False, "virtualNetworkLinkState": "Completed"}}]
    return FakeClient(resources(**extra), gets={
        "privateDnsZoneGroups": ZONE_GROUP,
        "privatelink.blob.core.windows.net/A/shopst": record,
        "privatelink.file.core.windows.net/A/shopst": {"properties": {"aRecords": [{"ipv4Address": "10.1.2.6"}]}},
    }, query_handlers=[("virtualnetworklinks", lambda kql: link_rows), ("resourcechanges", lambda kql: changes or [])])


def names(out):
    return {n["fqdn"]: n for n in out["endpoints"][0]["names"]}


def test_a_stale_dns_record_is_red_with_both_addresses_side_by_side():
    out = network_path.network_path(client(), STORAGE)
    blob, file = names(out)["shopst.blob.core.windows.net"], names(out)["shopst.file.core.windows.net"]
    assert (blob["ip"], blob["dns_ips"], blob["status"]) == ("10.1.2.5", ["10.1.2.9"], CRITICAL)
    assert "10.1.2.9" in blob["note"] and "10.1.2.5" in blob["note"]
    assert (file["dns_ips"], file["status"]) == (["10.1.2.6"], HEALTHY)  # the zone agrees with the endpoint


def test_a_record_missing_from_the_zone_is_red_and_one_that_agrees_is_green():
    assert names(network_path.network_path(client(blob_record=None), STORAGE))["shopst.blob.core.windows.net"]["status"] == CRITICAL
    assert names(network_path.network_path(client(blob_record=("10.1.2.5",)), STORAGE))[
        "shopst.blob.core.windows.net"]["status"] == HEALTHY


def test_a_name_no_zone_group_registered_is_info_as_companies_run_their_own_dns():
    out = network_path.network_path(client(), STORAGE)
    plain = network_path._name_row("shopst.queue.core.windows.net", "10.1.2.7", {}, {})
    assert plain["status"] == INFO and "your own DNS servers answer this name with 10.1.2.7" in plain["note"]
    assert out["endpoints"][0]["state_status"] == HEALTHY and out["endpoints"][0]["group"] == "blob"


def test_a_zone_linked_to_no_virtual_network_is_red():
    zones = {z["name"]: z for z in network_path.network_path(client(), STORAGE)["zones"]}
    assert zones["privatelink.blob.core.windows.net"]["links"][0]["vnet"] == "spoke"
    assert zones["privatelink.blob.core.windows.net"]["endpoint_vnet_linked"] is True
    assert zones["privatelink.file.core.windows.net"]["status"] == CRITICAL  # no link: nothing resolves through it


def facts(part):
    return {f["label"]: f for f in part["facts"]}


def section(part, kind):
    return next(s for s in part["sections"] if s["kind"] == kind)


def test_the_subnet_shows_its_nsg_route_table_peerings_and_custom_dns():
    subnet = network_path.network_path(client(), STORAGE)["subnets"][0]
    assert (subnet["name"], subnet["vnet_name"]) == ("endpoints", "spoke")
    assert facts(subnet)["Network policies for private endpoints"]["value"].startswith("On:")
    assert facts(subnet)["DNS servers"]["value"] == "10.0.0.4"
    deny = section(subnet, "nsg")["rows"][0]
    assert deny["cells"][2] == "Deny" and deny["status"] == WARNING
    assert section(subnet, "routes")["rows"][0]["cells"][2:] == ["VirtualAppliance", "10.0.0.4"]
    assert section(subnet, "peerings")["rows"][0]["status"] == CRITICAL  # Disconnected


def test_a_route_to_an_address_nothing_holds_is_flagged_and_a_held_one_names_its_holder():
    route = section(network_path.network_path(client(), STORAGE)["subnets"][0], "routes")["rows"][0]
    assert route["status"] == WARNING and "Nothing" in route["note"]
    firewall = {"id": f"{SUB}/Microsoft.Network/azureFirewalls/hub-fw", "name": "hub-fw",
                "type": "microsoft.network/azurefirewalls",
                "properties": {"ipConfigurations": [{"properties": {"privateIPAddress": "10.0.0.4"}}]}}
    fake = client()
    fake.query_handlers.append(("tostring(properties) contains", lambda kql: [firewall]))
    route = section(network_path.network_path(fake, STORAGE)["subnets"][0], "routes")["rows"][0]
    assert route["status"] is None and route["cells"][3] == "10.0.0.4 (hub-fw)"


def test_a_subnet_close_to_full_is_red():
    full = resources()
    full[3]["properties"]["subnets"][0]["properties"]["addressPrefix"] = "10.1.2.0/29"  # 3 usable
    full[3]["properties"]["subnets"][0]["properties"]["ipConfigurations"] = [{"id": f"x{i}"} for i in range(3)]
    fake = client()
    fake.resources = {r["id"].lower(): r for r in full}
    usage = facts(network_path.network_path(fake, STORAGE)["subnets"][0])["Addresses in use"]
    assert usage["status"] == CRITICAL and usage["value"] == "3 of 3 (100.0%)" and "can't get an address" in usage["note"]


def test_the_firewall_lists_every_rule_and_says_what_it_allows():
    firewall = network_path.network_path(client(), STORAGE)["firewall"]
    assert firewall["default_action"] == "Deny" and firewall["bypass"] == "AzureServices"
    assert {(r["kind"], r["value"]) for r in firewall["rules"]} == {("IP", "198.51.100.25"), ("Virtual network", SUBNET)}
    assert firewall["level"] == exposure.RESTRICTED


def test_changes_cover_every_resource_on_the_path_and_name_where_they_happened():
    seen = {}
    fake = client(changes=[{"at": "2026-12-15T10:00:00Z", "target": NSG.lower(), "type": "Update", "by": "someone"}])
    fake.query_handlers[1] = ("resourcechanges", lambda kql: seen.setdefault("kql", kql) and [
        {"at": "2026-12-15T10:00:00Z", "target": NSG.lower(), "type": "Update", "by": "someone"}])
    out = network_path.network_path(fake, STORAGE, hours=72)
    assert all(i.lower() in seen["kql"] for i in (STORAGE, PE, NIC, VNET, NSG, TABLE, BLOB_ZONE))
    assert "ago(72h)" in seen["kql"]
    assert out["changes"][0]["on"] == "endpoints-nsg"


def test_commands_name_each_address_and_the_port_its_service_listens_on():
    commands = {c["names"][0]: c for c in network_path.network_path(client(), STORAGE)["commands"]}
    blob = commands["shopst.blob.core.windows.net"]
    assert blob["expect"] == "10.1.2.5" and blob["port"] == 443
    assert blob["unix"] == ["nslookup shopst.blob.core.windows.net", "nc -vz shopst.blob.core.windows.net 443"]
    assert blob["windows"] == ["Resolve-DnsName shopst.blob.core.windows.net",
                               "Test-NetConnection shopst.blob.core.windows.net -Port 443"]
    database = {"properties": {"privateLinkServiceConnections": [{"properties": {"groupIds": ["sqlServer"]}}]}}
    assert network_path._port(database) == 1433


def test_names_sharing_an_address_get_one_block_one_lookup_each_and_one_port_test():
    app, scm = "shop-func.azurewebsites.net", "shop-func.scm.azurewebsites.net"
    commands = network_path._commands([(app, "10.1.2.7", 443), (scm, "10.1.2.7", 443), (app, None, 443)])
    assert len(commands) == 1 and commands[0]["names"] == [app, scm]
    assert commands[0]["unix"] == [f"nslookup {app}", f"nslookup {scm}", f"nc -vz {app} 443"]
    address = network_path._commands([("10.1.0.100", "10.1.0.100", 80)])[0]
    assert address["names"] == [] and address["unix"] == ["nc -vz 10.1.0.100 80"]
    assert network_path._commands([("shop.trafficmanager.net", None, None)])[0]["unix"] == ["nslookup shop.trafficmanager.net"]


def test_a_resource_without_private_endpoints_reads_only_itself_and_its_firewall():
    plain = {"id": STORAGE, "name": "shopst", "type": "microsoft.storage/storageaccounts", "pna": "enabled",
             "properties": {"publicNetworkAccess": "Enabled"}}
    fake = FakeClient([plain])
    out = network_path.network_path(fake, STORAGE)
    assert out["endpoints"] == [] and out["zones"] == [] and out["subnets"] == []
    assert out["firewall"]["level"] == exposure.OPEN
    assert fake.call_count <= 3  # itself, its changes, nothing per endpoint


def test_a_refused_read_is_named_and_the_rest_still_shows():
    fake = client()
    fake.gets["privatelink.blob.core.windows.net/A/shopst"] = lambda params: (_ for _ in ()).throw(
        AccessDenied(f"{BLOB_ZONE}/A/shopst"))
    out = network_path.network_path(fake, STORAGE)
    blob = names(out)["shopst.blob.core.windows.net"]
    assert blob["status"] is None and "couldn't be read" in blob["note"]
    assert out["errors"] and out["subnets"]  # the zone in another subscription was refused; the rest is there


def test_the_tab_shows_for_anything_with_a_network_path_and_nothing_else():
    shows = network_path.shows_network
    assert shows({"type": "microsoft.network/privateendpoints", "properties": {}})
    assert shows({"type": "x", "properties": {"publicNetworkAccess": "Enabled"}})
    assert shows({"type": "microsoft.network/routetables", "properties": {}})
    assert shows({"id": f"{SUB}/Microsoft.Batch/batchAccounts/b", "type": "microsoft.batch/batchaccounts",
                  "properties": {"pool": {"subnetId": SUBNET}}})  # names a subnet: no type list needed
    assert not shows({"id": f"{SUB}/Microsoft.ManagedIdentity/userAssignedIdentities/u",
                      "type": "microsoft.managedidentity/userassignedidentities", "properties": {"principalId": "p"}})


def test_the_whole_path_is_seven_resource_graph_queries_plus_its_changes():
    fake = client()
    network_path.network_path(fake, STORAGE)
    assert len(fake.queries) == 8 and sum("resourcechanges" in q for q in fake.queries) == 1
    assert sum("managedclusters" in q for q in fake.queries) == 1  # one look for a cluster behind its NSG


def test_a_subnet_a_firewall_rule_lets_in_is_not_where_the_resource_sits():
    plain = resources()[0]
    plain["properties"].pop("privateEndpointConnections")
    out = network_path.network_path(FakeClient([plain, *resources()[3:]]), STORAGE)
    assert out["subnets"] == [] and out["firewall"]["rules"]


def test_a_name_a_shell_would_read_is_never_put_in_a_command():
    hosts = [("db.database.windows.net; rm -rf ~", "10.1.2.8", 443), ("$(whoami).blob.core.windows.net", "10.1.2.9", 443),
             ("ok.blob.core.windows.net", "10.1.2.10", "443; id")]
    assert [(c["names"], c["port"]) for c in network_path._commands(hosts)] == [(["ok.blob.core.windows.net"], None)]
