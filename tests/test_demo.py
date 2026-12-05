"""The demo's fake Azure answers the console's own reads through the real ArmClient: a console query it can no longer
answer fails here, not first in front of someone opening the demo."""
import json

import pytest

from demo import fake_azure, kql, scenario
from healthconsole.core import inventory
from healthconsole.core.arm import ArmClient
from healthconsole.core.explore import aks


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(fake_azure, "STATE", tmp_path)
    monkeypatch.setattr(fake_azure, "UNKNOWN_LOG", tmp_path / "unknown-calls.log")
    return ArmClient(fake_azure.FakeTokenProvider(), session=fake_azure.FakeAzureSession())


def unknown(tmp_path):
    log = tmp_path / "unknown-calls.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_identity_is_the_demo_user(client):
    assert client.identity.name == scenario.USER_NAME
    assert client.identity.tenant_id == scenario.TENANT_ID


def test_browse_lists_the_demo_resource_group(client, tmp_path):
    listed = inventory.list_resources(client, [(scenario.SUBSCRIPTION_ID, scenario.RG)])
    names = {r["name"] for r in listed["resources"]}
    assert {"demo-shop-aks", "demo-shop-logs", "demo-shop-vnet", "demoshopacr", "demo-shop-kv"} <= names
    assert unknown(tmp_path) == []


def test_pools_and_node_vms_match_the_kind_cluster(client, tmp_path):
    pools = aks.pool_profiles(client, scenario.CLUSTER_ID)
    assert set(pools) == set(scenario.POOLS)
    assert pools["web"] == {"autoscale": True, "min": 5, "max": 22, "count": 10, "vm_size": "Standard_D32ds_v5",
                            "mode": "User", "stopped": False}
    vms = aks.node_vms(client, scenario.CLUSTER_ID)
    assert set(vms) == {name for _pool, name in scenario.node_names()}
    assert unknown(tmp_path) == []


def test_one_node_is_on_a_degraded_host_with_a_redeploy_date_ahead(client):
    found = aks.host_events(client, scenario.CLUSTER_ID)
    assert found["available"] and found["read"] == 39 and found["failed"] == 0
    (name, entry), = found["nodes"].items()
    (event,) = entry["events"]
    assert event["title"] == "Degraded performance detected" and event["count"] == 4
    assert event["deadline"] and not event["deadline_passed"]


def test_an_unknown_request_is_logged_and_answered_empty(client, tmp_path):
    assert client.get(f"{scenario.SUB}/providers/Microsoft.Web/sites", "2024-04-01") == {"value": []}
    assert client.query("Resources | summarize count() by type") == []
    logged = unknown(tmp_path)
    assert [entry["method"] for entry in logged] == ["GET", "POST"]
    assert logged[1]["kql"] == "Resources | summarize count() by type"


def test_kql_where_extend_project_and_mv_expand():
    rows = [{"name": "a", "type": "X/Y", "properties": {"subnets": [{"name": "s1"}, {"name": "s2"}], "n": "3"}},
            {"name": "b", "type": "x/z", "properties": {"subnets": [], "n": None}}]
    stages = kql.split_pipes("Resources | where type =~ 'x/y' or tolower(name) in (dynamic(['b']))"
                             " | extend n = toint(properties.n) | mv-expand s = properties.subnets"
                             " | project name, subnet = tostring(s.name), n, label = strcat(name, '/', coalesce(s.name, '-'))")[1:]
    assert kql.run(rows, stages) == [{"name": "a", "subnet": "s1", "n": 3, "label": "a/s1"},
                                     {"name": "a", "subnet": "s2", "n": 3, "label": "a/s2"}]
    with pytest.raises(kql.Unsupported):
        kql.run(rows, ["summarize count() by type"])
