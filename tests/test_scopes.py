from healthconsole.core import scopes, user_access
from tests.conftest import FakeClient

SUB = "/subscriptions/S1"
RG = f"{SUB}/resourceGroups/App-RG"
APP = f"{RG}/providers/Microsoft.Web/sites/shop"
MG = "/providers/Microsoft.Management/managementGroups/platform"


def test_covers_parents_not_children_or_siblings():
    assert scopes.covers(SUB, APP) == "yes" and scopes.covers(RG.lower() + "/", APP) == "yes"  # case and slash ignored
    assert scopes.covers("/", APP) == "yes"
    assert scopes.covers(APP, RG) == ""  # a role on the app doesn't cover its resource group
    # a role on app-rg must not reach app-rg2, whose ID starts with the same characters
    assert scopes.covers(RG, f"{SUB}/resourceGroups/App-RG2/providers/Microsoft.Web/sites/other") == ""
    assert scopes.covers(MG, APP) == "maybe"


def test_kind_label_and_relation():
    assert [scopes.kind(s) for s in ("/", MG, SUB, RG, APP)] == [
        "tenant root", "management group", "subscription", "resource group", "resource"]
    assert scopes.label(APP, {"s1": "sub-a"}) == "sub-a / app-rg / shop"
    assert scopes.label(MG) == "Management group platform" and scopes.label("/") == "Tenant root (/)"
    assert [scopes.relation(s, APP) for s in (APP, RG, SUB, MG, "/")] == [
        "here", "the resource group", "the subscription", "management group platform", "tenant root (/)"]


def test_role_names_asks_resource_graph_only_for_custom_roles():
    queries = []

    def custom(kql):
        queries.append(kql)
        return [{"roleGuid": "c-1", "role": "Platform Ops"}]

    client = FakeClient(query_handlers=[("roledefinitions", custom)])
    names = user_access.role_names(client, {"b-1", "c-1", ""}, known={"b-1": "Reader"})
    assert names == {"b-1": "Reader", "c-1": "Platform Ops"}
    assert len(queries) == 1 and '"c-1"' in queries[0] and '"b-1"' not in queries[0]
    assert user_access.role_names(client, {"b-1"}, known={"b-1": "Reader"}) == {"b-1": "Reader"} and len(queries) == 1


def test_a_management_group_is_named_by_its_display_name():
    from healthconsole.core import scopes
    root = "/providers/Microsoft.Management/managementGroups/00000000-0000-0000-0000-0000000000aa"
    names = {"00000000-0000-0000-0000-0000000000aa": "Tenant Root Group", "mg-landingzone": "Landing Zone"}
    assert scopes.label(root, names) == "Management group Tenant Root Group"  # a GUID ID adds nothing
    assert scopes.label("/providers/Microsoft.Management/managementGroups/mg-landingzone", names) == \
        "Management group Landing Zone (mg-landingzone)"
    assert scopes.label("/providers/Microsoft.Management/managementGroups/mg-other", names) == "Management group mg-other"


def test_management_group_names_come_from_the_subscriptions_ancestor_chains():
    from healthconsole.core import inventory
    from tests.conftest import FakeClient
    rows = [{"name": "mg-landingzone", "displayName": "Landing Zone"}, {"name": "x", "displayName": ""}]
    client = FakeClient(query_handlers=[("managementGroupAncestorsChain", lambda kql: rows)])
    inventory._mg_names.clear()
    assert inventory.management_group_names(client) == {"mg-landingzone": "Landing Zone"}
    inventory.management_group_names(client)
    assert sum("managementGroupAncestorsChain" in q for q in client.queries) == 1  # kept an hour
    inventory._mg_names.clear()
