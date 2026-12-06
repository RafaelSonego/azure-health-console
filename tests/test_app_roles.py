"""Apps' roles across the tenant, kept on disk (core/app_roles.py) and the pages that read them."""
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from healthconsole.core import app_roles, graph, user_access
from tests.conftest import FakeTokens
from tests.test_app_identities import (GONE, MG, OWNER, PIPE, READER, RG, SECRETS, SPS, SUB, SUB2, VAULT, VM_MI, Client,
                                       _web, assignment, levels)

GROUP, USER = "ffffffff-0000-0000-0000-000000000001", "eeeeeeee-0000-0000-0000-000000000001"
SUB3 = "33333333-3333-3333-3333-333333333333"


class Tenant(Client):
    """Three subscriptions: the platform management group's Owner shows in two of them; the third is refused."""

    def __init__(self):
        super().__init__({f"/subscriptions/{SUB}": [assignment(PIPE, OWNER, MG), assignment(PIPE, READER, RG),
                                                    assignment(USER, OWNER, f"/subscriptions/{SUB}", kind="User"),
                                                    assignment(GROUP, SECRETS, VAULT, kind="Group"),
                                                    assignment(GONE, OWNER, RG)],
                          f"/subscriptions/{SUB2}": [assignment(PIPE, OWNER, MG), assignment(VM_MI, OWNER, f"/subscriptions/{SUB2}")]},
                         refuse={f"/subscriptions/{SUB3}"})
        self.token_provider = FakeTokens()

    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        if path == "/subscriptions":
            return {"value": [{"subscriptionId": s, "displayName": n} for s, n in ((SUB, "sub-a"), (SUB2, "sub-b"), (SUB3, "sub-c"))]}
        return super().get(path, api_version, params, tolerate, timeout)


@pytest.fixture(autouse=True)
def named(monkeypatch):
    user_access._built_in.clear()
    monkeypatch.setattr(graph, "service_principals", lambda provider, ids: {i: SPS[i] for i in ids if i in SPS})
    monkeypatch.setattr(graph, "app_groups", lambda provider, object_id: [{"id": GROUP, "name": "kv-readers"}])


def snapshot():
    return app_roles.read(Tenant(), FakeTokens(), levels, [])


def test_reading_the_tenant_keeps_each_app_and_group_role_once():
    snap = snapshot()
    kept = sorted((r["principal_type"], r["role_id"], r["scope"].lower()) for r in snap["rows"])
    assert kept == sorted([("ServicePrincipal", OWNER, MG.lower()), ("ServicePrincipal", READER, RG.lower()),
                           ("Group", SECRETS, VAULT.lower()), ("ServicePrincipal", OWNER, f"/subscriptions/{SUB2}")])  # MG once, no user
    assert snap["deleted"] == 1 and snap["refused"] == [SUB3] and snap["subscriptions"] == 3
    assert snap["roles"][READER]["level"] == "reads" and snap["roles"][OWNER]["level"] == "manage_access"
    assert set(snap["principals"]) == {PIPE, VM_MI}


def test_one_apps_roles_anywhere_in_the_tenant_directly_or_through_a_group():
    from healthconsole.core import app_identities
    result = app_identities.app_access(Tenant(), FakeTokens(), SPS[PIPE], snapshot())
    roles = {(r["role"], r["scope_type"], r["via"], r["level"]) for r in result["active"]}
    assert roles == {("Owner", "management group", "", "manage_access"), ("Reader", "resource group", "", ""),
                     ("Key Vault Secrets User", "resource", "kv-readers", "credentials")}
    assert result["groups"] == [{"id": GROUP, "name": "kv-readers", "roles": 1}] and "1 subscription(s)" in result["notes"][0]


def test_the_whole_tenant_list_and_secrets_tags_come_from_the_same_roles():
    snap = snapshot()
    apps = {a["name"]: a for a in app_roles.apps(snap, "tenant-1", {SUB: "sub-a", SUB2: "sub-b"})}
    assert set(apps) == {"deploy-pipeline", "vm-1"} and apps["deploy-pipeline"]["broad"] == 1
    assert [i["level"] for i in apps["deploy-pipeline"]["items"]] == ["manage_access", "reads"]
    held = app_roles.held_by_app(snap)
    assert held[SPS[PIPE]["app_id"]] == {"subscriptions": [SUB], "scopes": 2, "level": "manage_access"}  # MG has no subscription
    assert held[SPS[VM_MI]["app_id"]]["subscriptions"] == [SUB2]


def test_a_kept_snapshot_is_served_until_stale_and_read_once_at_a_time(tmp_path):
    path, reads = tmp_path / "roles.json.gz", []

    def read():
        reads.append(1)
        time.sleep(0.05)
        return {"format": app_roles.FORMAT, "at": datetime.now(timezone.utc).isoformat(), "ignore": []}
    threads = [threading.Thread(target=app_roles.ensure, args=(path, read, 12, [])) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(reads) == 1  # the other two waited for it
    kept = app_roles.load(path)
    assert app_roles.ensure(path, read, 12, []) == kept and len(reads) == 1
    assert app_roles.is_stale(kept, 12, [], now=datetime.now(timezone.utc) + timedelta(hours=13))
    assert app_roles.is_stale(kept, 12, ["Microsoft.Support/*"])  # levelled with another ignore list
    app_roles.ensure(path, read, 12, [], force=True)
    assert len(reads) == 2


def _wait(http, job_id):
    for _ in range(200):
        job = http.get(f"/api/checks/{job_id}").get_json()
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    return job


def test_the_pages_read_the_tenants_roles_once_and_share_them(monkeypatch, tmp_path):
    pipe = SPS[PIPE]["app_id"]
    monkeypatch.setattr(graph, "all_apps", lambda provider, progress=None: {pipe: {
        "id": "o1", "app_id": pipe, "name": "deploy-pipeline", "certificates": [],
        "secrets": [{"name": "ci", "start": None, "end": "2020-01-01T00:00:00Z"}]}})
    monkeypatch.setattr(graph, "search_service_principals", lambda provider, text: [SPS[PIPE]] if text == pipe else [])
    client = Tenant()
    http = _web(client, tmp_path)
    assert http.post("/api/app-roles/export?format=md", json={}).status_code == 409  # nothing read yet
    first = http.post("/api/app-roles/apps", json={}).get_json()
    assert "apps" not in first and first["job_id"]  # nothing kept yet: read, then ask again
    _wait(http, first["job_id"])
    reads = client.call_count
    listed = http.post("/api/app-roles/apps", json={}).get_json()
    assert listed["job_id"] is None and {a["name"] for a in listed["apps"]} == {"deploy-pipeline", "vm-1"}
    assert listed["refresh_hours"] == 12 and listed["labels"]["reads"] == "Only reads"
    vm = next(a for a in listed["apps"] if a["name"] == "vm-1")
    keys = [f"{i['role_id']}|{i['scope']}|" for i in vm["items"]]
    md = http.post("/api/app-roles/export?format=md", json={"keep": [[vm["id"], keys]]}).get_data(as_text=True)
    assert "vm-1" in md and "deploy-pipeline" not in md and "across the whole tenant" in md and "Only what the filters" in md
    tenant = _wait(http, http.post("/api/secrets/tenant-apps", json={"subscriptions": [SUB]}).get_json()["job_id"])["result"]
    row = tenant["rows"][0]
    assert (row["role_level"], row["subscription_id"], row["role_in_scope"]) == ("manage_access", SUB, True)
    assert tenant["labels"]["manage_access"]  # the level pill's text
    check = _wait(http, http.post("/api/access/app", json={"app": {"app_id": pipe}}).get_json()["job_id"])["result"]
    assert {r["scope_type"] for r in check["active"]} == {"management group", "resource group", "resource"}
    assert client.call_count - reads < 10  # Secrets and the check used the kept roles, not a new read per subscription
