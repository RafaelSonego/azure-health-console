"""A Front Door profile's Details for an incident (its setup, routes and origins' probes are on the Network tab): its
requests and 5xx over 24 hours by origin and endpoint, which origin failed and why (its access log), what its WAF
blocked, and its certificates against their expiry. Reads only: metrics, two child lists and one log query."""
import re
from datetime import timedelta

from ..model import HEALTHY, WARNING
from .app_gateway import error_level, rule_words, threshold_words
from .details_parts import (CERT_WARN_DAYS, Reads, counted, expiry_fact, fact, moment, newest, split_counts, summed)
from . import front_door_logs
from .scale_rules import plural

SHOWN = 5
# WAF blocks turn yellow when the last hour has this many times the day's hourly average, and at least RISING_MIN.
RISING, RISING_MIN = 3, 100
ACTIONS = {"allow": "allowed", "block": "blocked", "log": "logged only", "redirect": "redirected",
           "anomalyscoring": "scored, not blocked", "jschallenge": "sent a JavaScript challenge", "captcha": "sent a CAPTCHA"}


def sections(client, row, tolerant, limits):
    """Requests, Which origin failed and why, Web application firewall, Certificates and domains."""
    if "AzureFrontDoor" not in ((row.get("sku") or {}).get("name") or ""):
        return []  # a classic CDN profile: the generic facts only
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    hour_start = day.now - timedelta(hours=1)
    codes, origins, endpoints, total, origin_time, cache, actions, rules, secrets, domains = Reads.all(
        lambda: day.series("RequestCount", "Total", "PT5M", "HttpStatusGroup eq '*'"),
        lambda: day.series("OriginRequestCount", "Total", "PT5M", "HttpStatusGroup eq '5XX' and Origin eq '*'", 10),
        lambda: day.series("RequestCount", "Total", "PT1H", "HttpStatusGroup eq '5XX' and Endpoint eq '*'", 10),
        lambda: day.series("TotalLatency", "Average", "PT1H"),
        lambda: day.series("OriginLatency", "Average", "PT1H"),
        lambda: day.series("ByteHitRatio", "Average", "PT1H"),
        lambda: day.series("WebApplicationFirewallRequestCount", "Total", "PT5M", "Action eq '*'"),
        lambda: day.series("WebApplicationFirewallRequestCount", "Total", "PT1H", "RuleName eq '*' and Action ne 'Allow'", SHOWN),
        lambda: day.list(f"{row['id']}/secrets"),
        lambda: day.list(f"{row['id']}/customDomains"))
    timeout = (row.get("properties") or {}).get("originResponseTimeoutSeconds") or 60
    by_code, recent = split_counts(codes, ("httpstatusgroup",), hour_start)
    out = [_requests(by_code, recent, origins, endpoints, total, origin_time, cache, hour_start, limits),
           front_door_logs.failed(day, timeout, bool(by_code.get(("5xx",))))]
    if actions:
        out.append(_firewall(actions, rules, hour_start))
    return out + [_certificates(secrets[0], domains[0], day.now)]


def _requests(by_code, recent, origins, endpoints, total, origin_time, cache, hour_start, limits):
    all_day, all_hour = sum(by_code.values()), sum(recent.values())
    errors, errors_hour = by_code.get(("5xx",), 0), recent.get(("5xx",), 0)
    facts = [fact("Requests", f"{all_day:,.0f} in 24 h, {all_hour:,.0f} in the last hour")]
    if errors:
        facts.append(fact("Server errors (5xx)", f"{errors_hour:,.0f} in the last hour, {errors:,.0f} in 24 h",
                          error_level(errors_hour, all_hour, limits) if errors_hour else None))
    else:
        facts.append(fact("Server errors (5xx)", "none in 24 h", HEALTHY if all_day else None))
    worst = sorted(((s["dims"].get("origin") or s["label"], summed([s]), summed([s], hour_start)) for s in origins),
                   key=lambda x: (-x[2], -x[1]))  # failing now first
    if any(n for _, n, _ in worst):
        facts.append(fact("Origins with the most 5xx, now first", ", ".join(
            f"{o} {n:,.0f} ({h:,.0f} in the last hour)" for o, n, h in worst[:SHOWN] if n)))
    top = counted(endpoints, "endpoint")[:SHOWN]
    if top:
        facts.append(fact("Endpoints with the most 5xx", ", ".join(f"{e} {n:,.0f}" for e, n in top)))
    refused = by_code.get(("4xx",), 0)
    if refused:
        facts.append(fact("Refused (4xx)", f"{refused:,.0f} in 24 h: a request the caller got wrong, or one its WAF blocked"))
    whole, behind, cached = newest(total), newest(origin_time), newest(cache)
    if whole is not None and all_hour:
        facts.append(fact("Average time, last hour", f"{whole:,.0f} ms to answer callers" + (
            f"; the origin's own answers took {behind:,.0f} ms (cached answers skip it)" if behind is not None else "")))
    if cached is not None and all_hour:
        facts.append(fact("Served from its cache, last hour", f"{cached:.0f}% of the bytes"))
    return {"title": "Requests", "facts": facts, "note": (
        f"From Azure Monitor over 24 hours. A 5xx is {threshold_words(limits)}. Azure counts a 5xx the origin sent and "
        "one Front Door made the same way; the next section tells them apart.")}


def _firewall(actions, rules, hour_start):
    """What its WAF did; blocks are its job, so only a sudden rise in them is coloured."""
    day, recent = split_counts(actions, ("action",), hour_start)
    facts = [fact(f"Requests {ACTIONS.get(a, a)}", f"{recent.get((a,), 0):,.0f} in the last hour, {n:,.0f} in 24 h")
             for (a,), n in sorted(day.items(), key=lambda x: -x[1]) if n]
    blocks, blocks_hour = day.get(("block",), 0), recent.get(("block",), 0)
    usual = (blocks - blocks_hour) / 23
    if blocks_hour >= RISING_MIN and blocks_hour >= RISING * usual:
        facts.append(fact("Blocks rising", f"{blocks_hour:,.0f} in the last hour against about {usual:,.0f} an hour "
                          "before: an attack, or a rule stopping real users", WARNING))
    for rule, n in counted(rules, "rulename"):
        facts.append(fact(f"Rule {_rule(rule)}", f"acted on {n:,.0f} requests in 24 h (blocked, logged or challenged)"))
    return {"title": "Web application firewall", "facts": facts or [fact("Requests inspected", "none in 24 h")], "note": (
        f"From Azure Monitor over 24 hours. Blocks are the firewall doing its job, so they're coloured only when the last "
        f"hour has {RISING} times the usual hour and at least {RISING_MIN}. One rule blocking a lot can be a false "
        "positive stopping real users: its name says what it looked for.")}


def _rule(name):
    """A managed rule's name with what it checks for, from its ID at the end (App Gateway's words)."""
    found = re.search(r"(\d{5,6})$", name or "")
    meaning = rule_words(found.group(1)).partition(": ")[2] if found else ""
    return f"{name} ({meaning})" if meaning else name


def _certificates(secrets, domains, now):
    """Problems as lines; every certificate in one table with the domains it serves, soonest to expire first."""
    serves, waiting = {}, {}
    for d in domains:
        p = d.get("properties") or {}
        secret = (((p.get("tlsSettings") or {}).get("secret") or {}).get("id") or "").lower()
        if secret:
            serves.setdefault(secret, []).append(p.get("hostName") or d.get("name"))
            if p.get("domainValidationState") not in (None, "Approved"):
                waiting.setdefault(secret, []).append(p.get("hostName") or d.get("name"))
    facts, rows = [], []
    for s in secrets:
        prm = (s.get("properties") or {}).get("parameters") or {}
        managed, expiry = prm.get("type") == "ManagedCertificate", prm.get("expirationDate")
        name = prm.get("subject") or ((prm.get("secretSource") or {}).get("id") or "").rstrip("/").split("/")[-1] or s.get("name")
        hosts = serves.get((s.get("id") or "").lower(), [])
        renewal = ("automatic" if managed else "the latest version from Key Vault" if prm.get("useLatestVersion")
                   else f"pinned to version {prm.get('secretVersion') or '?'}")
        rows.append((expiry or "~", [name, ", ".join(hosts) or "no domain", "managed by Azure" if managed else
                                     "your own, from Key Vault", expiry_fact("", expiry)["value"] if expiry else None, renewal]))
        facts += _certificate_facts(name, prm, expiry, managed, waiting.get((s.get("id") or "").lower()), hosts, now)
    if not rows:
        return {"title": "Certificates and domains", "facts": [fact("Certificates", "none: only its endpoints' own names answer")]}
    facts.sort(key=lambda f: bool(f.get("setting")))  # problems first, how it's set up after
    if not facts:
        facts.append(fact("Expiry", f"nothing expires within {CERT_WARN_DAYS} days or waits for a renewal it can't get "
                          f"({plural(len(rows), 'certificate')})", HEALTHY))
    return {"title": "Certificates and domains", "facts": facts, "note": (
        "A certificate Azure manages renews by itself while its domain stays validated: yellow only when it expires "
        "within 30 days and a domain it serves isn't validated, red once expired. Your own: yellow under 30 days, red "
        "under 7. Pinned to one version, a renewed certificate in Key Vault isn't picked up (how it's set up). Domain "
        "validation itself is on the Network tab."),
        "table": {"columns": ["Certificate", "Serves", "Kind", "Expires", "Renewal"],
                  "rows": [r for _, r in sorted(rows, key=lambda x: x[0])]}}


def _certificate_facts(name, prm, expiry, managed, waiting, hosts, now):
    """Azure renews a managed one by itself: it's a problem once expired, or near expiry while a domain isn't validated."""
    found, facts = expiry_fact(f"Certificate {name}", expiry) if expiry else None, []
    if found and managed and hosts and moment(expiry) and moment(expiry) <= now:
        facts.append({**found, "value": f"{found['value']}; callers to {', '.join(hosts)} get a certificate error"
                      + (f"; Azure couldn't renew it: {', '.join(waiting)} isn't validated" if waiting else "")})
    elif found and managed and found["status"] != HEALTHY and waiting:
        facts.append({**found, "status": WARNING, "value": f"{found['value']}; Azure can't renew it until "
                      f"{', '.join(waiting)} validates"})
    elif found and not managed and found["status"] != HEALTHY:
        facts.append(found)
    if not managed and hosts and prm.get("useLatestVersion") is False:
        facts.append(fact(f"Certificate {name} renewal", f"pinned to version {prm.get('secretVersion') or '?'}: a renewed "
                          "certificate in Key Vault isn't picked up until someone changes it", WARNING, setting=True))
    return facts
