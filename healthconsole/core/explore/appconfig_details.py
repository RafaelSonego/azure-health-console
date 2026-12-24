"""An App Configuration store's Details: requests refused for its limit, errors and how callers sign in over 24 hours,
who can read its settings (data roles, from each role's own permissions), who asked (its request logs, when sent),
replicas, and how it's set up. Never a setting or feature flag: Reader can't read them, and they can hold secrets."""
from datetime import timedelta

from .. import app_identities
from ..model import CRITICAL, HEALTHY, WARNING
from ..user_access import _allows, data_blocks, role_names, role_permissions
from .details_parts import (ago, directory_objects, fact, limit_colour, log_section, moment, peak, principal, Reads,
                            split_counts, summed, workspace_rows)
from .network_reads import holder_name, holders

READ_SETTINGS = "microsoft.appconfiguration/configurationstores/keyvalues/read"
REFUSED_CRITICAL_SHARE = 5
HOLDERS_SHOWN = 15
CALLERS_SHOWN = 30
SIGN_IN = {"bearer": "Entra ID", "hmac": "an access key"}
ANSWERS = {"200": "OK", "204": "OK, nothing to send", "304": "not changed (the app's copy is current)",
           "400": "a malformed request", "401": "not signed in", "403": "no role allows it", "404": "not found",
           "409": "conflicting change", "412": "changed meanwhile", "429": "over the limit",
           "500": "Azure failed", "503": "Azure unavailable"}
CATEGORIES = {"httprequest", "alllogs"}
NOT_SENT = "the store doesn't send its HttpRequest log to a workspace, so who asked can't be named"
QUERY = """AACHttpRequest
| summarize hits = sum(HitCount), limited = sumif(HitCount, StatusCode == 429), failed = sumif(HitCount, StatusCode >= 500),
    refused = sumif(HitCount, StatusCode in (401, 403)), newest = max(TimeGenerated), agent = take_any(UserAgent)
    by oid = ClientObjectId, key = isnotempty(AccessKeyId), ip = ClientIPAddress
| top 30 by hits desc"""


def sections(client, row, tolerant):
    """Requests (24 h), Who can read its settings, Who asked (logs), Replicas, and its set-up."""
    reads = Reads(client, row, tolerant, window=timedelta(days=1))
    requests, limited, by_auth, by_status, quota, duration, (replicas, _), held, logs = Reads.all(
        lambda: reads.series("HttpIncomingRequestCount", "Total", "PT1H"),
        lambda: reads.series("ThrottledHttpRequestCount", "Total", "PT1H"),
        lambda: reads.series("HttpIncomingRequestCount", "Total", "PT1H", "Authentication eq '*'"),
        lambda: reads.series("HttpIncomingRequestCount", "Total", "PT1H", "StatusCode eq '*'"),
        lambda: reads.series("RequestQuotaUsage", "Maximum", "PT1H"),
        lambda: reads.series("HttpIncomingRequestDuration", "Average", "PT1H"),
        lambda: reads.list(f"{reads.id}/replicas"),
        lambda: reads.tolerant(lambda: [app_identities.assignments(client, reads.id)], [None])[0],  # wrapped: none isn't a refusal
        lambda: workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT))
    hour = reads.now - timedelta(hours=1)
    keys_on = not (row.get("properties") or {}).get("disableLocalAuth")
    out = [_requests(row, requests, limited, by_status, quota, duration, hour),
           _readers(client, reads.id, held, by_auth, keys_on),
           _callers(client, logs, reads.now)]
    if replicas:
        out.append(_replicas(replicas))
    out.append(_setup(row))
    return out


def _requests(row, requests, limited, by_status, quota, duration, hour):
    """Requests in 24 h, those refused for the limit (yellow in the last hour, red past 5% of it), answers, quota."""
    day, recent = summed(requests), summed(requests, hour)
    refused_day, refused_hour = summed(limited), summed(limited, hour)
    busiest = peak(limited)
    status = (CRITICAL if refused_hour * 100 >= REFUSED_CRITICAL_SHARE * max(recent, 1) else WARNING) if refused_hour \
        else None
    refused = (f"{refused_day:,.0f} in 24 h (at most {busiest:,.0f} in an hour), {refused_hour:,.0f} in the last hour: "
               "apps got an error instead of their settings" if refused_day else "none in 24 h")
    facts = [fact("Requests", f"{day:,.0f} in 24 h, {recent:,.0f} in the last hour"),
             fact("Refused for its request limit", refused, status if refused_day else HEALTHY)]
    answers, answers_hour = split_counts(by_status, ["statuscode"], hour)
    if answers:
        facts.append(fact("Answers", "; ".join(f"{ANSWERS.get(code, code)} ({code}): {n:,.0f}"
                                               for (code,), n in sorted(answers.items(), key=lambda x: -x[1]) if n)))
    errors_hour = sum(n for (code,), n in answers_hour.items() if code.startswith("5"))
    if errors_hour:
        facts.append(fact("Azure's errors (5xx), last hour", f"{errors_hour:,.0f}", WARNING))
    used, used_hour = peak(quota), peak(quota, hour)
    if used is not None:
        facts.append(fact("Request quota used, highest hour", f"{used:g}% in 24 h, {used_hour or 0:g}% in the last hour",
                          limit_colour(used_hour)))
    slowest = peak(duration)
    if slowest is not None:
        facts.append(fact("Slowest hour, average answer", f"{slowest:,.0f} ms"))
    tier = ((row.get("sku") or {}).get("name") or "").lower()
    return {"title": "Requests, last 24 hours", "facts": facts, "note": (
        "From Azure's metrics. Over its limit, Azure answers 429 and the app gets no settings until it retries"
        + (": a Free store allows 1,000 requests a day, then refuses every request until the day ends." if tier == "free"
           else ": a Standard store may be throttled above 30,000 requests an hour (per replica)." if tier == "standard"
           else "."))}


def _readers(client, row_id, held, by_auth, keys_on):
    """Who holds a role allowing its settings to be read (from each role's permissions), plus how 24 h of requests
    signed in: Entra ID (only those holders) or an access key (anyone with it, unnamed)."""
    title = "Who can read its settings"
    signed = {SIGN_IN.get(k.lower(), k): n for (k,), n in split_counts(by_auth, ["authentication"], None)[0].items() if n}
    ordered = sorted(signed.items(), key=lambda x: -x[1])
    facts = [fact("Requests signed in with", "; ".join(f"{k}: {n:,.0f}" for k, n in ordered))] if signed else []
    keyed = signed.get(SIGN_IN["hmac"], 0)
    keys = ("on: anyone holding a key or connection string can read it too, and isn't named"
            + (f"; {keyed:,.0f} requests used one in 24 h" if keyed else "")) if keys_on \
        else "off: only signed-in identities with a role below"
    facts.append(fact("Access keys", keys))
    if held is None:
        return {"title": title, "facts": facts + [fact("Roles", "not readable")]}
    permissions = role_permissions(client, {r["role_id"] for r in held})
    readers = [r for r in held if app_identities.covers(r["scope"], row_id)
               and _allows(data_blocks(permissions.get(r["role_id"]) or []), READ_SETTINGS)]
    if not readers:
        return {"title": title, "facts": facts + [fact("Roles", "nobody holds a role that reads its settings")]}
    found, _ = app_identities.principal_names(getattr(client, "token_provider", None), readers)
    names, tenant = role_names(client, {r["role_id"] for r in readers}), app_identities.tenant_of(
        getattr(client, "token_provider", None))
    by_who = {}
    for r in readers:
        who = app_identities.describe_principal(r["principal_type"], (found.get(r["principal_type"]) or {}).get(
            r["principal_id"]), tenant, r["principal_id"])
        entry = by_who.setdefault(r["principal_id"], {"who": who, "roles": []})
        entry["roles"].append(f"{names.get(r['role_id']) or r['role_id']} on {_where(r['scope'])}")
    rows = sorted(by_who.values(), key=lambda e: (e["who"]["kind"] != "managed_identity_system", e["who"]["name"].lower()))
    facts += [fact(e["who"]["name"] or e["who"]["id"], f"{_kind(e['who'])}; " + ", ".join(e["roles"]))
              for e in rows[:HOLDERS_SHOWN]]
    if len(rows) > HOLDERS_SHOWN:
        facts.append(fact("More", f"{len(rows) - HOLDERS_SHOWN} others"))
    return {"title": f"{title} ({len(rows)})", "facts": facts, "note": (
        "From Azure: everyone whose role lets them read its settings, on the store or above it (a role's own "
        "permissions decide, so custom roles count). A request signed in with Entra ID comes from one of them; one "
        "made with an access key can't be traced to who made it.")}


def _kind(who):
    label = who.get("kind_label") or ""
    return f"{label} of {who['resource_label']}" if who.get("resource_label") else label


def _where(scope):
    parts = scope.lower().strip("/").split("/")
    if len(parts) == 2:
        return "its subscription"
    if len(parts) == 4:
        return f"resource group {scope.rstrip('/').split('/')[-1]}"
    return "management group " + scope.rstrip("/").split("/")[-1] if "managementgroups" in parts else "this store"


def _callers(client, logs, now):
    """Who asked in 24 h from its request logs: who (named by Entra), from which address (and what holds it)."""
    return log_section("Who asked, last 24 hours", logs, fact("Requests", "none logged in 24 h"),
                       lambda rows: _caller_table(client, rows, now))


def _caller_table(client, rows, now):
    names = directory_objects(client, [r.get("oid") for r in rows if r.get("oid")])
    owners = holders(client, [r.get("ip") for r in rows], [])
    table = [[_who(r, names), _from(r.get("ip"), owners), f"{r.get('hits') or 0:,.0f}",
              f"{r.get('limited') or 0:,.0f}", f"{(r.get('failed') or 0) + (r.get('refused') or 0):,.0f}",
              ago(moment(r.get("newest")), now), str(r.get("agent") or "")[:60]] for r in rows[:CALLERS_SHOWN]]
    return {"facts": [], "note": (
        "From the store's HttpRequest log in its workspace: requests by who signed in and from where. Refused counts "
        "Azure's errors and sign-ins it refused (401, 403). The client is what the caller says it is."), "table": {
        "columns": ["Who", "From", "Requests", "Over the limit", "Refused or failed", "Last", "Client"], "rows": table}}


def _who(r, names):
    if r.get("oid"):
        return principal(r["oid"], names.get(r["oid"]))
    return "someone with an access key" if r.get("key") else "not signed in"


def _from(ip, owners):
    found = [holder_name(h) for h in owners.get(ip) or []]
    return f"{ip} ({', '.join(found)})" if found else ip or "–"


def _replicas(replicas):
    return {"title": f"Replicas ({len(replicas)})", "facts": [
        fact(r.get("name"), f"{(r.get('location') or '–')}, {(r.get('properties') or {}).get('provisioningState') or '–'}",
             None if (r.get("properties") or {}).get("provisioningState") in (None, "Succeeded") else WARNING)
        for r in replicas]}


def _setup(row):
    """How it's set up, in words; never coloured: whether each matters depends on what the store holds."""
    p = row.get("properties") or {}
    days = p.get("softDeleteRetentionInDays") or 0
    revisions = p.get("defaultKeyValueRevisionRetentionPeriodInSeconds")
    key = ((p.get("encryption") or {}).get("keyVaultProperties") or {}).get("keyIdentifier")
    return {"title": "How it's set up", "facts": [
        fact("Tier", ((row.get("sku") or {}).get("name") or "").capitalize() or None),
        fact("Soft delete", f"on: a deleted store can be recovered for {days} days" if days
             else "off: a deleted store is gone for good"),
        fact("Purge protection", "on: a deleted store can't be purged before its days end" if p.get("enablePurgeProtection")
             else "off"),
        fact("Public network access", p.get("publicNetworkAccess") or "–"),
        fact("Old values kept", f"{int(revisions) // 86400} days" if revisions else None),
        fact("Encryption", "your own key in Key Vault" if key else "Microsoft's key")]}
