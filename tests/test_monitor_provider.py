"""A second monitoring tool, made up, must fit the same interface: nothing outside a provider may assume New Relic."""
from healthconsole.core import integrations
from healthconsole.core.explore import workload_detail, workload_memory as wm
from healthconsole.core.integrations import monitors
from healthconsole.core.integrations.provider import RUNTIME_MEMORY, WORKLOAD_USAGE, Provider, ProviderError
from tests.conftest import FakeClient
from tests.test_workload_memory import CLUSTER, table

QUERY = {"account": "prod-datasource", "language": "PromQL", "query": "max by (pod) (container_memory_working_set_bytes)"}


class PromTool(Provider):
    """Answers like a Grafana-style tool: PromQL, and a data source name where New Relic has an account number."""
    kind, label = "promtool", "PromTool"
    capabilities = (WORKLOAD_USAGE, RUNTIME_MEMORY)

    def workload_memory(self, cluster, namespace, kind, name):
        return {"found": False, "pods": {}, "queries": [QUERY]}

    def test(self, typed=None):
        return {"ok": True, "message": "Connected to PromTool.", "details": []}


def test_a_tools_queries_reach_the_page_with_their_own_language_and_scope():
    workload = {"cluster_id": CLUSTER, "namespace": "shop", "kind": "Deployment", "name": "api"}
    out = wm.read(FakeClient(posts={"/logs": table(["part"], [])}), workload, None, PromTool({"name": "p"}), PromTool.capabilities)
    sent = out["queries"][-1]
    assert sent["query"] == QUERY["query"] and sent["language"] == "PromQL" and "prod-datasource" in sent["label"]
    assert "PromTool has none either" in out["reason"]


def test_the_connection_test_is_the_providers_own(monkeypatch):
    monkeypatch.setitem(monitors.PROVIDERS, "promtool", PromTool)
    monkeypatch.setattr(integrations, "monitor_status", lambda monitor, typed: {"problems": []})
    saved = {"monitors": [{"name": "prom", "type": "promtool"}]}
    assert integrations.test(saved, "monitor:prom") == {"ok": True, "message": "Connected to PromTool.", "details": []}
    monkeypatch.setitem(monitors.PROVIDERS, "promtool", type("Bare", (Provider,), {"label": "Bare"}))
    assert integrations.test(saved, "monitor:prom") == {"ok": False, "message": "Bare connections can't be tested here yet."}


def test_every_provider_is_offered_and_nothing_else():
    assert integrations.SUPPORTED_MONITORS == set(monitors.PROVIDERS)


def test_the_base_provider_answers_nothing_it_wasnt_built_for():
    bare = Provider({"name": "x"})
    assert bare.capabilities == () and bare.named("api", []) == []
    try:
        bare.test()
    except ProviderError as error:
        assert "can't be tested here yet" in str(error)
    else:
        raise AssertionError("the base provider claimed a working connection")


def test_workload_history_shows_the_tools_own_queries():
    tool = PromTool({"name": "p"})
    tool.workload_usage = lambda cluster, namespace, kind, name: {"found": False, "containers": [], "queries": [QUERY]}
    workload = {"cluster_id": CLUSTER, "namespace": "shop", "kind": "Deployment", "name": "api"}
    out = workload_detail.history(FakeClient(posts={"/logs": table(["Container"], [])}), workload, {}, tool, PromTool.capabilities)
    sent = out["usage"]["queries"][-1]
    assert sent["language"] == "PromQL" and sent["query"] == QUERY["query"]
