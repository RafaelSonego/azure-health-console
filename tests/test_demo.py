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
    assert set(pools) == set(scenario.POOLS) | {scenario.KIND_POOL}  # the kind worker's pool too
    assert pools["web"] == {"autoscale": True, "min": 5, "max": 22, "count": 10, "vm_size": "Standard_D32ds_v5",
                            "mode": "User", "stopped": False}
    vms = aks.node_vms(client, scenario.CLUSTER_ID)
    assert set(vms) == {name for _pool, name in scenario.node_names()} | {scenario.KIND_NODE}
    assert unknown(tmp_path) == []


def test_one_node_is_on_a_degraded_host_with_a_redeploy_date_ahead(client):
    found = aks.host_events(client, scenario.CLUSTER_ID)
    assert found["available"] and found["read"] == 40 and found["failed"] == 0
    here = {n: e for n, e in found["nodes"].items() if not e["gone"]}
    (entry,) = here.values()
    (event,) = entry["events"]
    assert event["title"] == "Degraded performance detected" and event["count"] == 4
    assert event["deadline"] and not event["deadline_passed"]
    (gone,) = [e for e in found["nodes"].values() if e["gone"]]  # a node its pool already replaced
    assert [e["title"] for e in gone["events"]][0] == "Redeploying due to host failure"


def test_the_degraded_nodes_scale_set_shows_its_health_day_by_day(client):
    from healthconsole.core.explore import vmss
    node = [v for vs in scenario.NODE_INSTANCES.values() for v in vs][scenario.DEGRADED_NODE_INDEX]
    out = vmss.health(client, node["id"].rsplit("/virtualMachines/", 1)[0])
    assert out["errors"] == [] and all(r["power"] == "running" and r["health"] == "Available" for r in out["instances"])
    assert len(out["gone"]) == 1 and out["gone"][0]["azure"][0]["title"] == "Redeploying due to host failure"
    assert any(d["worst"] == "critical" for d in out["history"])


def test_an_unknown_request_is_logged_and_answered_empty(client, tmp_path):
    assert client.get(f"{scenario.SUB}/providers/Microsoft.Web/sites", "2024-04-01") == {"value": []}
    assert client.query("Resources | join kind=inner (Resources) on id") == []
    logged = unknown(tmp_path)
    assert [entry["method"] for entry in logged] == ["GET", "POST"]
    assert logged[1]["kql"] == "Resources | join kind=inner (Resources) on id"


def test_kql_where_extend_project_and_mv_expand():
    rows = [{"name": "a", "type": "X/Y", "properties": {"subnets": [{"name": "s1"}, {"name": "s2"}], "n": "3"}},
            {"name": "b", "type": "x/z", "properties": {"subnets": [], "n": None}}]
    stages = kql.split_pipes("Resources | where type =~ 'x/y' or tolower(name) in (dynamic(['b']))"
                             " | extend n = toint(properties.n) | mv-expand s = properties.subnets"
                             " | project name, subnet = tostring(s.name), n, label = strcat(name, '/', coalesce(s.name, '-'))")[1:]
    assert kql.run(rows, stages) == [{"name": "a", "subnet": "s1", "n": 3, "label": "a/s1"},
                                     {"name": "a", "subnet": "s2", "n": 3, "label": "a/s2"}]
    with pytest.raises(kql.Unsupported):
        kql.run(rows, ["join kind=inner (Resources) on id"])
    assert kql.run(rows, ["mv-expand s = properties.subnets", "summarize subnets = count(), named = make_set_if(s.name, s.name != 's2') by name"]) \
        == [{"name": "a", "subnets": 2, "named": ["s1"]}]  # b has no subnet: mv-expand drops it, as Azure's does


def test_triage_has_a_fired_alert_and_a_failed_deployment_to_show(client, tmp_path):
    from healthconsole.core import triage
    options = {"critical_max_severity": 1, "warning_max_severity": 2, "alert_hours": 24}
    (alert,) = triage._alerts(client, [scenario.SUBSCRIPTION_ID], "", options)
    assert alert["id"] == scenario.CLUSTER_ID and alert["status"] == "critical" and alert["names"] == ["Pods restarting in shop-demo"]
    (failed,) = triage._failed(client, [scenario.SUBSCRIPTION_ID], "", options)
    assert failed["name"] == "demo-shop-ingress-ip" and failed["detail"] == "provisioningState Failed"
    assert unknown(tmp_path) == []


def test_kql_times_compare_as_text():
    rows = [{"at": "2026-01-01T00:00:00Z"}, {"at": kql._iso(kql.datetime.now(kql.timezone.utc))}]
    assert kql.run(rows, ["where todatetime(at) > ago(1d)", "extend sev = toint(substring('Sev2', 3))"]) == [{**rows[1], "sev": 2}]


def test_the_link_check_crawls_each_demo_resource_once_and_one_node_scale_set():
    from demo import linkcheck, scenario
    pages, ids = linkcheck.browse_routes()
    assert pages == [f"#/resource-group?rg={scenario.SUBSCRIPTION_ID}/{scenario.RG}", f"#/subscription?id={scenario.SUBSCRIPTION_ID}"]
    assert scenario.CLUSTER_ID in ids and len(ids) == len(set(ids))
    assert sum("virtualmachinescalesets" in i.lower() for i in ids) == 1  # every pool's set has the same tabs
