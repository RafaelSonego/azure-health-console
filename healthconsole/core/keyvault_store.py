"""Each Key Vault's secret, key and certificate list (names, expiry dates and content types; never values) kept on
this machine like the app roles store: one file per tenant and sign-in, each vault with the time it was read. A
vault older than `secrets.refresh_hours` is read again when Secrets opens; statuses are worked out from the kept
dates every time (keyvault.judge), so a kept list never shows an old countdown."""
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .localfiles import read_private_json, write_private_json

FORMAT = 1
_locks, _locks_guard = {}, threading.Lock()


def path_for(directory, tenant_id, object_id):
    return Path(directory).expanduser() / f"keyvaults-{tenant_id.lower()}-{object_id.lower()}.json.gz"


class VaultStore:
    """The kept lists of one tenant and sign-in. `get` any vault's kept entry, `due` says whether it needs reading
    again, `put` keeps a fresh one; `save` merges into the file under a lock, so two scans don't lose each other's."""

    def __init__(self, path, refresh_hours, now=None):
        self.path, self.refresh_hours = Path(path), refresh_hours
        self._now = now or (lambda: datetime.now(timezone.utc))
        data = read_private_json(self.path, "Key Vault cache")
        self.vaults = (data or {}).get("vaults", {}) if (data or {}).get("format") == FORMAT else {}
        self._new = {}
        self._lock = threading.Lock()

    def get(self, vault_id):
        return self._new.get(vault_id.lower()) or self.vaults.get(vault_id.lower())

    def by_name(self, name):
        """A kept vault by its name (vault names are unique across Azure), as a Key Vault URL gives it."""
        suffix = f"/vaults/{name.lower()}"
        return next((self.get(key) for key in {**self.vaults, **self._new} if key.endswith(suffix)), None)

    def due(self, vault_id):
        entry = self.get(vault_id)
        return not entry or datetime.fromisoformat(entry["at"]) < self._now() - timedelta(hours=self.refresh_hours)

    def size(self, vault_id):
        """How many items it held when last read: the busiest vaults are read first."""
        entry = self.get(vault_id) or {}
        return sum(len(items) for items in (entry.get("listed") or {}).values())

    def put(self, vault_id, listed, errors):
        with self._lock:
            self._new[vault_id.lower()] = {"at": self._now().isoformat(), "listed": listed, "errors": errors}

    def save(self):
        with self._lock:
            new = dict(self._new)
        if not new:
            return
        with _locks_guard:
            lock = _locks.setdefault(str(self.path), threading.Lock())
        with lock:
            data = read_private_json(self.path, "Key Vault cache") or {}
            vaults = data.get("vaults", {}) if data.get("format") == FORMAT else {}
            vaults.update(new)
            write_private_json(self.path, {"format": FORMAT, "vaults": vaults})
            self.vaults = vaults
