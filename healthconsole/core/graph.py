"""Microsoft Graph, read-only and narrow, for the Access tab and the access audit: your own groups, finding a user by
name, that user's groups, a group's users, service principals and their app registrations' credential dates. GET
only, on an allow-list of paths; anything else is refused before it is sent."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import requests

from .arm import ArmError, WriteBlocked
from .guarded import GuardedClient
from .cache import TtlCache

GRAPH_SCOPE = "https://graph.microsoft.com/.default"
GRAPH_HOST = "graph.microsoft.com"
GROUPS_PATH = "/v1.0/me/transitiveMemberOf/microsoft.graph.group"
_GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
GUID = re.compile(f"^{_GUID}$")
_ALLOWED = [re.compile(r"^/v1\.0/me/transitiveMemberOf/microsoft\.graph\.group$"),
            re.compile(r"^/v1\.0/users$"),
            re.compile(f"^/v1\\.0/users/{_GUID}$"),
            re.compile(f"^/v1\\.0/users/{_GUID}/transitiveMemberOf/microsoft\\.graph\\.group$"),
            re.compile(f"^/v1\\.0/groups/{_GUID}/transitiveMembers/microsoft\\.graph\\.user$"),
            re.compile(f"^/v1\\.0/groups/{_GUID}$"),
            re.compile(f"^/v1\\.0/directoryObjects/{_GUID}$"),
            re.compile(r"^/v1\.0/servicePrincipals$"),
            re.compile(f"^/v1\\.0/servicePrincipals/{_GUID}/transitiveMemberOf/microsoft\\.graph\\.group$"),
            re.compile(r"^/v1\.0/applications$"),
            re.compile(r"^/v1\.0/me/ownedObjects/microsoft\.graph\.application$")]
USER_FIELDS = "id,displayName,userPrincipalName,mail,accountEnabled,userType"
TIMEOUT = 20
MAX_PAGES = 20
CACHE_SECONDS = 300
SEARCH_CACHE_SECONDS = 60
SEARCH_LIMIT = 10
IN_LIMIT = 15  # values Graph takes in one `in (...)` filter
PARALLEL = 8
APP_FIELDS = "id,appId,displayName,passwordCredentials,keyCredentials"
ALL_APPS_SECONDS = 600
ALL_APPS_PAGES = 200  # 999 a page: about 200,000 app registrations
SP_FIELDS = "id,appId,displayName,servicePrincipalType,appOwnerOrganizationId,alternativeNames,accountEnabled"
_cache = TtlCache("graph", CACHE_SECONDS)


def check_graph_read(method, url):
    parts = urlsplit(url)
    if method != "GET" or parts.scheme != "https" or parts.netloc != GRAPH_HOST or not any(p.match(parts.path) for p in _ALLOWED):
        raise WriteBlocked(f"Only reading groups, users and service principals in Microsoft Graph is allowed, not {method} "
                           f"{parts.netloc}{parts.path}.")


def _message(response):
    try:
        return ((response.json().get("error") or {}).get("message") or "")[:300]
    except ValueError:
        return response.text[:300]


class _Graph(GuardedClient):
    label = "GRAPH"

    def check(self, method, url, **request):
        check_graph_read(method, url)

    def unreachable(self, method, url, error):
        return ArmError("Microsoft Graph couldn't be reached from this machine. Try again later.")


_GRAPH = _Graph()


def _get(token_provider, path, params, session=None, pages=MAX_PAGES, shape=None, page_done=None, headers=None, meta=None):
    """Every page's `value` (or the object itself); `shape` trims each row as its page arrives, so a big read keeps
    only what it needs, and `page_done(rows so far)` reports progress (and lets a job cancel between pages).
    `meta`, a dict, gets the total Graph counted (`$count=true`)."""
    session = session or requests.Session()
    url, items = f"https://{GRAPH_HOST}{path}", []
    for _ in range(pages):
        check_graph_read("GET", url)  # before the token is fetched, so a refused path costs nothing
        response = _GRAPH.send(session, "GET", url, TIMEOUT, params=params,
                               headers={**(headers or {}),
                                        "Authorization": f"Bearer {token_provider.get_token(GRAPH_SCOPE)}"})
        if response.status_code >= 400:
            raise ArmError(f"Microsoft Graph answered {response.status_code}: {_message(response)}", response.status_code)
        data = response.json()
        if "value" not in data:
            return data
        if meta is not None and "@odata.count" in data:
            meta["count"] = data["@odata.count"]
        items += [shape(r) for r in data["value"]] if shape else data["value"]
        if page_done:
            page_done(len(items))
        url, params = data.get("@odata.nextLink"), None
        if not url:
            break
    return items


def _viewer(token_provider):
    identity = token_provider.identity
    return f"{identity.tenant_id}/{identity.object_id}"


def _search(token_provider, path, fields, text, select, shape, session):
    """One page of rows with a word starting with each word of `text` anywhere in one of `fields`, and the total."""
    words = text.lstrip("-_. ").replace("\\", " ").replace('"', '\\"')
    if not words.strip():
        return [], 0
    meta = {}
    rows = _get(token_provider, path, {"$search": " OR ".join(f'"{f}:{words}"' for f in fields), "$count": "true",
                                       "$select": select, "$top": str(SEARCH_LIMIT)},
                session, pages=1, shape=shape, headers={"ConsistencyLevel": "eventual"}, meta=meta)
    return rows, meta.get("count", len(rows))


def _groups(token_provider, path, session):
    rows = _get(token_provider, path, {"$select": "id,displayName", "$top": "999"}, session)
    groups = [{"id": g.get("id"), "name": g.get("displayName") or g.get("id")} for g in rows]
    return sorted(groups, key=lambda g: (g["name"] or "").lower())


def my_groups(token_provider, session=None, refresh=False):
    """[{id, name}] of every group the signed-in user is in, directly or through other groups; cached per identity."""
    return _cache.get_or_load(_viewer(token_provider), lambda: _groups(token_provider, GROUPS_PATH, session), refresh)


def _user(row):
    return {"id": row.get("id"), "name": row.get("displayName") or "", "upn": row.get("userPrincipalName") or "",
            "mail": row.get("mail") or "", "enabled": row.get("accountEnabled") is not False,
            "guest": (row.get("userType") or "").lower() == "guest" or "#ext#" in (row.get("userPrincipalName") or "").lower()}


def search_users(token_provider, text, session=None, with_total=False):
    """Up to 10 users with a word of their name, sign-in name or mail starting with each word of `text` (an object ID
    finds that user); `with_total` also returns how many match in all."""
    text = (text or "").strip()
    if len(text) < 2:
        return ([], 0) if with_total else []

    def load():
        if GUID.match(text):
            try:
                return [_user(_get(token_provider, f"/v1.0/users/{text.lower()}", {"$select": USER_FIELDS}, session))], 1
            except ArmError as error:
                if error.status == 404:
                    return [], 0
                raise
        return _search(token_provider, "/v1.0/users", ("displayName", "userPrincipalName", "mail"), text, USER_FIELDS,
                       _user, session)
    rows, total = _cache.get_or_load(f"{_viewer(token_provider)}|search|{text.lower()}", load, ttl=SEARCH_CACHE_SECONDS)
    return (rows, total) if with_total else rows


def user_groups(token_provider, user_id, session=None, refresh=False):
    """Every group `user_id` is in, directly or through other groups (not ones they're only eligible to join)."""
    if not GUID.match(user_id or ""):
        raise ValueError("A user's object ID is needed.")
    path = f"/v1.0/users/{user_id.lower()}/transitiveMemberOf/microsoft.graph.group"
    return _cache.get_or_load(f"{_viewer(token_provider)}|groups|{user_id.lower()}",
                              lambda: _groups(token_provider, path, session), refresh)


def app_groups(token_provider, object_id, session=None, refresh=False):
    """Every group a service principal (app or managed identity) is in, directly or through other groups."""
    if not GUID.match(object_id or ""):
        raise ValueError("A service principal's object ID is needed.")
    path = f"/v1.0/servicePrincipals/{object_id.lower()}/transitiveMemberOf/microsoft.graph.group"
    return _cache.get_or_load(f"{_viewer(token_provider)}|sp-groups|{object_id.lower()}",
                              lambda: _groups(token_provider, path, session), refresh)


def user(token_provider, user_id, session=None):
    """One user by object ID: name, sign-in name, mail, enabled, guest; cached like the other reads."""
    if not GUID.match(user_id or ""):
        raise ValueError("A user's object ID is needed.")
    return _cache.get_or_load(f"{_viewer(token_provider)}|user|{user_id.lower()}",
                              lambda: _user(_get(token_provider, f"/v1.0/users/{user_id.lower()}", {"$select": USER_FIELDS}, session)))


def group(token_provider, group_id, session=None):
    """One group's name by object ID (404 when it was deleted); cached."""
    if not GUID.match(group_id or ""):
        raise ValueError("A group's object ID is needed.")

    def load():
        row = _get(token_provider, f"/v1.0/groups/{group_id.lower()}", {"$select": "id,displayName"}, session)
        return {"id": row.get("id"), "name": row.get("displayName") or ""}
    return _cache.get_or_load(f"{_viewer(token_provider)}|group|{group_id.lower()}", load)


def directory_object(token_provider, object_id, session=None):
    """{"type": "user"|"group"|"servicePrincipal"|…, "id", "name", "upn", "guest", "enabled"} for any object ID, as an
    access policy names it (404 when it was deleted); cached."""
    if not GUID.match(object_id or ""):
        raise ValueError("An object ID is needed.")

    def load():
        row = _get(token_provider, f"/v1.0/directoryObjects/{object_id.lower()}", {}, session)
        return {**_user(row), "type": (row.get("@odata.type") or "").rsplit(".", 1)[-1]}
    return _cache.get_or_load(f"{_viewer(token_provider)}|object|{object_id.lower()}", load)


def group_users(token_provider, group_id, session=None):
    """Every user in a group, nested groups included (not ones only eligible to join through PIM for Groups)."""
    if not GUID.match(group_id or ""):
        raise ValueError("A group's object ID is needed.")
    path = f"/v1.0/groups/{group_id.lower()}/transitiveMembers/microsoft.graph.user"
    return _cache.get_or_load(f"{_viewer(token_provider)}|members|{group_id.lower()}",
                              lambda: [_user(r) for r in _get(token_provider, path, {"$select": USER_FIELDS, "$top": "999"}, session)])


def _batched(token_provider, path, field, values, select, key, shape, session=None):
    """{value: shape(row)} for `values`, IN_LIMIT per request, PARALLEL at once. Rows are shaped before they're
    cached, so only what `shape` keeps stays in memory; values Graph doesn't have are cached as missing and left out."""
    viewer, out, wanted = _viewer(token_provider), {}, []
    for value in sorted({v.lower() for v in values if GUID.match(v or "")}):
        hit = _cache.get(f"{viewer}|{path}|{value}")
        if hit is None:
            wanted.append(value)
        elif hit:
            out[value] = hit

    def lookup(chunk):
        query = f"{field} in ({','.join(repr(v) for v in chunk)})"
        try:
            rows = _get(token_provider, path, {"$filter": query, "$select": select}, session)
        except ArmError as error:  # one deleted object 404s the whole filter: ask again without it
            if error.status != 404 or len(chunk) == 1:
                if error.status == 404:
                    return {}
                raise
            named = [v for v in chunk if v in str(error).lower()]
            parts = [[v for v in chunk if v not in named]] if named else [chunk[:len(chunk) // 2], chunk[len(chunk) // 2:]]
            return {k: v for part in parts if part for k, v in lookup(part).items()}
        return {str(r.get(key) or "").lower(): shape(r) for r in rows}

    def one(chunk):
        return chunk, lookup(chunk)
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        for chunk, found in pool.map(one, [wanted[i:i + IN_LIMIT] for i in range(0, len(wanted), IN_LIMIT)]):
            for value in chunk:
                _cache.put(f"{viewer}|{path}|{value}", found.get(value, {}))
                if value in found:
                    out[value] = found[value]
    return out


def _service_principal(row):
    names = row.get("alternativeNames") or []
    resource = next((n for n in names if n.startswith("/")), "")  # a management group's policy assignment too
    return {"id": (row.get("id") or "").lower(), "app_id": (row.get("appId") or "").lower(), "name": row.get("displayName") or "",
            "type": row.get("servicePrincipalType") or "", "owner_tenant": (row.get("appOwnerOrganizationId") or "").lower(),
            "resource_id": resource, "user_assigned": "isExplicit=True" in names, "enabled": row.get("accountEnabled") is not False}


def service_principals(token_provider, object_ids, session=None):
    """{object id: {id, app_id, name, type, owner_tenant, resource_id, user_assigned, enabled}}; ones Graph doesn't
    have (deleted) are left out. A managed identity's `resource_id` is the resource it belongs to."""
    return _batched(token_provider, "/v1.0/servicePrincipals", "id", object_ids, SP_FIELDS, "id", _service_principal, session)


def _credential(item):
    """Name and dates only: Graph also sends a secret's `hint` (its first characters) and a certificate's public key."""
    return {"name": item.get("displayName") or "", "start": item.get("startDateTime"), "end": item.get("endDateTime")}


def _application(row):
    return {"id": row.get("id") or "", "app_id": (row.get("appId") or "").lower(), "name": row.get("displayName") or "",
            "secrets": [_credential(c) for c in row.get("passwordCredentials") or []],
            "certificates": [_credential(c) for c in row.get("keyCredentials") or []]}


def owned_apps(token_provider, session=None, refresh=False):
    """{app id: like app_credentials} for the app registrations the signed-in user owns; shaped before caching."""
    def load():
        rows = _get(token_provider, "/v1.0/me/ownedObjects/microsoft.graph.application",
                    {"$select": APP_FIELDS, "$top": "999"}, session)
        return {a["app_id"]: a for a in map(_application, rows) if a["app_id"]}
    return _cache.get_or_load(f"{_viewer(token_provider)}|owned-apps", load, refresh)


def app_credentials(token_provider, app_ids, session=None):
    """{app id: {id, app_id, name, secrets: [{name, start, end}], certificates: [...]}} of the app registrations
    Graph shows; one in another tenant, or deleted, is left out."""
    return _batched(token_provider, "/v1.0/applications", "appId", app_ids, APP_FIELDS, "appId", _application, session)


def all_apps(token_provider, progress=None, session=None, refresh=False):
    """{app id: like app_credentials} for every app registration in the tenant, 999 a page, kept 10 minutes.
    `progress(count)` after each page."""
    def load():
        rows = _get(token_provider, "/v1.0/applications", {"$select": APP_FIELDS, "$top": "999"}, session,
                    pages=ALL_APPS_PAGES, shape=_application, page_done=progress)
        return {a["app_id"]: a for a in rows if a["app_id"]}
    return _cache.get_or_load(f"{_viewer(token_provider)}|all-apps", load, refresh, ttl=ALL_APPS_SECONDS)


def search_service_principals(token_provider, text, session=None, with_total=False):
    """Up to 10 apps and managed identities with a word of their name starting with each word of `text`; an app ID or
    object ID finds that one. `with_total` also returns how many match in all."""
    text = (text or "").strip()
    if len(text) < 2:
        return ([], 0) if with_total else []

    def load():
        if GUID.match(text):
            query = f"appId eq '{text.lower()}' or id eq '{text.lower()}'"
            rows = _get(token_provider, "/v1.0/servicePrincipals", {"$filter": query, "$select": SP_FIELDS,
                                                                    "$top": str(SEARCH_LIMIT)}, session, pages=1)
            return [_service_principal(r) for r in rows], len(rows)
        return _search(token_provider, "/v1.0/servicePrincipals", ("displayName",), text, SP_FIELDS,
                       _service_principal, session)
    rows, total = _cache.get_or_load(f"{_viewer(token_provider)}|sp-search|{text.lower()}", load, ttl=SEARCH_CACHE_SECONDS)
    return (rows, total) if with_total else rows


def forget():
    _cache.clear()
