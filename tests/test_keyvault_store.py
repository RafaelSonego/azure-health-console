import os
import stat
import time
from datetime import datetime, timedelta, timezone

from healthconsole.core import checks, keyvault_store
from healthconsole.core.arm import AccessDenied
from tests.conftest import SUB, FakeClient, rid

DAY = 86400


def vault(name):
    return {"id": rid("rg", "Microsoft.KeyVault/vaults", name), "name": name, "resourceGroup": "rg", "subscriptionId": SUB}


def secret(name, days):
    return {"name": name, "properties": {"contentType": None, "value": "never-kept",
                                         "attributes": {"enabled": True, "exp": int(time.time()) + days * DAY}}}


class Clock:
    def __init__(self):
        self.at = datetime.now(timezone.utc)

    def __call__(self):
        return self.at


def client_for(lists, read):
    """Vaults a (1 secret) and big (3 secrets); `read` records each vault's secrets list as it's read."""
    def secrets(name):
        def answer(params):
            read.append(name)
            return {"value": lists[name]}
        return answer
    gets = {f"/vaults/{name}/secrets": secrets(name) for name in lists}
    gets.update({f"/vaults/{name}/keys": {"value": []} for name in lists})
    return FakeClient(query_handlers=[("microsoft.keyvault/vaults", lambda q: [vault(n) for n in lists])], gets=gets)


def test_kept_lists_are_used_until_they_are_due_and_rescan_reads_them_all(tmp_path):
    lists = {"a": [secret("one", 40)], "big": [secret("x", 40), secret("y", 40), secret("z", 2)]}
    read, clock = [], Clock()
    path = keyvault_store.path_for(tmp_path, "T", "Me")
    client = client_for(lists, read)

    def scan(force=False):
        store = keyvault_store.VaultStore(path, 3, now=clock)
        return checks.keyvault_scan(client, [SUB], 30, store=store, force=force)

    first = scan()
    assert sorted(read) == ["a", "big"] and first["kept"] == {"vaults": 0, "oldest": None, "read": 2, "refresh_hours": 3}
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and b"never-kept" not in path.read_bytes()
    read.clear()
    clock.at += timedelta(hours=2)
    second = scan()
    assert read == [] and second["kept"]["vaults"] == 2 and len(second["rows"]) == 4  # nothing read: all kept
    clock.at += timedelta(hours=2)  # 4 h old: due again, the busiest vault first
    scan()
    assert read == ["big", "a"]
    read.clear()
    scan(force=True)
    assert sorted(read) == ["a", "big"]


def test_a_kept_list_is_judged_against_today_not_the_day_it_was_read(tmp_path):
    path = keyvault_store.path_for(tmp_path, "t", "me")
    store = keyvault_store.VaultStore(path, 3)
    store.put(vault("a")["id"], {"secrets": [secret("soon", 2)]}, [])
    store.save()
    from healthconsole.core.explore import keyvault
    entry = keyvault_store.VaultStore(path, 3).get(vault("a")["id"])
    later = datetime.now(timezone.utc) + timedelta(days=5, hours=-1)  # whole days round down, as everywhere
    item = keyvault.judge(entry["listed"], entry["errors"], now=later)["secrets"][0]
    assert item["status"] == "critical" and item["note"] == "expired 3 days ago"


def test_a_failed_list_is_not_kept_and_two_scans_keep_each_others_vaults(tmp_path):
    path = keyvault_store.path_for(tmp_path, "t", "me")

    def refused(params):
        raise AccessDenied("/vaults/a/secrets", "no access")

    client = FakeClient(query_handlers=[("microsoft.keyvault/vaults", lambda q: [vault("a")])],
                        gets={"/vaults/a/secrets": refused, "/vaults/a/keys": {"value": []}})
    result = checks.keyvault_scan(client, [SUB], 30, store=keyvault_store.VaultStore(path, 3))
    assert result["errors"] and keyvault_store.VaultStore(path, 3).get(vault("a")["id"]) is None
    one, two = keyvault_store.VaultStore(path, 3), keyvault_store.VaultStore(path, 3)
    one.put(vault("b")["id"], {"secrets": []}, [])
    two.put(vault("c")["id"], {"secrets": []}, [])
    one.save()
    two.save()
    kept = keyvault_store.VaultStore(path, 3)
    assert kept.get(vault("b")["id"]) and kept.get(vault("c")["id"])


def test_the_kept_list_is_published_first_then_vaults_as_they_finish(tmp_path):
    lists = {"a": [secret("one", 40)], "big": [secret("x", 40)]}
    read, clock = [], Clock()
    path = keyvault_store.path_for(tmp_path, "t", "me")
    client = client_for(lists, read)
    checks.keyvault_scan(client, [SUB], 30, store=keyvault_store.VaultStore(path, 3, now=clock))
    clock.at += timedelta(hours=4)
    published = []
    checks.keyvault_scan(client, [SUB], 30, store=keyvault_store.VaultStore(path, 3, now=clock), publish=published.append)
    assert published and len(published[0]["rows"]) == 2  # the kept list before any vault was read again


def test_bench_and_readiness_keep_nothing(tmp_path):
    read = []
    client = client_for({"a": [secret("one", 40)]}, read)
    result = checks.keyvault_scan(client, [SUB], 30)
    assert "kept" not in result and read == ["a"]
