"""Private endpoint and managed identity Details. An endpoint: pending yellow, refused or disconnected red, the
resource it reaches (gone: red and left over; unreadable: said plainly), its addresses, and DNS (no zone group is
info). An identity: what attaches it, its federated credentials in words, and used by nothing said plainly."""
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from healthconsole.core.federated import credential_words
from tests.conftest import details_tab, facts_of, rid

PE = rid("net", "Microsoft.Network/privateEndpoints", "shopst-pe")
STORAGE = rid("data", "Microsoft.Storage/storageAccounts", "shopst")
SUBNET = rid("net", "Microsoft.Network/virtualNetworks", "hub-vnet") + "/subnets/endpoints"
ZONES = {"value": [{"name": "default", "properties": {"privateDnsZoneConfigs": [{"name": "blob", "properties": {
    "privateDnsZoneId": rid("dns", "Microsoft.Network/privateDnsZones", "privatelink.blob.core.windows.net"),
    "recordSets": [{"fqdn": "shopst.privatelink.blob.core.windows.net", "ipAddresses": ["10.0.8.5"]}]}}]}}]}


def endpoint(status="Approved", provisioning="Succeeded", target=STORAGE, why=None):
    return {"id": PE, "name": "shopst-pe", "type": "microsoft.network/privateendpoints", "location": "canadacentral",
            "properties": {"provisioningState": provisioning, "subnet": {"id": SUBNET},
                           "networkInterfaces": [{"id": rid("net", "Microsoft.Network/networkInterfaces", "shopst-pe.nic.1")}],
                           "customDnsConfigs": [{"fqdn": "shopst.blob.core.windows.net", "ipAddresses": ["10.0.8.5"]}],
                           "privateLinkServiceConnections": [{"properties": {
                               "groupIds": ["blob"], "privateLinkServiceId": target,
                               "privateLinkServiceConnectionState": {"status": status, "description": why}}}]}}


def pe_tab(row=None, targets=None, zones=None):
    targets = [{"id": STORAGE.lower(), "name": "shopst", "type": "microsoft.storage/storageaccounts", "kind": "StorageV2"}] \
        if targets is None else targets
    return details_tab(row or endpoint(), {"/privateDnsZoneGroups": zones if zones is not None else ZONES},
                       queries=[("tolower(id) in", lambda kql: targets)])[0]


def test_an_approved_endpoint_names_what_it_reaches_its_addresses_and_its_dns_records():
    sections = pe_tab()
    connection = sections["Connection"]
    assert facts_of(connection)["Connection"] == ("Approved", HEALTHY)
    reaches = next(f for f in connection["facts"] if f["label"] == "Reaches")
    assert reaches["value"] == "shopst" and reaches["kind"] == "Storage Account"
    assert facts_of(sections["Addresses"]) == {"shopst.blob.core.windows.net": ("10.0.8.5", None),
                                               "Subnet": ("endpoints in VNet hub-vnet", None),
                                               "Network interface": ("shopst-pe.nic.1", None)}
    assert facts_of(sections["DNS"]) == {"privatelink.blob.core.windows.net": (
        "shopst.privatelink.blob.core.windows.net → 10.0.8.5", None)}


def test_pending_is_yellow_refused_and_failed_red_and_a_deleted_target_is_left_over():
    assert facts_of(pe_tab(endpoint("Pending"))["Connection"])["Connection"][1] == WARNING
    rejected = facts_of(pe_tab(endpoint("Rejected", why="not ours"))["Connection"])["Connection"]
    assert rejected == ("Rejected: the resource's owner refused it: nothing goes through (not ours)", CRITICAL)
    gone = facts_of(pe_tab(endpoint("Disconnected"), targets=[])["Connection"])
    assert gone["Reaches"] == ("shopst: not found. It was deleted, so this endpoint is left over", CRITICAL)
    hidden = facts_of(pe_tab(targets=[])["Connection"])
    assert hidden["Reaches"] == ("shopst: not found. It is in a subscription you can't read", None)
    failed = facts_of(pe_tab(endpoint(provisioning="Failed"))["Connection"])
    assert failed["Provisioning"][1] == CRITICAL


def test_no_zone_group_is_info_because_names_may_live_in_the_company_dns():
    found = facts_of(pe_tab(zones={"value": []})["DNS"])
    assert found["Zone group"][1] is None
    assert found["Zone group"][0].startswith("none: Azure doesn't add its names to a private DNS zone")
    assert found["Zone group"][0].endswith("(1 names above)") or "1 names" in found["Zone group"][0]


IDENTITY = rid("ids", "Microsoft.ManagedIdentity/userAssignedIdentities", "orders-id")
ISSUER = "https://canadacentral.oic.prod-aks.azure.com/t/c/"


def identity_tab(attached=(), credentials=(), clusters=()):
    row = {"id": IDENTITY, "name": "orders-id", "type": "microsoft.managedidentity/userassignedidentities",
           "location": "canadacentral", "properties": {"clientId": "c-1", "principalId": "p-1", "tenantId": "t-1"}}
    return details_tab(row, {"/federatedIdentityCredentials": {"value": list(credentials)}},
                       queries=[("bag_keys", lambda kql: list(attached)),
                                ("managedclusters", lambda kql: list(clusters))])[0]


def test_an_identity_says_what_attaches_it_and_who_signs_in_as_it():
    attached = [{"id": rid("apps", "Microsoft.Web/sites", "orders"), "name": "orders", "type": "microsoft.web/sites", "kind": "app"}]
    clusters = [{"id": rid("aks", "Microsoft.ContainerService/managedClusters", "shop-aks"), "name": "shop-aks",
                 "issuer": ISSUER, "kubelet": IDENTITY.lower()},
                {"id": "x", "name": "other-aks", "issuer": "https://elsewhere/", "kubelet": ""}]
    credentials = [{"name": "orders-api", "properties": {"issuer": ISSUER.rstrip("/"), "subject": "system:serviceaccount:shop:orders-api"}},
                   {"name": "deploy", "properties": {"issuer": "https://vstoken.dev.azure.com/1", "subject": "sc://contoso/shop/prod-deploy"}}]
    sections = identity_tab(attached, credentials, clusters)
    users = sections["What uses it (2)"]["facts"]
    assert [(f["label"], f["kind"]) for f in users] == [("shop-aks", "AKS cluster (its nodes)"), ("orders", "Web App")]
    assert facts_of(sections["Federated credentials (2)"]) == {
        "orders-api": ("AKS cluster shop-aks: service account orders-api in namespace shop", None),
        "deploy": ("Azure DevOps service connection prod-deploy (contoso/shop)", None)}
    assert facts_of(sections["Identity"])["Client ID"] == ("c-1", None)


def test_an_identity_used_by_nothing_is_said_plainly_and_one_used_only_from_outside_says_so():
    leftover = facts_of(identity_tab()["What uses it (0)"])["Resources"]
    assert leftover[1] is None and leftover[0].startswith("none: no resource attaches it and nothing outside Azure")
    outside = identity_tab(credentials=[{"name": "gh", "properties": {"issuer": "https://token.actions.githubusercontent.com",
                                                                      "subject": "repo:contoso/shop:environment:prod"}}])
    assert facts_of(outside["What uses it (0)"])["Resources"][0] == "none attach it: it is used only through its federated credentials"
    assert facts_of(outside["Federated credentials (1)"])["gh"] == ("GitHub repo contoso/shop, environment prod", None)


def test_credential_words_for_each_issuer():
    assert credential_words(ISSUER, "system:serviceaccount:a:b", []) == (
        "an AKS cluster you can't see (deleted, or in a subscription you can't read): service account b in namespace a")
    assert credential_words("https://token.actions.githubusercontent.com", "repo:o/r:ref:refs/heads/main", []) == (
        "GitHub repo o/r, branch or tag refs/heads/main")
    assert credential_words("https://login.microsoftonline.com/t/v2.0", "/eid1/c/pub/t/x/a/y", []) == (
        "an Azure DevOps service connection (its name isn't in the credential)")
    assert credential_words("https://idp.example", "svc-1", []) == "svc-1 from https://idp.example"
    assert credential_words("https://app.terraform.io", "organization:acme:project:core:workspace:net-dev:run_phase:apply", []) == (
        "Terraform workspace net-dev (apply) in acme/core on app.terraform.io")
