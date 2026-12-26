from datetime import datetime, timezone

from flask import Flask

from healthconsole.core import config, tables
from healthconsole.core.explore import workload_detail, workload_export, workload_memory
from healthconsole.web import create_blueprint
from tests.test_workload_memory import CLUSTER, FakeClient

GIB = 2**30
WORKLOAD = {"cluster_id": CLUSTER, "namespace": "shop", "kind": "Deployment", "name": "api"}
DETAIL = {"available": True, "source": "Kubernetes API", "last_rollout": "2026-10-29T04:03:53Z",
          "overview": {"ready": 20, "desired": 20, "updated": 20, "revision": "7", "strategy": {"type": "RollingUpdate"},
                       "service_account": "api-sa", "images": ["acr/api:1.2"]},
          "findings": [{"severity": "MEDIUM", "problem": "Memory 812Mi is above the request 768Mi", "container": "app",
                        "why": "evicted first", "action": "Raise the memory request."}],
          "hpa": {"name": "api-hpa", "min": 13, "max": 20, "current": 20, "decides": "memory", "wants": 26, "limited": True,
                  "at_max_since": "2026-11-09T06:50:28Z", "at_max": "held", "last_scale": "2026-11-09T06:50:28Z",
                  "metrics": [{"resource": "memory", "type": "Utilization", "target": 70, "current": 120, "asks": 26}],
                  "conditions": [{"type": "ScalingLimited", "status": "True", "reason": "TooManyReplicas",
                                  "message": "the desired replica count is more than the maximum", "lastTransitionTime": "2026-11-09T06:50:28Z"}]},
          "containers": [{"name": "app", "cpu": {"request": 8000, "limit": 9500, "used": 400, "of_request": 5},
                          "memory": {"request": 4096, "limit": 10240, "used": 4915, "of_request": 120, "of_limit": 48}}],
          "usage_live": True, "pods": [{"pod": "api-1", "node": "n1", "pool": "user", "zone": "1", "phase": "Running", "ready": 1,
                                        "containers": 1, "restarts": 0, "started": "2026-11-09T06:51:00Z",
                                        "use": {"cpu": {"used": 900, "request": 500, "limit": None},
                                                "memory": {"used": 1024, "request": None, "limit": None}}}]}
HISTORY = {"usage": {"found": True, "source": "New Relic", "reason": "",
                     "containers": [{"container": "app", "cpu": {"p95": 0.408, "p99": 0.785, "max_7d": 1.89, "max_30d": 6.68},
                                     "memory": {"p95": 4.96 * GIB, "p99": 5.06 * GIB, "max_7d": 6.847 * GIB, "max_30d": 6.847 * GIB}}],
                     "queries": [{"label": "New Relic, account 1", "language": "NRQL", "query": "SELECT max(memoryWorkingSetBytes)\nFROM x"}]},
           "needed": {"memory": {"peak": 6.847 * GIB, "basis": "30-day max", "target": 70, "need": 6.847 * GIB / 0.7}},
           "runtime": {"found": True, "app": "api-prod", "source": "New Relic", "heap_used": 1008, "heap_max": 8192, "heap_committed": 2048,
                       "non_heap_used": 522, "process": 2623, "heap_daily": [["d1", 961], ["d2", 999]], "queries": []}}
MEMORY = {"found": True, "source": "New Relic", "median_growth_mib_h": 1.1,
          "pods": [{"pod": "api-1", "started": "2026-11-21T16:00:00Z", "before_window": True, "now_mib": 4935, "peak_mib": 5673,
                    "growth_mib_h": 2.3, "restarts": 0, "oom": 0}],
          "queries": [{"label": "New Relic, account 1", "language": "NRQL", "query": "SELECT average(memoryWorkingSetBytes) …"}]}


def test_the_export_carries_every_tabs_numbers_as_the_page_shows_them():
    md = tables.to_markdown(workload_export.to_doc(WORKLOAD, DETAIL, HISTORY, MEMORY, now=datetime(2026, 11, 28, 16, 0, tzinfo=timezone.utc)))
    assert md.startswith("# Deployment shop/api") and "read 2026-11-28 16:00 UTC" in md
    assert "| 20 of 20 (20 on the latest version) |" in md
    assert "| At its maximum | held there by its metrics since 2026-11-09T06:50:28Z |" in md
    assert "Memory 812Mi is above the request 768Mi (container app)" in md
    assert "| memory | 70% of request | 120% | 26 |" in md
    assert "| app | 8.00 cores | 9.50 cores | 400m (5% of request) | 4.00 GiB | 10.00 GiB | 4.80 GiB (120% of request, 48% of limit) |" in md
    assert "| api-1 | 900m (180% of request) | 1.00 GiB (no request or limit) |" in md
    assert "0.785 cores" in md and "6.85 GiB" in md and "6.68 cores" in md  # raw maxima, as New Relic reads them
    assert "| memory | 6.85 GiB (30-day max) | 70% | 9.78 GiB |" in md
    assert "| Heap max | 8.00 GiB |" in md and "961 MiB to 999 MiB" in md
    assert "| api-1 | before these 7 days | 4.82 GiB | 5.54 GiB | +2.3 MiB/h | 0 | 0 |" in md
    assert "| New Relic, account 1 | NRQL | SELECT max(memoryWorkingSetBytes) FROM x |" in md  # one line per query


def test_the_route_reads_like_the_tabs_and_works_without_the_kubernetes_api(monkeypatch):
    seen = {}
    monkeypatch.setattr(workload_detail, "read", lambda *a, **k: DETAIL)
    monkeypatch.setattr(workload_detail, "history", lambda client, w, targets, *a: (seen.update(targets=targets), HISTORY)[1])
    monkeypatch.setattr(workload_memory, "read", lambda client, w, rollout, *a: (seen.update(rollout=rollout), MEMORY)[1])
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), config.load("/nonexistent"), authorize=lambda: None))
    web = app.test_client()
    args = {"cluster": CLUSTER, "namespace": "shop", "kind": "Deployment", "workload": "api", "format": "md"}
    got = web.get("/api/workload/export", query_string=args)
    assert got.status_code == 200 and b"# Deployment shop/api" in got.data and ".md" in got.headers["Content-Disposition"]
    assert seen == {"targets": {"memory": 70}, "rollout": "2026-10-29T04:03:53Z"}  # the HPA's targets and the last rollout, as the page passes them
    monkeypatch.setattr(workload_detail, "read", lambda *a, **k: {"available": False, "reason": "The API server isn't reachable (VPN?)."})
    seen.clear()
    off = web.get("/api/workload/export", query_string=args)  # off the network: the monitoring parts still come out
    assert off.status_code == 200 and b"Not read: The API server isn't reachable (VPN?)." in off.data
    assert b"6.85 GiB" in off.data and b"before these 7 days" in off.data and b"## Workload" not in off.data
    assert seen == {"targets": {}, "rollout": None}  # no HPA targets or rollout without the API, and nothing made up
    monkeypatch.setattr(workload_detail, "read", lambda *a, **k: DETAIL)
    assert web.get("/api/workload/export", query_string={**args, "format": "pdf"}).data.startswith(b"%PDF")
