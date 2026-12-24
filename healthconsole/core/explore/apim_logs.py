"""Which backend an API Management service's failed requests went to and why, from its gateway logs in a workspace
(GatewayLogs: AzureDiagnostics or ApiManagementGatewayLogs): API, operation, backend host, both answers, Azure's
reason and the policy where it happened; never URLs' paths or queries, headers or bodies."""
from .details_parts import ago, fact, log_section, moment, workspace_rows

SHOWN = 30
# Azure's LastErrorReason values: why it failed, read after "because", and whose side it's on.
REASONS = {"SubscriptionKeyNotFound": ("no subscription key was sent", "caller"),
           "SubscriptionKeyInvalid": ("the subscription key is wrong", "caller"),
           "OperationNotFound": ("no API operation matches the address or method", "caller"),
           "TokenNotPresent": ("no token was sent", "caller"),
           "TokenExpired": ("the caller's token expired", "caller"),
           "TokenInvalidIssuer": ("the token comes from an issuer the API doesn't accept", "caller"),
           "TokenSignatureInvalid": ("the token's signature is invalid", "caller"),
           "TokenSignatureKeyNotFound": ("the token is signed with a key the API doesn't know", "caller"),
           "TokenAudienceNotAllowed": ("the token is for another API", "caller"),
           "HeaderValueNotAllowed": ("a policy refuses a header value the caller sent", "caller"),
           "ClientConnectionFailure": ("the caller hung up before the answer", "caller"),
           "BackendConnectionFailure": ("the backend couldn't be reached", "backend"),
           "Timeout": ("the backend took too long", "backend"),
           "ExpressionValueEvaluationFailure": ("a policy expression failed", "policy"),
           "RateLimitExceeded": ("the caller went past a rate limit", "caller"),
           "QuotaExceeded": ("the caller used up its quota", "caller"),
           "IpAddressBlocked": ("a policy blocks the caller's address", "caller")}
SIDES = {"caller": "the caller's side", "backend": "the backend's side", "policy": "the service's own policy"}
CATEGORIES = {"gatewaylogs", "alllogs"}
NOT_SENT = "the service's diagnostic settings don't send GatewayLogs to a workspace"
_COLUMNS = """api = tostring({api}), op = tostring({op}), code = toint({code}), backend = toint({backend}),
    url = tostring({url}), reason = tostring({reason}), source = tostring({source}), section = tostring({section})"""
_SHARED = _COLUMNS.format(api="apiId_s", op="operationId_s", code="responseCode_d", backend="backendResponseCode_d",
                          url="backendUrl_s", reason="lastError_reason_s", source="lastError_source_s",
                          section="lastError_section_s")
_OWN = _COLUMNS.format(api="ApiId", op="OperationId", code="ResponseCode", backend="BackendResponseCode", url="BackendUrl",
                       reason="LastErrorReason", source="LastErrorSource", section="LastErrorSection")
QUERY = f"""let hour = ago(1h);
union isfuzzy=true
 (AzureDiagnostics | where Category == 'GatewayLogs' | project TimeGenerated, {_SHARED}),
 (ApiManagementGatewayLogs | project TimeGenerated, {_OWN})
| where code >= 500 or backend >= 500
| summarize n = count(), recent = countif(TimeGenerated > hour), seen = max(TimeGenerated)
    by api, op, code, backend, host = tostring(parse_url(url).Host), reason, source, section
| top {SHOWN} by n"""


def failed(client, reads):
    """The last 24 hours' failed requests by API, operation and backend, most first."""
    return log_section("Which backend failed and why", workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT),
                       fact("Failed requests", "none in its gateway logs for 24 h"), lambda rows: _failed(rows, reads.now))


def _failed(rows, now):
    hosts = {}
    for r in rows:
        if r.get("recent"):
            name = r.get("host") or "no backend (the gateway itself)"
            hosts[name] = hosts.get(name, 0) + r["recent"]
    facts = [fact("Failing in the last hour", ", ".join(f"{h} {n:,}" for h, n in sorted(hosts.items(), key=lambda x: -x[1])[:5])
                  if hosts else "nothing: these were earlier in the day")]
    return {"facts": facts, "note": (
        "From the service's gateway logs in its workspace, the last 24 hours: each API and operation, the backend it "
        "went to, what the backend answered (– when it never answered) and Azure's reason with the policy step where "
        "it happened. The Requests section colours them."), "table": {
        "columns": ["API", "Operation", "Backend", "Gateway answered", "Backend answered", "Why it failed", "Whose side",
                    "Times (24 h)", "Last hour", "Last"],
        "rows": [[r.get("api") or None, r.get("op") or None, r.get("host") or None, str(r.get("code") or ""),
                  str(r["backend"]) if r.get("backend") else None, _why(r), _side(r), f"{r.get('n') or 0:,}",
                  f"{r.get('recent') or 0:,}", ago(moment(r.get("seen")), now)] for r in rows]}}


def reason_words(reason):
    """(why it failed, whose side) for Azure's LastErrorReason; (its name, None) for one not described here."""
    words, side = REASONS.get(reason, (reason, None))
    return words, SIDES.get(side)


def _why(r):
    reason, source, section = r.get("reason") or "", r.get("source") or "", r.get("section") or ""
    if not reason:
        return "the backend answered with an error" if r.get("backend") else None
    where = f" at {source}" if source else ""
    return f"{reason_words(reason)[0]}{where}" + (f" ({section})" if section else "")


def _side(r):
    if r.get("reason"):
        return reason_words(r["reason"])[1]
    return SIDES["backend"] if r.get("backend") else None
