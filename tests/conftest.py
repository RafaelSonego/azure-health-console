import os
import tempfile

# Tests talk to the public cloud whatever `az cloud set` says on this machine (core/clouds.py reads it at import).
os.environ["AZURE_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ahc-test-az-")
from datetime import datetime, timedelta, timezone

import pytest

from healthconsole.core import config, cost_store, status_feed
from healthconsole.core.arm import AccessDenied
from healthconsole.core.credentials import Identity

REAL_FETCH_XML = status_feed.fetch_xml  # for the tests of the fetch itself
EMPTY_FEED = b'<?xml version="1.0"?><rss version="2.0"><channel><title>Azure Status</title></channel></rss>'


@pytest.fixture(autouse=True)
def no_status_feed(monkeypatch):
    """No test reads the real Azure status feed: an empty one, and a fresh cache, unless a test swaps it."""
    status_feed._cache.clear()
    monkeypatch.setattr(status_feed, "fetch_xml", lambda session=None: EMPTY_FEED)
    yield
    status_feed._cache.clear()


@pytest.fixture(autouse=True)
def cost_store_in_tmp(tmp_path, monkeypatch):
    """No test writes a cost store into the real cache folder, and no fill outlives its test."""
    monkeypatch.setitem(config.DEFAULTS, "cache_dir", str(tmp_path / "cache"))
    yield
    cost_store.reset()


SUB = "11111111-1111-1111-1111-111111111111"


def rid(rg, provider_type, name):
    return f"/subscriptions/{SUB}/resourceGroups/{rg}/providers/{provider_type}/{name}"


def metric_answer(by_metric, aggregation="average"):
    """A GET handler for Azure Monitor metrics: {metric: {series label: [values]}}, one series per label."""
    def answer(params):
        series = by_metric.get(params["metricnames"], {})
        return {"value": [{"unit": "Percent", "timeseries": [
            {"metadatavalues": [{"value": label}] if label else [],
             "data": [{"timeStamp": f"2026-12-15T10:{i:02d}:00Z", aggregation: v, params["aggregation"].lower(): v}
                      for i, v in enumerate(values)]} for label, values in series.items()]}]} if series else {}
    return answer


def timed_metrics(by_key, dims=("StatusCode", "ActivityName")):
    """A GET handler for Azure Monitor: {(metric, grain): {tuple of `dims` values, or "": [values]}}, the last point
    the newest; `dims` is the names, or {(metric, grain): names} when they differ. A key may add the $filter,
    (metric, grain, filter), to tell apart reads of one metric at one grain."""
    def answer(params):
        now = datetime.now(timezone.utc)
        wanted = (params["metricnames"], params["interval"], params.get("$filter"))
        wanted = wanted if wanted in by_key else wanted[:2]
        step = 60 if params["interval"] == "PT1H" else 5
        names = dims.get(wanted, ()) if isinstance(dims, dict) else dims
        return {"value": [{"timeseries": [
            {"metadatavalues": [{"name": {"value": n}, "value": v} for n, v in zip(names, k)] if k else [],
             "data": [{"timeStamp": (now - timedelta(minutes=step * (len(v) - 1 - i))).isoformat(),
                       params["aggregation"].lower(): x} for i, x in enumerate(v)]}
            for k, v in by_key.get(wanted, {}).items()]}]}
    return answer


def details_tab(row, gets, refuse=(), queries=(), posts=None, client_out=None, **settings):
    """A resource's Details tab as {section title: section} and its errors: `gets` maps a path marker to its answer
    (most specific first), `refuse` the markers whose read answers 403, `queries` more (KQL marker, handler) pairs,
    `posts` the read POSTs' answers; `client_out` (a list) receives the fake client; `settings` go to details()."""
    from healthconsole.core.explore import details

    def answer(value, marker):
        def read(params=None):
            if marker in refuse:
                raise AccessDenied(f"{marker}: needs Reader")
            return value(params) if callable(value) else value
        return read
    client = FakeClient([row], {m: answer(v, m) for m, v in gets.items()},
                        query_handlers=[("tolower(id) ==", lambda kql: [row]), *queries], posts=posts)
    if client_out is not None:
        client_out.append(client)
    out = details.details(client, row["id"], **settings)
    return {s["title"]: s for s in out["sections"]}, out["errors"]


def series(*rows):
    """[(dims, values)] as Azure Monitor's timeseries."""
    return [{"metadatavalues": [{"name": {"value": k}, "value": v} for k, v in dims.items()],
             "data": [{"timeStamp": f"2026-12-17T10:{i:02d}:00Z", "average": v, "total": v} for i, v in enumerate(values)]}
            for dims, values in rows]


def monitor(metrics, asked=None):
    """A FakeClient GET answer for Azure Monitor: `metrics` {(metric, $filter): series(...)}; `asked` records each ask."""
    def answer(params):
        if asked is not None:
            asked.append((params["metricnames"], params.get("$filter"), params.get("top")))
        found = metrics.get((params["metricnames"], params.get("$filter")))
        return {"value": [{"name": {"value": params["metricnames"]}, "timeseries": found}]} if found else {}
    return answer


def facts_of(section):
    return {f["label"]: (f["value"], f["status"]) for f in section["facts"]}


class FakeTokens:
    identity = Identity("oid-1", "tester@example.com", "tenant-1")

    def get_token(self, scope=None):
        return "token"


class FakeClient:
    """Answers Resource Graph queries from a table of rows and GETs from a dict."""

    def __init__(self, resources=(), gets=None, query_handlers=None, posts=None):
        self.resources = {r["id"].lower(): r for r in resources}
        self.gets = gets or {}
        self.posts = posts or {}
        self.query_handlers = query_handlers or []
        self.queries = []
        self.posted = []
        self.call_count = 0
        self.identity = FakeTokens.identity

    def query(self, kql, subscriptions=None, limit=None):
        self.call_count += 1
        self.queries.append(kql)
        for marker, handler in self.query_handlers:
            if marker in kql:
                return handler(kql)
        if "tolower(id) in" in kql:
            return [row for key, row in self.resources.items() if f'"{key}"' in kql]
        if "tostring(properties) contains" in kql:
            target = kql.split("contains ")[1].split('"')[1]
            return [row for row in self.resources.values() if target in str(row).lower()]
        return []

    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        self.call_count += 1
        for marker, value in self.gets.items():
            if marker in path:
                return value(params) if callable(value) else value
        return None

    def get_paged(self, path, api_version, params=None, timeout=None):
        return (self.get(path, api_version, params) or {}).get("value", [])

    def get_pages(self, path, api_version, params=None, max_pages=10, timeout=None):
        return self.get_paged(path, api_version, params), False

    def post(self, path, api_version, body, cache=True, params=None, timeout=None):
        self.call_count += 1
        self.posted.append((path, body, params))
        self.post_timeouts = [*getattr(self, "post_timeouts", []), timeout]
        for marker, value in self.posts.items():
            if marker in path:
                return value(body) if callable(value) else value
        return {}

    def api_version(self, resource_id):
        return "2024-01-01"


@pytest.fixture
def fake_client():
    return FakeClient


@pytest.fixture(autouse=True)
def _no_real_log_folder(tmp_path, monkeypatch):
    """No test may write the console's log under the real home folder: the default points at this test's tmp."""
    from healthconsole.core import config, eventlog
    monkeypatch.setitem(config.DEFAULTS, "logs", {"dir": str(tmp_path / "default-logs"), "keep_days": 30})
    yield
    eventlog.configure(None)


@pytest.fixture(autouse=True)
def _fresh_detector_answers():
    """Detector answers are kept for 10 minutes across calls: none may leak from one test into another."""
    from healthconsole.core import health
    from healthconsole.core.explore import detectors
    detectors._results.clear()
    health._unsupported.clear()
    yield
    detectors._results.clear()
