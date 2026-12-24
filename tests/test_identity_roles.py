from healthconsole.core.arm import ArmError
from healthconsole.core.explore import dependencies, identity_roles

AKS = "/subscriptions/s1/resourcegroups/rg-app/providers/microsoft.containerservice/managedclusters/shop"
UAMI = "/subscriptions/s1/resourcegroups/rg-identity/providers/microsoft.managedidentity/userassignedidentities/{}"
ACR = "/subscriptions/s1/resourcegroups/rg-shared/providers/microsoft.containerregistry/registries/shopacr"


class Client:
    def __init__(self, resource, assignments, fail=False):
        self.resource, self.assignments, self.fail, self.queries = resource, assignments, fail, []

    def query(self, kql, subscriptions=None, limit=None):
        self.queries.append((kql, subscriptions))
        if kql.startswith("Resources"):
            return [self.resource] if self.resource else []
        if "roleassignments" in kql:
            if self.fail:
                raise ArmError("403 on authorizationresources")
            return [a for a in self.assignments if f"'{a['principal']}'" in kql or f'"{a["principal"]}"' in kql]
        if "resourcecontainers" in kql:
            return [{"subscriptionId": "s2", "name": "Shared Prod"}]
        raise AssertionError(kql)


def cluster(**identity):
    return {"id": AKS, "name": "shop", "type": "microsoft.containerservice/managedclusters", "identity": identity,
            "properties": {"identityProfile": {"kubeletidentity": {"objectId": "kube-1", "resourceId": UAMI.format("shop-agentpool")}}}}


def test_every_identity_a_resource_signs_in_as_and_their_roles(monkeypatch):
    monkeypatch.setattr(dependencies, "role_names", lambda client, guids: {"g-acr": "AcrPull", "g-net": "Network Contributor",
                                                                           "g-read": "Reader", "g-blob": "Storage Blob Data Reader"})
    resource = cluster(type="SystemAssigned, UserAssigned", principalId="sys-1", userAssignedIdentities={
        UAMI.format("shop-control"): {"principalId": "USER-1"}, UAMI.format("shop-extra"): {"principalId": "user-2"}})
    assignments = [
        {"principal": "kube-1", "scope": ACR, "role": "g-acr"},
        {"principal": "USER-1", "scope": "/subscriptions/s1/resourcegroups/rg-net", "role": "g-net"},  # stored as Azure has it
        {"principal": "user-2", "scope": "/subscriptions/s2", "role": "g-read"},
        {"principal": "sys-1", "scope": "/subscriptions/s1/resourcegroups/rg-data/providers/microsoft.storage/storageaccounts/data"
                                        "/blobservices/default/containers/raw", "role": "g-blob"},
        {"principal": "someone-else", "scope": ACR, "role": "g-acr"}]
    client = Client(resource, assignments)
    out = identity_roles.identity_roles(client, AKS)
    assert [(i["kind"], i["name"], i["roles"]) for i in out["identities"]] == [
        ("system", "shop", 1), ("user", "shop-control", 1), ("user", "shop-extra", 1), ("kubelet", "shop-agentpool", 1)]
    assert all("principal" not in i for i in out["identities"])  # IDs stay server side
    got = {(r["identity"], r["role"], r["scope_kind"], r["scope_name"]) for r in out["roles"]}
    assert got == {("shop-agentpool", "AcrPull", "Container Registry", "shopacr"),
                   ("shop-control", "Network Contributor", "group", "rg-net"),
                   ("shop-extra", "Reader", "subscription", "Shared Prod"),
                   ("shop", "Storage Blob Data Reader", "Storage Account", "data")}  # a container's role counts for its account
    role_query = next(q for q in client.queries if "roleassignments" in q[0])
    assert role_query[1] is None and '"user-1"' in role_query[0] and '"USER-1"' in role_query[0]  # every subscription; both spellings


def test_a_user_assigned_identity_is_its_own_identity(monkeypatch):
    monkeypatch.setattr(dependencies, "role_names", lambda client, guids: {"g-kv": "Key Vault Secrets User"})
    me = {"id": UAMI.format("app-id"), "name": "app-id", "type": identity_roles.USER_ASSIGNED, "identity": None,
          "properties": {"principalId": "p-1"}}
    out = identity_roles.identity_roles(Client(me, [{"principal": "p-1", "scope": "/subscriptions/s1/resourcegroups/rg/providers"
                                                     "/microsoft.keyvault/vaults/kv", "role": "g-kv"}]), me["id"])
    assert [(i["kind_label"], i["roles"]) for i in out["identities"]] == [("This identity", 1)]


def test_no_identity_no_read_and_a_refused_read_is_a_note():
    plain = {"id": ACR, "name": "shopacr", "type": "microsoft.containerregistry/registries", "identity": None, "properties": {}}
    client = Client(plain, [])
    assert identity_roles.identity_roles(client, ACR) == {"identities": [], "roles": [], "notes": []}
    assert not any("roleassignments" in q for q, _ in client.queries)
    out = identity_roles.identity_roles(Client(cluster(principalId="sys-1"), [], fail=True), AKS)
    assert out["roles"] == [] and "couldn't be read" in out["notes"][0] and out["identities"][0]["roles"] == 0
    assert identity_roles.identity_roles(Client(None, []), AKS)["notes"] == ["The resource couldn't be read."]


def test_permissions_outside_azure_yellow_only_for_tenant_wide_application_ones(monkeypatch):
    from healthconsole.core import graph
    asked = []

    def permissions(provider, principals):
        asked.append(principals)
        return {"sys-1": [{"api": "Microsoft Graph", "permission": p, "kind": k, "everyone": False}
                          for p, k in [("Mail.Send", "application"), ("User.Read.All", "application"),
                                       ("Directory.ReadWrite.All", "application"), ("Files.ReadWrite", "delegated"),
                                       ("RoleManagement.ReadWrite.Directory", "application")]]}
    monkeypatch.setattr(graph, "api_permissions", permissions)
    monkeypatch.setattr(dependencies, "role_names", lambda client, guids: {})
    client = Client(cluster(principalId="SYS-1"), [])
    client.token_provider = object()
    out = identity_roles.identity_roles(client, AKS)
    wide = {p["permission"]: (p["status"], p["setting"], p["identity"]) for p in out["permissions"]}
    assert wide == {"Mail.Send": ("warning", True, "shop"), "User.Read.All": (None, False, "shop"),
                    "Directory.ReadWrite.All": ("warning", True, "shop"), "Files.ReadWrite": (None, False, "shop"),
                    "RoleManagement.ReadWrite.Directory": ("warning", True, "shop")}

    def refused(provider, principals):
        raise ArmError("Graph returned 403")
    monkeypatch.setattr(graph, "api_permissions", refused)
    out = identity_roles.identity_roles(client, AKS)
    assert out["permissions"] == [] and any("outside Azure couldn't be read" in n for n in out["notes"])
