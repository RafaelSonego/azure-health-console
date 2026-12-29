import pytest

from healthconsole.core import config, security, triage
from healthconsole.core.explore import aks, appinsights, workload_names as wn

AKS = "/subscriptions/s/resourceGroups/r/providers/Microsoft.ContainerService/managedClusters/c"


def test_the_failure_rule_follows_its_settings():
    counts = {"requests/count": (100, 100), "requests/failed": (8, 8), "exceptions/count": (12, 5)}
    assert appinsights.verdict(counts)[2] == ["failed", "exceptions", "exceptions_up"]  # 8 failed, 12 exceptions (2.4×)
    assert appinsights.verdict(counts, {"failed_min": 10, "exceptions_min": 13}) is None
    assert appinsights.verdict(counts, {"exceptions_percent": 300})[0] == "warning"
    lot = {"requests/count": (100, 100), "requests/failed": (25, 25)}  # 25%, 25 failed, as last week
    assert appinsights.verdict(lot)[0] == "critical"
    assert appinsights.verdict(lot, {"critical_rate_percent": 30})[0] == "warning"
    assert appinsights.verdict(lot, {"critical_failed_min": 26})[0] == "warning"
    up = {"requests/count": (100, 100), "requests/failed": (6, 4)}  # 6% against 4%: 2 points
    assert appinsights.verdict(up)[0] == "critical" and appinsights.verdict(up, {"failed_rate_points": 2})[0] == "warning"


def test_a_naming_convention_is_learned_from_the_names_not_listed():
    names = ["orders-corp-cc-api", "cart-corp-cc-api", "search-corp-cc-api", "users-corp-cc-api"]
    assert wn.common_words(names) == {"corp"}  # cc is under 3 letters, api a plumbing word
    assert wn.common_words(names[:3]) == set()  # too few names to call anything a convention
    picked = wn.app_candidates(names + ["billing-corp-cc-api"], "orders-corp")
    assert [c["app"] for c in picked] == ["orders-corp-cc-api"]  # corp, shared by all, isn't a reason
    assert wn.tokens("orders-v2-prod") == {"orders", "prod"}  # prod is no longer thrown away by a list
    found = wn.app_candidates(["orders-service", "orders-worker", "billing"], "orders-service")
    assert [a["app"] for a in found] == ["orders-service", "orders-worker"] and found[0]["score"] == 10  # same name first


def test_the_oom_cause_thresholds_are_settings():
    row = {"MemBytes": 230 * 2**20, "LimitBytes": 256 * 2**20, "NodeMemBytes": 4 * 2**30, "NodeAllocBytes": 16 * 2**30}
    assert aks.oom_cause(row)[0] == "unknown"  # 230 of 256 MiB is 89.8%: just under the 90% default
    assert aks.oom_cause(row, near_limit=0.85)[0] == "container"
    assert aks.oom_thresholds({"oom_near_limit_percent": 80, "oom_node_full_percent": 99}) == (0.8, 0.99)


def test_a_container_insights_list_says_when_it_was_cut(monkeypatch):
    def logs(client, rid, kql, span):
        if "take 1" in kql and "PodStatus" not in kql:
            return [{"x": 1}]
        if "ContainerRestartCount" in kql:
            assert "top 201 by Restarts" in kql  # one more than shown
            return [{"Namespace": "shop", "Pod": f"p{i}", "Container": "app", "Restarts": 1} for i in range(201)]
        return []
    monkeypatch.setattr(aks, "resource_logs", logs)
    out = aks.container_insights(None, AKS)
    assert len(out["restarts"]) == 200 and out["truncated"] == {"restarts": 200}


@pytest.mark.parametrize("found, listed, more", [(3, 3, False), (100, 100, False), (101, 100, False), (1000, 100, True)])
def test_a_triage_card_lists_the_worst_100_and_counts_them_all(monkeypatch, found, listed, more):
    many = [{"id": f"/r/{i}", "name": f"r{i}", "status": "warning"} for i in range(found - 1)]
    many.append({"id": "/r/last", "name": "last", "status": "critical"})  # found last, listed first
    monkeypatch.setattr(triage, "CARDS", [("failed", "Failed deployments", "", lambda *a: many)])
    card = triage.triage(None, ["s"], {}, cards={"failed"})["cards"][0]
    assert len(card["items"]) == listed and card["items"][0]["name"] == "last" and card["items"][1]["name"] == "r0"
    assert (card["found"], card["more"], card["counts"]) == (found, more, {"critical": 1, "warning": found - 1})


def test_a_triage_card_with_many_new_revisions_reads_100_and_says_how_many_it_didn_t():
    apps = [{"id": f"/subscriptions/s/r{i}", "name": f"r{i}", "type": "microsoft.app/containerapps", "properties": {}, "newest": "v2"} for i in range(130)]
    read = []

    class Client:
        def query(self, kql, subscriptions=None):
            return apps

        def api_version(self, _):
            return "x"

        def get(self, path, *a, **k):
            read.append(path)
            return {}
    _, note = triage._failed_revisions(Client(), ["s"], "", set())
    assert len(read) == triage.MAX_ITEMS and note.startswith("30 container app(s)")


def test_risky_ports_are_a_setting():
    rule = {"rule": "allow-es", "port": "9200"}
    assert security._ports(rule) == ("port(s) 9200", False)
    assert security._ports(rule, [22, 9200]) == ("Elasticsearch (9200)", True)
    assert security._ports({"port": "9449"}, [9449]) == ("port (9449)", True)  # a port without a well-known name
    assert security._ports({"ports": ["8000-8500"]}, [22, 8443]) == ("HTTPS alternate (8443)", True)
    assert config.load("/nonexistent")["security"]["risky_ports"] == list(security.RISKY_PORTS)


@pytest.mark.parametrize("value", ["22", "[0]", "[70000]", "[true]"])
def test_the_ports_setting_is_checked(value, tmp_path):
    bad = tmp_path / "c.yaml"
    bad.write_text(f"security:\n  risky_ports: {value}\n")
    with pytest.raises(config.ConfigError):
        config.load(str(bad))


def test_remember_views_is_a_general_setting_and_off_by_default():
    from healthconsole.core import config as cfg
    assert cfg.DEFAULTS["page"] == {"remember_views": False}
    assert any(section == "page" and key == "remember_views" and kind == "bool" for section, key, kind, _ in cfg.SCHEMA)
    assert cfg.load("/nonexistent")["page"]["remember_views"] is False
