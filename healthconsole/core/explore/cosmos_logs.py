"""Who a Cosmos DB account throttled, refused or failed, from its request logs in a workspace (DataPlaneRequests,
MongoRequests; AzureDiagnostics or their own tables): caller, app, container, operation and RU, never the query."""
from .details_parts import ago, directory_objects, fact, log_section, moment, principal, workspace_rows

SHOWN = 30
CATEGORIES = {"dataplanerequests", "mongorequests", "alllogs", "audit"}
# Each source projected to the same columns; column_ifexists because a workspace only has the columns it was sent.
_COLUMNS = """code = toint(column_ifexists("{code}", "")), mongo = tostring(column_ifexists("{mongo}", "")),
    op = tostring(OperationName), db = tostring(column_ifexists("{db}", "")), coll = tostring(column_ifexists("{coll}", "")),
    ip = tostring(column_ifexists("{ip}", "")), agent = tostring(column_ifexists("{agent}", "")),
    oid = tostring(column_ifexists("{oid}", "")), key = tostring(column_ifexists("{key}", "")),
    charge = todouble(column_ifexists("{charge}", ""))"""
_SHARED = _COLUMNS.format(code="statusCode_s", mongo="errorCode_s", db="databaseName_s", coll="collectionName_s",
                          ip="clientIpAddress_s", agent="userAgent_s", oid="aadPrincipalId_g", key="keyType_s",
                          charge="requestCharge_s")
_OWN = _COLUMNS.format(code="StatusCode", mongo="ErrorCode", db="DatabaseName", coll="CollectionName",
                       ip="ClientIpAddress", agent="UserAgent", oid="AadPrincipalId", key="KeyType", charge="RequestCharge")
# 16500 is Mongo's "too many requests", 50 its time limit.
QUERY = f"""union isfuzzy=true
    (AzureDiagnostics | where Category in ("DataPlaneRequests", "MongoRequests") | project TimeGenerated, {_SHARED}),
    (CDBDataPlaneRequests | project TimeGenerated, {_OWN}),
    (CDBMongoRequests | project TimeGenerated, {_OWN})
| where code in (401, 403, 408, 429) or code >= 500 or mongo in ("16500", "50")
| summarize hits = count(), newest = max(TimeGenerated), charge = sum(charge)
    by code, mongo, op, db, coll, ip, agent = substring(agent, 0, 60), oid, key
| top {SHOWN} by hits desc"""
KEYS = {"primarymasterkey": "someone with the account key", "secondarymasterkey": "someone with the account key",
        "primaryreadonlymasterkey": "someone with the read-only key",
        "secondaryreadonlymasterkey": "someone with the read-only key", "resourcetoken": "someone with a resource token",
        "aadtoken": "someone signed in (Azure logged no name)"}

NOT_SENT = "the account's diagnostic settings don't send its request logs (DataPlaneRequests, or MongoRequests) to a workspace"


def refused(client, reads):
    """The last 24 hours' throttled, refused and failed requests by caller and container, most first."""
    return log_section("Who was throttled or failed", workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT),
                       fact("Logs", "no throttled, refused or failed requests in them for 24 h (the metrics count every "
                            "request; logs can lag or be sampled)"), lambda rows: _refused(client, rows, reads.now))


def _refused(client, rows, now):
    names = directory_objects(client, [r.get("oid") for r in rows if r.get("oid")])
    return {"note": (
        "The last 24 hours, from the account's request logs in its workspace: who, from which app, on which container, "
        "and why. Throttled: the container or database used all its RU/s in that second."), "table": {
        "columns": ["Who", "App", "Container", "Asked to", "Why", "Times", "RU charged", "Last"],
        "rows": [[_who(r, names), r.get("agent") or None, _container(r), r.get("op") or None, _why(r),
                  f"{r.get('hits') or 0:,.0f}", f"{r['charge']:,.0f}" if r.get("charge") else None, ago(moment(r.get("newest")), now)]
                 for r in rows]}}


def _who(r, names):
    key = str(r.get("key") or "")
    who = principal(r["oid"], names.get(r["oid"])) if r.get("oid") else KEYS.get(key.lower(), key or "unknown caller")
    return f"{who} from {r['ip']}" if r.get("ip") else who


def _container(r):
    return "/".join(x for x in (r.get("db"), r.get("coll")) if x) or None


def _why(r):
    code, mongo = r.get("code"), str(r.get("mongo") or "")
    if code == 429 or mongo == "16500":
        return "throttled: no RU/s left in that second"
    if code == 408 or mongo == "50":
        return "timed out"
    if code == 403:
        return "refused: the firewall, or no data role for this"
    if code == 401:
        return "not signed in: a wrong or rotated key, or an expired token"
    return "Azure failed the request" if (code or 0) >= 500 else f"error {code or mongo}"
