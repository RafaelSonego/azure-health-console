"""Which origin a Front Door profile's failed requests went to and why, from its access log in a workspace
(FrontDoorAccessLog in AzureDiagnostics; the origin's fields spill into AdditionalFields): route, domain, origin,
status and Front Door's errorInfo; never paths, queries, client addresses or headers."""
from .details_parts import ago, fact, log_section, moment, workspace_rows

SHOWN = 30
CATEGORIES = {"frontdooraccesslog", "alllogs"}
NOT_SENT = "the profile's diagnostic settings don't send FrontDoorAccessLog to a workspace"
# Front Door's errorInfo: why it failed, read after "because", and whose side it's on. {timeout}: the profile's own.
REASONS = {"NoError": ("the origin answered with an error", "origin"),
           "OriginTimeout": ("the origin took longer than the {timeout} s Front Door waits", "origin"),
           "OriginConnectionError": ("Front Door couldn't connect to the origin", "origin"),
           "OriginConnectionAborted": ("the origin closed the connection before answering", "origin"),
           "OriginConnectionRefused": ("the origin refused the connection", "origin"),
           "OriginError": ("the origin failed", "origin"), "OriginInvalidResponse": ("the origin's answer couldn't be read", "origin"),
           "ResponseHeaderTooBig": ("the origin's response headers were too big", "origin"),
           "DNSFailure": ("the origin's name didn't resolve", "origin"), "DNSTimeout": ("looking up the origin's name timed out", "origin"),
           "DNSNameNotResolved": ("the origin's name didn't resolve", "origin"),
           "SSLHandshakeError": ("the TLS handshake with the origin failed", "origin"),
           "SSLInvalidRootCA": ("the origin's certificate isn't from a trusted authority", "origin"),
           "SSLInvalidCipher": ("the origin offers no cipher Front Door accepts", "origin"),
           "CertificateError": ("the origin's certificate is invalid", "origin"),
           "CertificateNameCheckFailed": ("the origin's certificate doesn't match its host name", "origin"),
           "ClientDisconnected": ("the caller hung up before the answer", "caller"),
           "ClientGeoBlocked": ("the caller's country is blocked", "rules"), "RestrictedIP": ("the caller's address is blocked", "rules"),
           "InvalidRequest": ("the request broke HTTP rules", "caller"), "UnspecifiedClientError": ("the caller's request failed", "caller")}
SIDES = {"origin": "the origin's side", "caller": "the caller's side", "rules": "Front Door's own rules"}
QUERY = f"""let hour = ago(1h);
AzureDiagnostics
| where Category == 'FrontDoorAccessLog' and column_ifexists('httpStatusCode_d', real(null)) >= 500
| extend code = toint(httpStatusCode_d), err = coalesce(column_ifexists('ErrorInfo_s', ''), tostring(AdditionalFields.errorInfo)),
    route = column_ifexists('routingRuleName_s', ''), domain = tostring(AdditionalFields.hostName),
    origin = tostring(AdditionalFields.originName), host = tostring(parse_url(tostring(AdditionalFields.originUrl)).Host)
| summarize n = count(), recent = countif(TimeGenerated > hour), seen = max(TimeGenerated)
    by route, domain, origin, host, code, err
| top {SHOWN} by n"""


def reason_words(reason, timeout=60):
    """(why it failed, whose side) for Front Door's errorInfo; (its name, None) for one not described here."""
    words, side = REASONS.get(reason, (reason, None))
    return words.format(timeout=timeout), SIDES.get(side)


def failed(reads, timeout, any_5xx):
    """The last 24 hours' 5xx by route, origin and reason, most first; read only when the metrics saw a 5xx."""
    title = "Which origin failed and why"
    if not any_5xx:
        return {"title": title, "facts": [fact("Failed requests", "no 5xx in 24 h, so its logs weren't read")]}
    return log_section(title, workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT),
                       fact("Failed requests", "none in its access log for 24 h"), lambda rows: _failed(rows, timeout, reads.now))


def _failed(rows, timeout, now):
    origins = {}
    for r in rows:
        if r.get("recent"):
            name = r.get("origin") or r.get("host") or "no origin (Front Door itself)"
            origins[name] = origins.get(name, 0) + r["recent"]
    busiest = sorted(origins.items(), key=lambda x: -x[1])[:5]
    return {"facts": [fact("Failing in the last hour", ", ".join(f"{o} {n:,}" for o, n in busiest)
                           if busiest else "nothing: these were earlier in the day")],
            "note": "From the profile's access log in its workspace, the last 24 hours: each route and domain, the origin "
                    "it went to, the status sent back and Front Door's reason with whose side that is. The Requests "
                    "section colours them.",
            "table": {"columns": ["Route", "Domain", "Origin", "Status", "Why it failed", "Whose side", "Times (24 h)",
                                  "Last hour", "Last"],
                      "rows": [_row(r, timeout, now) for r in rows]}}


def _row(r, timeout, now):
    words, side = reason_words(r.get("err") or "NoError", timeout)
    origin = r.get("origin") or None
    host = r.get("host") or None
    return [r.get("route") or None, r.get("domain") or None,
            f"{origin} ({host})" if origin and host and host != origin else origin or host,
            str(r.get("code") or ""), words, side, f"{r.get('n') or 0:,}", f"{r.get('recent') or 0:,}",
            ago(moment(r.get("seen")), now)]
