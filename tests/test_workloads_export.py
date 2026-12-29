from datetime import datetime, timezone

from flask import Flask

from healthconsole.core import config, tables
from healthconsole.core.explore import aks, workload_memory, workloads_export
from healthconsole.web import create_blueprint
from tests.test_workload_memory import CLUSTER, FakeClient

K = {"available": True,
     "workload_rows": [
         {"namespace": "shop", "workload": "Deployment/api", "kind": "Deployment", "desired": 12, "ready": 12, "severity": "HIGH",
          "findings": 2, "memory_of_request": 64, "runtime_caps": [{"runtime": "Java", "cap_mib": 3072, "of_limit": 75}]},
         {"namespace": "shop", "workload": "Deployment/web", "kind": "Deployment", "desired": 1, "ready": 1, "severity": None,
          "findings": 0, "memory_of_request": None, "runtime_caps": []},
         {"namespace": "shop", "workload": "CronJob/nightly", "kind": "CronJob", "desired": None, "ready": None, "severity": None,
          "findings": 0}],
     "hpas": [{"namespace": "shop", "workload": "Deployment/api", "name": "api-hpa", "min": 4, "max": 12, "current": 12,
               "at_max": "not held", "at_max_since": None},
              {"namespace": "shop", "workload": "Deployment/web", "name": "web-hpa", "min": 1, "max": 1, "current": 1,
               "at_max": "fixed", "at_max_since": None}],
     "rollouts": [{"namespace": "shop", "workload": "Deployment/api", "at": "2026-11-28T10:00:00Z", "revision": 7}]}
WEEK = {"found": True, "source": "New Relic", "workloads": [{"namespace": "shop", "workload": "api", "restarts": 215, "oom_pods": 30,
                                                             "max_of_limit": 71}],
        "hpas": [{"namespace": "shop", "hpa": "api-hpa", "at_max_percent": 32}],
        "queries": [{"label": "New Relic, account 1", "language": "NRQL", "query": "SELECT max(x)\nFROM K8sHpaSample"}]}


def test_one_row_per_workload_with_why_it_sits_at_its_max():
    md = tables.to_markdown(workloads_export.to_doc(CLUSTER, K, WEEK, now=datetime(2026, 11, 28, 16, 0, tzinfo=timezone.utc)))
    assert md.startswith("# Workloads shop-aks") and "read 2026-11-28 16:00 UTC" in md
    assert ("| shop | Deployment | api | 12/12 | 4–12 | 12 | at its maximum; its metrics ask for no more | 2026-11-28T10:00:00Z rev 7 |"
            in md)
    assert "| shop | Deployment | web | 1/1 | 1–1 | 1 | fixed size (min = max) | – |" in md
    assert "| shop | api | 12 of 12 | 32% | 64% | 71% | 215 | 30 | Java 75% of limit |" in md
    assert "| shop | web | 1 of 1 | – | – | – | – | – | none in its spec |" in md
    assert "| shop | nightly |" not in md  # CronJobs have no Memory & scaling row, as on the page
    assert "The last 7 days from New Relic." in md and "SELECT max(x) FROM K8sHpaSample" in md


def test_without_the_kubernetes_api_the_file_says_why_it_has_no_rows():
    md = tables.to_markdown(workloads_export.to_doc(CLUSTER, {"available": False, "reason": "not reachable (VPN?)"},
                                                     {"found": False, "reason": "Container Insights has none."}))
    assert "Kubernetes API not read: not reachable (VPN?)." in md and "No 7-day source: Container Insights has none." in md


def test_the_route_reads_the_cluster_again_and_returns_each_format(monkeypatch):
    seen = {}
    monkeypatch.setattr(aks, "workloads", lambda client, cluster, include_system=False, **k: (seen.update(system=include_system),
                                                                                               {"kubernetes": K})[1])
    monkeypatch.setattr(workload_memory, "cluster_week", lambda *a: WEEK)
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), config.load("/nonexistent"), authorize=lambda: None))
    web = app.test_client()
    got = web.get("/api/explore/workloads/export", query_string={"id": CLUSTER, "format": "md", "system": "1"})
    assert got.status_code == 200 and b"# Workloads shop-aks" in got.data and seen == {"system": True}
    assert web.get("/api/explore/workloads/export", query_string={"id": CLUSTER, "format": "pdf"}).data.startswith(b"%PDF")
    assert b"Namespace,Kind,Workload" in web.get("/api/explore/workloads/export", query_string={"id": CLUSTER, "format": "csv"}).data
    assert web.get("/api/explore/workloads/export", query_string={"id": "/subscriptions/x", "format": "md"}).status_code == 400

def test_the_file_has_the_page_s_one_status_and_the_broken_workload_first():
    k = {**K, "workload_rows": [*K["workload_rows"][1:], {**K["workload_rows"][0], "setup": 3}]}
    groups = [{"namespace": "shop", "workload": "Deployment/api", "severity": "HIGH", "signals": [{"severity": "HIGH", "text": "OOM-killed"}]}]
    md = tables.to_markdown(workloads_export.to_doc(CLUSTER, k, WEEK, groups))
    api, web = (md.index(f"| shop | Deployment | {n} |") for n in ("api", "web"))
    assert api < web and "critical | OOM-killed | 3 |" in md[api:web] and "healthy | – | 0 |" in md[web:]
