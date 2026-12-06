"""Every Azure role an app or managed identity holds anywhere in the tenant, as far as the sign-in can read, kept on
this machine like the cost store: a snapshot shown with its age, read again in the background once older than
`app_roles.refresh_hours` (Refresh reads it at once). Roles given to groups are kept too, so an app's roles through a
group count. Read-only: one ARM role-assignment list per subscription (management group roles come with it)."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import app_identities, graph, inventory, scopes
from .arm import ArmError, Cancelled
from .localfiles import read_private_json, write_private_json
from .user_access import role_names

FORMAT = 2  # 2: messaging and blob /action verbs level as changing data
KEPT = ("ServicePrincipal", "Group")
PARALLEL = 8
_locks, _locks_guard = {}, threading.Lock()


def path_for(directory, tenant_id, object_id):
    return Path(directory).expanduser() / f"app-roles-{tenant_id.lower()}-{object_id.lower()}.json.gz"


def load(path):
    data = read_private_json(path, "App roles cache")
    return data if data and data.get("format") == FORMAT else None


def is_stale(snapshot, refresh_hours, ignore, now=None):
    """Older than `refresh_hours`, or levelled with another ignore list (audit.ignore_actions)."""
    if not snapshot or snapshot.get("ignore") != sorted(ignore or []):
        return True
    return datetime.fromisoformat(snapshot["at"]) < (now or datetime.now(timezone.utc)) - timedelta(hours=refresh_hours)


def ensure(path, read, refresh_hours, ignore, force=False):
    """The kept snapshot while it's fresh; otherwise `read()`'s, saved. One read per file at a time: a second caller
    waits for it and gets its result."""
    snapshot = load(path)
    if not force and not is_stale(snapshot, refresh_hours, ignore):
        return snapshot
    with _locks_guard:
        lock = _locks.setdefault(str(path), threading.Lock())
    with lock:
        newer = load(path)
        if newer and newer["at"] != (snapshot or {}).get("at") and not is_stale(newer, refresh_hours, ignore):
            return newer  # another caller read it while this one waited
        snapshot = read()
        write_private_json(path, snapshot)
        return snapshot


def read(client, token_provider, levels, ignore, progress=None):
    """A new snapshot: {format, at, ignore, subscriptions, refused, rows: [{principal_id, principal_type, role_id,
    scope}], roles: {role id: {name, level}}, principals: {object id: graph.service_principals entry}, deleted}.
    `levels(client, role ids)` gives access_audit levels ("" for reads only)."""
    report = progress or (lambda message: None)
    subscriptions = [s["id"] for s in inventory.list_subscriptions(client)]
    done, refused, found = [0], [], {}

    def one(sub):
        try:
            return sub, app_identities.assignments(client, f"/subscriptions/{sub}")
        except Cancelled:
            raise
        except ArmError:
            return sub, None
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        for sub, rows in pool.map(one, subscriptions):
            done[0] += 1
            report(f"Reading roles across the tenant: {done[0]} of {len(subscriptions)} subscriptions")
            if rows is None:
                refused.append(sub)
                continue
            for r in rows:  # a management group's roles come with every subscription under it: kept once
                if r["principal_type"] in KEPT:
                    found[(r["principal_id"], r["role_id"], r["scope"].lower())] = r
    rows = list(found.values())
    report(f"Naming {len({r['principal_id'] for r in rows if r['principal_type'] == 'ServicePrincipal'})} apps and managed identities")
    principals = graph.service_principals(token_provider, {r["principal_id"] for r in rows if r["principal_type"] == "ServicePrincipal"})
    role_ids = {r["role_id"] for r in rows}
    names, level_of = role_names(client, role_ids), levels(client, role_ids)
    deleted = {r["principal_id"] for r in rows if r["principal_type"] == "ServicePrincipal"} - set(principals)
    return {"format": FORMAT, "at": datetime.now(timezone.utc).isoformat(), "ignore": sorted(ignore or []),
            "subscriptions": len(subscriptions), "refused": refused,
            "rows": [r for r in rows if r["principal_id"] not in deleted],
            "roles": {g: {"name": names.get(g) or g, "level": level_of.get(g) or "reads"} for g in role_ids},
            "principals": principals, "deleted": len(deleted)}


def _role_rows(snapshot, principal_ids):
    for r in snapshot["rows"]:
        if r["principal_id"] in principal_ids:
            role = snapshot["roles"].get(r["role_id"]) or {"name": r["role_id"], "level": "unknown"}
            yield {**r, "role": role["name"], "level": role["level"], "principal_name": ""}


def apps(snapshot, tenant, sub_names):
    """Access audit → Apps & identities → whole tenant: every app with a role anywhere, in the audit's shape."""
    from .access_audit import build_apps  # it imports app_identities, which this module also uses
    ids = {r["principal_id"] for r in snapshot["rows"] if r["principal_type"] == "ServicePrincipal"}
    return build_apps(list(_role_rows(snapshot, ids)), snapshot["principals"], tenant, sub_names)


def roles_of(snapshot, object_id, groups, sub_names):
    """Every role one app holds, directly or through `groups` ([{id, name}]), each with its level and scope."""
    via = {g["id"].lower(): g["name"] for g in groups}
    rows = _role_rows(snapshot, {object_id.lower(), *via})
    return [{"scope": r["scope"], "scope_label": scopes.label(r["scope"], sub_names), "scope_type": scopes.kind(r["scope"]),
             "role": r["role"], "role_id": r["role_id"], "level": "" if r["level"] == "reads" else r["level"],
             "via": via.get(r["principal_id"], "")} for r in rows]


def held_by_app(snapshot):
    """{app id: {"subscriptions": [ids], "scopes": n, "level": widest}} for Secrets' rows (direct roles only)."""
    from .access_audit import LEVELS
    rank, out = {k: i for i, k in enumerate(LEVELS)}, {}
    for r in _role_rows(snapshot, set(snapshot["principals"])):
        app_id = snapshot["principals"][r["principal_id"]].get("app_id")
        if not app_id:
            continue
        entry = out.setdefault(app_id, {"subscriptions": set(), "scopes": 0, "level": r["level"]})
        entry["scopes"] += 1
        entry["level"] = min(entry["level"], r["level"], key=lambda k: rank.get(k, len(rank)))
        sub = r["scope"].split("/")[2].lower() if r["scope"].lower().startswith("/subscriptions/") else ""
        if sub:
            entry["subscriptions"].add(sub)
    return {k: {**v, "subscriptions": sorted(v["subscriptions"])} for k, v in out.items()}
