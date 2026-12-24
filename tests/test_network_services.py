"""The Network tab for what isn't in a subnet but decides who gets through: Azure Monitor's public access and private
link scopes, Logic Apps' allowed callers, application security groups, network security perimeters, and resources
reached through another (a SQL VM through its VM, a data collection rule through its endpoint)."""
from healthconsole.core.explore import network_path
from healthconsole.core.model import CRITICAL, WARNING

from tests.conftest import FakeClient, rid

WORKSPACE = rid("mon", "Microsoft.OperationalInsights/workspaces", "shop-logs")
APP = rid("mon", "Microsoft.Insights/components", "shop-ai")
DCE = rid("mon", "Microsoft.Insights/dataCollectionEndpoints", "shop-dce")
SCOPE = rid("mon", "microsoft.insights/privateLinkScopes", "shop-ampls")
ASG = rid("net", "Microsoft.Network/applicationSecurityGroups", "web-asg")
NSP = rid("net", "Microsoft.Network/networkSecurityPerimeters", "shop-nsp")
VM = rid("app", "Microsoft.Compute/virtualMachines", "sql1")
NIC = rid("app", "Microsoft.Network/networkInterfaces", "sql1-nic")


def row(resource_id, kind, properties, **extra):
    return {"id": resource_id, "name": resource_id.rsplit("/", 1)[-1], "type": kind, "properties": properties, **extra}


def section(out, kind):
    return next(s for s in out["sections"] if s["kind"] == kind)


def facts(out):
    return {f["label"]: f for f in out["facts"]}


def scope_row():
    return row(SCOPE, "microsoft.insights/privatelinkscopes", {
        "accessModeSettings": {"ingestionAccessMode": "PrivateOnly", "queryAccessMode": "Open"},
        "privateEndpointConnections": [{"id": "c1"}, {"id": "c2"}]})


def test_monitoring_with_public_access_off_and_no_scope_is_blocked_for_everyone():
    app = row(APP, "microsoft.insights/components", {
        "publicNetworkAccessForIngestion": "Disabled", "publicNetworkAccessForQuery": "Disabled",
        "WorkspaceResourceId": WORKSPACE, "ConnectionString": "InstrumentationKey=secret"})
    out = network_path.network_path(FakeClient([app]), APP)
    got = facts(out)
    assert got["Sending data from public networks"]["status"] == CRITICAL
    assert got["Querying from public networks"]["status"] == CRITICAL and got["Stores its data in"]["value"] == "shop-logs"
    assert "secret" not in str(out)
    logs = row(WORKSPACE, "microsoft.operationalinsights/workspaces", {"publicNetworkAccessForIngestion": "Disabled",
                                                                        "publicNetworkAccessForQuery": "Enabled"})
    got = facts(network_path.network_path(FakeClient([logs]), WORKSPACE))
    assert got["Sending data from public networks"]["status"] == WARNING
    assert (got["Querying from public networks"]["value"], got["Querying from public networks"]["status"]) == ("allowed", None)


def test_monitoring_in_a_private_link_scope_is_reached_through_it_and_opens_its_tab():
    logs = row(WORKSPACE, "microsoft.operationalinsights/workspaces", {
        "publicNetworkAccessForIngestion": "Disabled", "publicNetworkAccessForQuery": "Disabled",
        "privateLinkScopedResources": [{"resourceId": f"{SCOPE}/scopedresources/logs", "scopeId": "x"}]})
    out = network_path.network_path(FakeClient([logs, scope_row()]), WORKSPACE)
    assert {f["status"] for f in out["facts"]} == {None}
    scope = section(out, "monitor-scopes")["rows"][0]
    assert scope["cells"] == ["shop-ampls", "PrivateOnly", "Open", "2"] and scope["open"] == {"id": SCOPE.lower(), "tab": "network"}


def test_a_private_link_scope_lists_what_it_covers_and_a_data_collection_endpoint_its_names():
    covered = {"value": [{"properties": {"linkedResourceId": WORKSPACE}}, {"properties": {"linkedResourceId": APP}}]}
    out = network_path.network_path(FakeClient([scope_row()], gets={"/scopedResources": covered}), SCOPE)
    assert facts(out)["Sending data through it"]["value"].startswith("Private only")
    assert [r["cells"] for r in section(out, "scope-covers")["rows"]] == [
        ["shop-logs", "Log Analytics"], ["shop-ai", "Application Insights"]]
    dce = row(DCE, "microsoft.insights/datacollectionendpoints", {
        "networkAcls": {"publicNetworkAccess": "Disabled"},
        "logsIngestion": {"endpoint": "https://shop-dce.canadacentral-1.ingest.monitor.azure.com"}})
    out = network_path.network_path(FakeClient([dce]), DCE)
    assert [c["names"] for c in out["commands"]] == [["shop-dce.canadacentral-1.ingest.monitor.azure.com"]]
    assert "No data collection rule names it" in section(out, "dce-senders")["note"]


def test_an_endpoint_nothing_can_reach_is_red_and_names_the_rules_and_machines_that_depend_on_it():
    dce = row(DCE, "microsoft.insights/datacollectionendpoints", {"networkAcls": {"publicNetworkAccess": "Disabled"}})
    rule_id = rid("mon", "Microsoft.Insights/dataCollectionRules", "syslog")
    rule = {"id": rule_id, "name": "syslog", "properties": {"dataCollectionEndpointId": DCE,
                                                            "destinations": {"logAnalytics": [{"workspaceResourceId": WORKSPACE}]}}}
    vm = lambda n: rid("app", "Microsoft.Compute/virtualMachines", n).lower()  # noqa: E731
    links = [{"machine": vm("a"), "rule": rule_id.lower(), "endpoint": ""}, {"machine": vm("b"), "rule": rule_id.lower(), "endpoint": ""},
             {"machine": vm("a"), "rule": "", "endpoint": DCE.lower()}]
    handlers = [("datacollectionruleassociations", lambda kql: links if DCE.lower() in kql and rule_id.lower() in kql else []),
                ("dataCollectionEndpointId)) ==", lambda kql: [rule] if DCE.lower() in kql else [])]
    out = network_path.network_path(FakeClient([dce], query_handlers=handlers), DCE)
    got = facts(out)["Public network access"]
    assert (got["value"], got["status"]) == ("off", CRITICAL)
    assert got["note"] == ("Agents can't send through it (1 rule(s) and 1 machine(s) depend on it): public access is off "
                           "and it's in no private link scope.")
    senders = section(out, "dce-senders")
    assert senders["rows"][0]["cells"] == ["syslog", "shop-logs", "2"] and senders["note"] == "1 machine(s) use it as their endpoint."
    scoped = row(DCE, "microsoft.insights/datacollectionendpoints", {"networkAcls": {"publicNetworkAccess": "Disabled"},
                                                                     "privateLinkScopedResources": [{"resourceId": f"{SCOPE}/scopedresources/dce"}]})
    assert facts(network_path.network_path(FakeClient([scoped, scope_row()]), DCE))["Public network access"]["status"] is None


def test_a_logic_app_says_who_may_call_it_and_where_it_calls_out_from():
    flow = rid("int", "Microsoft.Logic/workflows", "orders")
    logic = row(flow, "microsoft.logic/workflows", {
        "accessEndpoint": "https://prod-01.canadacentral.logic.azure.com:443/workflows/abc",
        "accessControl": {"triggers": {"allowedCallerIpAddresses": [{"addressRange": "10.0.0.0/24"}]},
                          "contents": {"allowedCallerIpAddresses": []}},
        "endpointsConfiguration": {"workflow": {"outgoingIpAddresses": [{"address": "20.1.1.1"}]},
                                   "connector": {"outgoingIpAddresses": [{"address": "52.2.2.0/27"}]}}})
    out = network_path.network_path(FakeClient([logic]), flow)
    got = facts(out)
    assert got["Who may call its triggers"]["value"] == "10.0.0.0/24"
    assert got["Who may read run inputs and outputs"]["value"] == "nobody"
    assert (got["Who may manage it through its endpoint"]["value"], got["Who may manage it through its endpoint"]["note"]) == (
        "any address", "People still need Azure access to it as well.")
    assert (got["It calls out from"]["value"], got["Managed connectors call out from"]["value"]) == ("20.1.1.1", "52.2.2.0/27")
    assert out["commands"][0]["names"] == ["prod-01.canadacentral.logic.azure.com"]
    empty = row(flow, "microsoft.logic/workflows", {"accessControl": {"triggers": {"allowedCallerIpAddresses": []}}})
    assert facts(network_path.network_path(FakeClient([empty]), flow))["Who may call its triggers"]["value"] == "only other Logic Apps"


def asg_client(nics, nsgs):
    return FakeClient([row(ASG, "microsoft.network/applicationsecuritygroups", {})], query_handlers=[
        ("tostring(properties.ipConfigurations)", lambda kql: nics if ASG.lower() in kql else []),
        ("tostring(properties.securityRules)", lambda kql: nsgs if ASG.lower() in kql else [])])


def test_an_application_security_group_lists_its_members_and_the_rules_naming_it():
    nic = row(NIC, "microsoft.network/networkinterfaces", {"virtualMachine": {"id": VM}, "ipConfigurations": [
        {"properties": {"privateIPAddress": "10.1.0.4", "subnet": {"id": rid("net", "Microsoft.Network/virtualNetworks", "v") + "/subnets/web"},
                        "applicationSecurityGroups": [{"id": ASG}]}}]})
    nsg = row(rid("net", "Microsoft.Network/networkSecurityGroups", "web-nsg"), "microsoft.network/networksecuritygroups", {
        "securityRules": [{"name": "https-in", "properties": {"direction": "Inbound", "access": "Allow", "destinationPortRange": "443",
                                                              "destinationApplicationSecurityGroups": [{"id": ASG}]}},
                          {"name": "other", "properties": {"direction": "Inbound", "access": "Allow"}}]})
    out = network_path.network_path(asg_client([nic], [nsg]), ASG)
    assert section(out, "asg-members")["rows"][0]["cells"] == ["sql1-nic on sql1", "10.1.0.4", "web"]
    assert [r["cells"] for r in section(out, "asg-rules")["rows"]] == [["web-nsg", "https-in", "Inbound", "Allow", "destination", "443"]]
    assert facts(out)["Network interfaces in it"]["status"] is None
    alone = network_path.network_path(asg_client([], [nsg]), ASG)
    assert facts(alone)["Network interfaces in it"]["status"] == WARNING
    rule = next(s for s in network_path.network_path(FakeClient([nsg]), nsg["id"])["sections"] if s["kind"] == "nsg")["rows"][0]
    assert rule["cells"][5] == "web-asg (group)"


def test_a_perimeter_flags_resources_only_learning_or_not_applied_and_lists_what_its_rules_allow():
    storage = rid("data", "Microsoft.Storage/storageAccounts", "shopst")
    profile = f"{NSP}/profiles/default"
    assoc = lambda name, mode, issues="no": {"name": name, "properties": {  # noqa: E731
        "privateLinkResource": {"id": storage}, "profile": {"id": profile}, "accessMode": mode, "hasProvisioningIssues": issues}}
    gets = {"/accessRules": {"value": [{"name": "office", "properties": {"direction": "Inbound", "addressPrefixes": ["203.0.113.0/24"],
                                                                         "serviceTags": ["AzureMonitor"]}}]},
            "/profiles": {"value": [{"id": profile, "name": "default"}]},
            "/resourceAssociations": {"value": [assoc("a", "Learning"), assoc("b", "Enforced"), assoc("c", "Enforced", "yes")]}}
    out = network_path.network_path(FakeClient([row(NSP, "microsoft.network/networksecurityperimeters", {})], gets=gets), NSP)
    assert [r["status"] for r in section(out, "nsp-members")["rows"]] == [WARNING, None, CRITICAL]
    assert section(out, "nsp-members")["rows"][0]["cells"] == ["shopst", "Storage Account", "default", "Learning"]
    assert section(out, "nsp-rules")["rows"][0]["cells"] == ["default", "office", "Inbound", "203.0.113.0/24, service tag AzureMonitor"]


def test_a_sql_vm_and_a_data_collection_rule_are_reached_through_what_carries_their_traffic():
    sql_vm = row(rid("app", "Microsoft.SqlVirtualMachine/sqlVirtualMachines", "sql1"),
                 "microsoft.sqlvirtualmachine/sqlvirtualmachines", {"virtualMachineResourceId": VM})
    vm = row(VM, "microsoft.compute/virtualmachines", {"networkProfile": {"networkInterfaces": [{"id": NIC}]}})
    nic = row(NIC, "microsoft.network/networkinterfaces", {"virtualMachine": {"id": VM}, "ipConfigurations": [
        {"properties": {"privateIPAddress": "10.1.0.9"}}]})
    out = network_path.network_path(FakeClient([sql_vm, vm, nic]), sql_vm["id"])
    assert facts(out)["Reached through"]["value"] == "its Virtual Machine sql1" and section(out, "nics")["rows"][0]["cells"][1] == "10.1.0.9"

    dcr_id = rid("mon", "Microsoft.Insights/dataCollectionRules", "syslog")
    dce = row(DCE, "microsoft.insights/datacollectionendpoints", {"networkAcls": {"publicNetworkAccess": "Enabled"}})
    logs = row(WORKSPACE, "microsoft.operationalinsights/workspaces", {"publicNetworkAccessForIngestion": "Enabled"})
    sends = {"destinations": {"logAnalytics": [{"workspaceResourceId": WORKSPACE}]}}
    with_endpoint = row(dcr_id, "microsoft.insights/datacollectionrules", {**sends, "dataCollectionEndpointId": DCE})
    got = facts(network_path.network_path(FakeClient([with_endpoint, dce, logs]), dcr_id))
    assert got["Reached through"]["value"] == "its Data Collection Endpoint shop-dce"
    direct = row(dcr_id, "microsoft.insights/datacollectionrules", sends)
    assert facts(network_path.network_path(FakeClient([direct, dce, logs]), dcr_id))["Reached through"]["value"] == (
        "its Log Analytics shop-logs")
    assert network_path.shows_network(direct)
    assert not network_path.shows_network(row(dcr_id, "microsoft.insights/datacollectionrules", {"destinations": {}}))


def test_every_type_added_here_shows_the_tab():
    for kind in ("microsoft.operationalinsights/workspaces", "microsoft.insights/components", "microsoft.cdn/profiles",
                 "microsoft.logic/workflows", "microsoft.network/applicationsecuritygroups",
                 "microsoft.network/networksecurityperimeters", "microsoft.insights/privatelinkscopes",
                 "microsoft.network/applicationgatewaywebapplicationfirewallpolicies",
                 "microsoft.network/frontdoorwebapplicationfirewallpolicies"):
        assert network_path.shows_network(row(rid("x", kind, "r"), kind, {})), kind
