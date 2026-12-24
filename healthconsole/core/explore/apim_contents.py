"""What an API Management service holds, for its Details: counts of APIs and products, its backends, subscriptions
that are suspended, expired or about to expire, certificates and custom domains against their expiry, and where it
sends telemetry. Names and dates only: never subscription keys, logger credentials or named values."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import CERT_WARN_DAYS, Reads, expiry_fact, fact, moment
from .scale_rules import plural

BACKENDS_SHOWN, NAMED = 50, 10
SCOPES = {"products": "product", "apis": "API"}
# hostnameConfigurations' type, in words.
DOMAIN_USE = {"proxy": "gateway", "management": "management API", "developerportal": "developer portal",
              "portal": "old developer portal", "scm": "Git repository", "configurationapi": "configuration API"}
LOGGERS = {"applicationInsights": "Application Insights", "azureEventHub": "Event Hubs", "azureMonitor": "Azure Monitor"}


def held(reads, row):
    """Its child reads side by side: {name: answer}."""
    rid = row["id"]
    names = ["apis", "products", "backends", "subscriptions", "suspended", "expired", "certificates", "loggers"]
    found = Reads.all(lambda: reads.get(f"{rid}/apis", params={"$top": "1"}),
                      lambda: reads.get(f"{rid}/products", params={"$top": "1"}),
                      lambda: reads.list(f"{rid}/backends", max_pages=10),
                      lambda: reads.list(f"{rid}/subscriptions"),
                      lambda: reads.get(f"{rid}/subscriptions", params={"$filter": "state eq 'suspended'", "$top": str(NAMED)}),
                      lambda: reads.get(f"{rid}/subscriptions", params={"$filter": "state eq 'expired'", "$top": str(NAMED)}),
                      lambda: reads.list(f"{rid}/certificates"),
                      lambda: reads.list(f"{rid}/loggers"))
    return dict(zip(names, found))


def sections(row, held, now):
    """What it holds; Certificates and domains."""
    return [_holds(held, now), _certificates(row, held["certificates"][0], held["backends"][0])]


def _count(answer):
    return answer.get("count") if isinstance(answer, dict) and answer.get("count") is not None else None


def _holds(held, now):
    backends, more_backends = held["backends"]
    subscriptions, more_subs = held["subscriptions"]
    groups = _backend_groups(backends)
    breakers = sum(1 for b in backends if (b.get("properties") or {}).get("circuitBreaker"))
    pools = sum(1 for b in backends if (b.get("properties") or {}).get("type") == "Pool")
    facts = [fact("APIs", _count(held["apis"])), fact("Products", _count(held["products"])),
             fact("Backends", f"{len(backends)}{'+' if more_backends else ''}" + (
                 f" ({len(groups)} different)" if len(groups) < len(backends) else "") + (
                 f"; {breakers} with a circuit breaker" if breakers else "") + (f"; {plural(pools, 'load-balanced pool')}" if pools else "")),
             fact("Subscriptions (keys)", f"{len(subscriptions)}{'+' if more_subs else ''}")]
    for state, means in (("suspended", "calls with its key are refused until someone activates it again"),
                         ("expired", "calls with its key are refused; it needs a later end date or a new subscription")):
        answer = held[state] if isinstance(held[state], dict) else {}
        listed = answer.get("value") or []
        if listed:
            names = "; ".join(_sub_name(s) for s in listed[:NAMED])
            facts.append(fact(f"Subscriptions (keys) {state}", f"{_count(answer) or len(listed)}: {names}. {means}"))
    soon = sorted(((moment((s.get("properties") or {}).get("expirationDate")), s) for s in subscriptions
                   if (s.get("properties") or {}).get("state") == "active"), key=lambda x: x[0] or now)
    for when, s in [x for x in soon if x[0] and now <= x[0] <= now + timedelta(days=CERT_WARN_DAYS)][:NAMED]:
        facts.append(expiry_fact(f"Subscription {_sub_name(s)} expires", s["properties"]["expirationDate"]))
    telemetry = sorted({LOGGERS.get((lg.get("properties") or {}).get("loggerType"), (lg.get("properties") or {}).get("loggerType"))
                        for lg in held["loggers"][0]} - {None})
    facts.append(fact("Sends telemetry to", ", ".join(telemetry) if telemetry else "nowhere: no logger set"))
    rows = [[*key, names[0] if len(names) == 1 else f"{len(names)}: " + ", ".join(names[:3]) + (", …" if len(names) > 3 else "")]
            for key, names in list(groups.items())[:BACKENDS_SHOWN]]
    return {"title": "What it holds", "facts": facts, "note": (
        "Subscriptions expiring within 30 days are read from the first 500" + (", and there are more" if more_subs else "")
        + (f". Backends with the same title, address, kind and circuit breaker are one row, with how many and their "
           f"names (a policy picks a backend by name); the table shows the first {BACKENDS_SHOWN} rows" if rows else "") + "."),
        "table": {"columns": ["Backend", "Address", "Kind", "Circuit breaker", "Names"], "rows": rows} if rows else None}


def _backend_groups(backends):
    """{(title, address, kind, circuit breaker): names}: services often hold many identical backends under other names."""
    groups = {}
    for b in backends:
        p = b.get("properties") or {}
        key = (p.get("title") or b.get("name"), _address(p.get("url")), "pool" if p.get("type") == "Pool" else "single",
               "yes" if p.get("circuitBreaker") else "no")
        groups.setdefault(key, []).append(b.get("name"))
    return groups


def _sub_name(s):
    """"Partner A, for product starter"; one with no display name by its ID, and whose it is when it has an owner."""
    p = s.get("properties") or {}
    scope = (p.get("scope") or "").rstrip("/").split("/")
    what = ("all APIs" if scope[-1:] == ["apis"] else f"{SCOPES.get(scope[-2], scope[-2])} {scope[-1]}"
            if len(scope) >= 2 and scope[-2] in SCOPES else None)
    name = p.get("displayName") or f"unnamed (ID {s.get('name')}" + (", a developer portal user's)" if p.get("ownerId") else ")")
    return name + (f", for {what}" if what else "")


def _address(url):
    return (url or "").split("?")[0] or None


def _used(backends):
    """{certificate name or thumbprint, lower case: how many backends present it}; only those two credential fields."""
    found = {}
    for b in backends:
        creds = (b.get("properties") or {}).get("credentials") or {}
        for key in {i.rsplit("/", 1)[-1].lower() for i in creds.get("certificateIds") or []} | {
                t.lower() for t in creds.get("certificate") or []}:
            found[key] = found.get(key, 0) + 1
    return found


def _cert_name(c):
    """Its subject's CN, else its name in the service (what a backend refers to)."""
    subject = (c.get("properties") or {}).get("subject") or ""
    cn = next((part.strip()[3:] for part in subject.split(",") if part.strip().upper().startswith("CN=")), "")
    return cn or c.get("name")


def _certificates(row, certificates, backends):
    """Problems as lines (they reach Overview); every domain's and uploaded certificate in one table, soonest first."""
    facts, rows, used, unused_expiring = [], [], _used(backends), []
    for h in (row.get("properties") or {}).get("hostnameConfigurations") or []:
        expiry = (h.get("certificate") or {}).get("expiry")
        if not expiry:
            continue
        use = DOMAIN_USE.get((h.get("type") or "").lower(), (h.get("type") or "").lower())
        found = expiry_fact(f"Domain {h.get('hostName')} ({use})", expiry, "from Key Vault, " if h.get("keyVaultId") else "")
        if found["status"] != HEALTHY:
            facts.append(found)
        rows.append((expiry, [h.get("hostName"), f"custom domain: {use}", expiry_fact("", expiry)["value"],
                              "Key Vault" if h.get("keyVaultId") else "the service"]))
    for c in certificates:
        p = c.get("properties") or {}
        name, expiry, kept = _cert_name(c), p.get("expirationDate"), "Key Vault" if p.get("keyVault") else "the service"
        users = used.get((c.get("name") or "").lower(), 0) or used.get((p.get("thumbprint") or "").lower(), 0)
        use = f"uploaded; {plural(users, 'backend')} present{'s' if users == 1 else ''} it" if users else "uploaded; no backend uses it"
        rows.append((expiry or "~", [name, use, expiry_fact("", expiry)["value"] if expiry else None, kept]))
        found = expiry_fact(f"Certificate {name}", expiry, "from Key Vault, " if p.get("keyVault") else "") if expiry else None
        if not found or found["status"] == HEALTHY:
            continue
        if users:
            expired = found["status"] == CRITICAL
            facts.append({**found, "status": WARNING, "value": f"{found['value']}; "
                          f"{users} backend{' presents' if users == 1 else 's present'} it"
                          + ("; a backend checking it refuses the call" if expired else "")})
        else:
            unused_expiring.append(name)
    if unused_expiring:
        facts.append(fact("Expired or expiring, no backend uses them", f"{len(unused_expiring)}: "
                          + "; ".join(unused_expiring[:NAMED]) + (", …" if len(unused_expiring) > NAMED else "")
                          + " (a policy still might; otherwise they can be deleted)"))
    if not rows:
        return {"title": "Certificates and domains", "facts": [fact("Certificates", "none, and no custom domains")]}
    if not facts:
        facts.append(fact("Expiry", f"none of its {len(rows)} certificates expires within {CERT_WARN_DAYS} days", HEALTHY))
    return {"title": "Certificates and domains", "facts": facts, "note": (
        "Lines: what needs attention. A custom domain's certificate: yellow under 30 days, red under 7 or expired (callers "
        "refuse it). One a backend presents: yellow under 30 days or expired (only a backend that checks it refuses the "
        "call). Expired ones no backend uses aren't coloured. The table: every custom domain's certificate and every one "
        "uploaded to it, soonest to expire first; one kept in Key Vault renews when the vault's does."),
        "table": {"columns": ["Certificate", "Used for", "Expires", "Kept in"],
                  "rows": [r for _, r in sorted(rows, key=lambda x: x[0])]}}
