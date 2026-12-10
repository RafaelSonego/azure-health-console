from healthconsole.core import triage
from healthconsole.core.arm import ArmError
from healthconsole.core.model import CRITICAL, WARNING

from tests.conftest import SUB, FakeClient, rid

CLUSTER = rid("apps-rg", "Microsoft.ContainerService/managedClusters", "shop-aks")
NODES = "mc_apps-rg_shop-aks_canadacentral"


def _cluster(**extra):
    return {"id": CLUSTER, "name": "shop-aks", "type": "microsoft.containerservice/managedclusters", "resourceGroup": "apps-rg",
            "subscriptionId": SUB, "power": "Running", "state": "Succeeded", "poolsAtMax": [], "nodeGroup": NODES, **extra}


def _machines(state):
    target = f"/subscriptions/{SUB}/resourcegroups/{NODES}/providers/microsoft.compute/virtualmachinescalesets/aks-gpu-41909627-vmss"
    return [{"target": target, "state": state, "since": "2026-12-09T17:21:57Z", "subscriptionId": SUB, "resourceGroup": NODES}]


def _client(health):
    asked = []

    def read_health(kql):
        asked.append(kql)
        if isinstance(health, Exception):
            raise health
        return health
    return FakeClient(query_handlers=[("availabilitystatuses", read_health),
                                      ("managedclusters", lambda kql: [_cluster()])]), asked


def test_a_pool_whose_machines_are_unavailable_makes_a_running_cluster_critical():
    """The cluster's own record said Running while its only GPU node was gone: Resource Health of the pool's scale set
    is what showed it, on the resource's page only."""
    client, asked = _client(_machines("Unavailable"))
    items, note, facts = triage._aks(client, [SUB], "", {})
    assert [i["status"] for i in items] == [CRITICAL] and note is None and facts == {"clusters": 1}
    assert items[0]["detail"] == "node pool gpu: its machines are unavailable since 2026-12-09 17:21 UTC"
    assert f'"{NODES}"' in asked[0]  # only the clusters' own node resource groups


def test_degraded_machines_are_a_warning_and_healthy_ones_list_nothing():
    items, _, _ = triage._aks(_client(_machines("Degraded"))[0], [SUB], "", {})
    assert [i["status"] for i in items] == [WARNING]
    assert triage._aks(_client([])[0], [SUB], "", {})[0] == []


def test_the_card_still_shows_when_resource_health_can_t_be_read():
    items, note, _ = triage._aks(_client(ArmError("Forbidden"))[0], [SUB], "", {})
    assert items == [] and "couldn't be read from Resource Health: Forbidden" in note
