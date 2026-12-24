"""An Application Gateway's Details for an incident, from what Reader can see (Backend health itself is a POST): is a
backend down (healthy hosts by pool, 5xx by server), how many requests failed, what its WAF blocked and why, when its
listeners' certificates expire, and which TLS versions it takes. Its last hour, from Azure Monitor."""
import base64
from datetime import datetime, timezone
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

from .. import config, ids
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, counted, expiry_fact, fact, latest, total as summed
from .network_reads import ref

POOLS = "BackendSettingsPool eq '*'"
SHOWN = 5  # rules, servers and countries listed, the busiest first
ACTIONS = {"block": "blocked", "pass": "let through", "allow": "allowed by a rule", "log": "logged only",
           "matched": "matched a rule but let through (Detection)"}
# What a managed rule's ID range checks for (OWASP CRS and Microsoft's Default Rule Set), longest prefix first.
RULES = {"99001": "a known vulnerability (CVE)", "99005": "a web shell", "99030": "Microsoft threat intelligence",
         "99031": "SQL injection (Microsoft threat intelligence)", "200002": "a request body it couldn't parse",
         "200003": "a multipart body that failed strict checks", "200004": "a multipart body with an unmatched boundary",
         "911": "an HTTP method that isn't allowed", "913": "a security scanner", "920": "a request breaking HTTP rules",
         "921": "HTTP request smuggling or splitting", "930": "path traversal (local file inclusion)",
         "931": "remote file inclusion", "932": "remote command execution", "933": "PHP injection",
         "934": "a generic or Node.js attack", "941": "cross-site scripting", "942": "SQL injection",
         "943": "session fixation", "944": "a Java attack", "949": "too many rules matched (the anomaly score)"}
OLD_TLS = {"TLSv1_0": "TLS 1.0", "TLSv1_1": "TLS 1.1"}
# The TlsProtocol metric's values (lower case as Azure sends them) in words.
TLS_SEEN = {"tlsv1": "TLS 1.0", "tlsv1.1": "TLS 1.1", "tlsv1.2": "TLS 1.2", "tlsv1.3": "TLS 1.3", "nontls": "plain HTTP",
            "unknowntls": "an unknown TLS version"}
POLICY_MIN = {"AppGwSslPolicy20150501": "TLSv1_0", "AppGwSslPolicy20170401": "TLSv1_1",
              "AppGwSslPolicy20170401S": "TLSv1_2", "AppGwSslPolicy20220101": "TLSv1_2", "AppGwSslPolicy20220101S": "TLSv1_2"}


def sections(client, row, tolerant, limits=None, vault_entry=None):
    """Details sections for one gateway: up to nine metric reads and its WAF policy's GET, side by side.
    `vault_entry(vault name)`: the Secrets tab's kept list of that vault, for Key Vault certificates' expiry."""
    reads, p = Reads(client, row, tolerant), row.get("properties") or {}
    limits = limits or config.DEFAULTS["app_gateway"]
    policy_id = ref(p.get("firewallPolicy"))
    waf = [lambda: reads.get(policy_id) if policy_id else {},
           lambda: reads.series("AzwafTotalRequests", "Total", "PT1H", "Action eq '*'"),
           lambda: reads.series("AzwafSecRule", "Total", "PT1H", "RuleID eq '*'", top=SHOWN),
           lambda: reads.series("AzwafCustomRule", "Total", "PT1H", "CustomRuleID eq '*'", top=SHOWN),
           lambda: reads.series("AzwafTotalRequests", "Total", "PT1H", "CountryCode eq '*' and Action eq 'Block'", top=3)]
    healthy, unhealthy, statuses, servers, tls, *firewall = reads.all(
        lambda: reads.series("HealthyHostCount", "Average", "PT5M", POOLS),
        lambda: reads.series("UnhealthyHostCount", "Average", "PT5M", POOLS),
        lambda: reads.series("ResponseStatus", "Total", "PT1H", "HttpStatusGroup eq '*'"),
        lambda: reads.series("BackendResponseStatus", "Total", "PT1H", "BackendServer eq '*' and HttpStatusGroup eq '*'",
                             top=100),
        lambda: reads.series("TlsProtocol", "Total", "PT1H", "TlsProtocol eq '*'"),
        *(waf if policy_id or p.get("webApplicationFirewallConfiguration") else []))
    out = [_gateway(row, p), _backends(healthy, unhealthy, servers, limits), _responses(statuses, limits)]
    if firewall:
        built_in = (p.get("webApplicationFirewallConfiguration") or {}).get("firewallMode") or ""
        out.append(_firewall(policy_id, built_in, *firewall))
    return out + [_certificates(p, vault_entry), _tls(p, tls)]


def threshold_words(limits):
    """How a 5xx is coloured, for a Details note; one wording for every type the setting covers."""
    return (f"yellow at {limits['errors_warning_percent']}% of requests or {limits['errors_warning_count']:,} in the last "
            f"hour, red at {limits['errors_critical_percent']}% or {limits['errors_critical_count']:,}; a share counts from "
            f"{limits['errors_min']} (Settings → Thresholds → Server errors (5xx))")


def error_level(errors, total, limits):
    """5xx by share once there are `errors_min` of them (a quiet hour's 3 in 10 is noise), and by count at any volume
    (1% of a billion is ten million failures)."""
    share = errors * 100 / total if total else 0
    enough = errors >= limits["errors_min"]
    if errors >= limits["errors_critical_count"] or (enough and share >= limits["errors_critical_percent"]):
        return CRITICAL
    if errors >= limits["errors_warning_count"] or (enough and share >= limits["errors_warning_percent"]):
        return WARNING
    return HEALTHY if total else None


def _gateway(row, p):
    state, sku, auto = p.get("operationalState") or "", p.get("sku") or {}, p.get("autoscaleConfiguration") or {}
    capacity = (f"autoscale {auto.get('minCapacity')}–{auto.get('maxCapacity') or 'no maximum'} instances" if auto
                else f"fixed, {sku.get('capacity')} instances" if sku.get("capacity") else None)
    return {"title": "Application Gateway", "facts": [
        fact("Operational state", state, HEALTHY if state == "Running" else WARNING if state else None),
        fact("Tier", sku.get("tier")), fact("Capacity", capacity),
        fact("WAF policy", ids.name_of(ref(p.get("firewallPolicy"))) or (
            "built-in settings" if p.get("webApplicationFirewallConfiguration") else "none")),
        fact("Listeners", len(p.get("httpListeners") or [])), fact("Backend pools", len(p.get("backendAddressPools") or [])),
        fact("HTTP/2", "on" if p.get("enableHttp2") else "off")]}


def _pool_fact(label, good, bad):
    pool, _, setting = label.partition("~")
    name, total = f"{pool} (via {setting})" if setting else pool, round(good + bad)
    if not total:
        return fact(name, "no hosts reported")
    if round(bad) and not round(good):
        status, text = CRITICAL, f"none of {total} healthy: requests to it get 502 Bad Gateway"
    elif round(bad):
        status, text = WARNING, f"{round(bad)} of {total} unhealthy"
    else:
        status, text = HEALTHY, f"{total} of {total} healthy"
    return {**fact(name, text, status), "signal": "UnhealthyHostCount"}  # the health signal says it too: Overview once


def _servers(series):
    """Backend servers that answered 5xx, worst first: [(server, 5xx, all responses)]."""
    by_server = {}
    for s in series:
        server, group = s["dims"].get("backendserver") or s["label"], s["dims"].get("httpstatusgroup") or ""
        counts = by_server.setdefault(server, [0, 0])
        counts[1] += summed([s])
        counts[0] += summed([s]) if group == "5xx" else 0
    found = [(server, bad, total) for server, (bad, total) in by_server.items() if bad]
    return sorted(found, key=lambda x: (-x[1], x[0]))


def _share(bad, total):
    return f"{bad:,.0f} of {total:,.0f} ({bad * 100 / total:.1f}%)" if total else f"{bad:,.0f}"


def _backends(healthy, unhealthy, servers, limits):
    good, bad = latest(healthy), latest(unhealthy)
    facts = [_pool_fact(label, good.get(label, 0), bad.get(label, 0)) for label in sorted(set(good) | set(bad))]
    failing = _servers(servers)
    facts += [fact(f"{server} answered 5xx", _share(bad, total), error_level(bad, total, limits))
              for server, bad, total in failing[:SHOWN]]
    return {"title": "Backends now", "facts": facts or [fact("Backend hosts", "none reported in the last hour")],
            "note": "Healthy and unhealthy hosts by pool from Azure Monitor (Reader can't run Backend health; the newest "
                    "5 minutes), then the backend servers that answered 5xx in the last hour."}


def _responses(series, limits):
    groups = {s["dims"].get("httpstatusgroup") or s["label"]: summed([s]) for s in series}
    total, errors = sum(groups.values()), groups.get("5xx", 0)
    facts = [fact("Requests", f"{total:,.0f}")] + [fact(g, f"{groups[g]:,.0f}") for g in ("2xx", "3xx", "4xx") if g in groups]
    facts.append(fact("Server errors (5xx)", _share(errors, total), error_level(errors, total, limits)))
    return {"title": "Responses, last hour", "facts": facts, "note": (
        f"A 5xx is {threshold_words(limits)}. 502 means it couldn't reach a backend.")}


def rule_words(rule_id):
    meaning = next((RULES[rule_id[:n]] for n in (6, 5, 3) if rule_id[:n] in RULES), "")
    return f"{rule_id}: {meaning}" if meaning else rule_id


def _firewall(policy_id, built_in, policy, actions, rules, custom, countries):
    """What it blocked and why: information, not a colour (blocking is its job); Detection is how it's set up."""
    mode = ((policy.get("properties") or {}).get("policySettings") or {}).get("mode") or built_in
    name = ids.name_of(policy_id) or "built-in settings"
    facts = [fact("Policy", f"{name}, {mode} mode" if mode else name, WARNING if mode == "Detection" else None,
                  setting=True)]
    by_action = counted(actions, "action")
    facts += [fact(f"Requests {ACTIONS.get(a.lower(), a)}", f"{n:,.0f}") for a, n in by_action] or [
        fact("Requests inspected", "none in the last hour")]
    facts += [fact(f"Managed rule {rule_words(r)}", f"{n:,.0f} times") for r, n in counted(rules, "ruleid")[:SHOWN]]
    facts += [fact(f"Custom rule {r}", f"{n:,.0f} times") for r, n in counted(custom, "customruleid")[:SHOWN]]
    places = counted(countries, "countrycode")
    if places:
        facts.append(fact("Blocked requests came from", " · ".join(f"{c} {n:,.0f}" for c, n in places[:3])))
    return {"title": "Web application firewall, last hour", "facts": facts, "note": (
        "Blocks are the firewall doing its job, so they aren't coloured. One managed rule blocking a lot, from "
        "everywhere, can be a false positive stopping real users: its ID says what it looked for.")}


def _leaf_expiry(data):
    """(subject's common name, expiry) of the certificate a gateway serves, from its public data (PKCS#7 or DER)."""
    raw = base64.b64decode(data)
    try:
        certs = pkcs7.load_der_pkcs7_certificates(raw)
    except ValueError:
        certs = [x509.load_der_x509_certificate(raw)]
    leaf = next((c for c in certs if not any(o.issuer == c.subject for o in certs if o is not c)), certs[0])  # issues none
    names = leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return (names[0].value if names else ""), leaf.not_valid_after_utc


def _vault_expiry(secret_id, vault_entry):
    """(vault name, expiry or None, whether the vault is kept) for a Key Vault certificate, from the Secrets tab's
    kept list: no read here."""
    url = urlsplit(secret_id)
    vault, parts = url.hostname.split(".")[0], [x for x in url.path.split("/") if x]
    entry = vault_entry(vault) if vault_entry and len(parts) >= 2 else None
    kept = next((s for s in ((entry or {}).get("listed") or {}).get("secrets") or []
                 if str(s.get("name")).lower() == parts[1].lower()), None)
    exp = ((kept or {}).get("properties") or {}).get("attributes", {}).get("exp")
    return vault, (datetime.fromtimestamp(exp, timezone.utc) if isinstance(exp, (int, float)) else None), entry is not None


def _certificate(cert, used_by, vault_entry):
    p, name = cert.get("properties") or {}, cert.get("name")
    users = f"for {', '.join(used_by[:2])}{f' +{len(used_by) - 2} more' if len(used_by) > 2 else ''}, " if used_by else ""
    if p.get("keyVaultSecretId"):
        vault, expires, read = _vault_expiry(p["keyVaultSecretId"], vault_entry)
        if expires is None:
            return fact(name, f"{users}from Key Vault {vault}: " + (
                "no expiry in its kept list" if read else "open Secrets to read its expiry"))
        found = expiry_fact(name, expires.isoformat(), f"{users}from Key Vault {vault}, expires ")
    elif p.get("publicCertData"):
        try:
            subject, expires = _leaf_expiry(p["publicCertData"])
        except ValueError:
            return fact(name, f"{users}not readable")
        found = expiry_fact(name, expires.isoformat(), f"{users}{subject + ', ' if subject else ''}expires ")
    else:
        return fact(name, f"{users}no certificate data")
    return found if used_by else {**found, "status": None, "value": found["value"] + " · no listener uses it"}


def _certificates(p, vault_entry):
    used = {}
    for listener in p.get("httpListeners") or []:
        cert = ref((listener.get("properties") or {}).get("sslCertificate"))
        if cert:
            used.setdefault(cert, []).append(listener.get("name"))
    certs = p.get("sslCertificates") or []
    return {"title": f"Listener certificates ({len(certs)})" if certs else "Listener certificates",
            "facts": [_certificate(c, used.get((c.get("id") or "").lower(), []), vault_entry) for c in certs]
            or [fact("Certificates", "none: no HTTPS listener")],
            "note": "Red under 7 days or expired, yellow under 30. Key Vault ones are matched to the Secrets tab's "
                    "kept list, so open Secrets once to read them."}


def _tls(p, series):
    policy = p.get("sslPolicy") or {}
    lowest = policy.get("minProtocolVersion") or POLICY_MIN.get(policy.get("policyName") or "")
    name = policy.get("policyName") or policy.get("policyType") or "Azure's default"
    old = OLD_TLS.get(lowest or "")
    facts = [fact("Lowest TLS it accepts", f"{(lowest or '').replace('TLSv1_', 'TLS 1.') or 'not stated'} ({name})"
                  + (f": {old} is retired by browsers" if old else ""), WARNING if old else None, setting=True)]
    facts += [fact(f"Connections on {TLS_SEEN.get(v.lower(), v)}", f"{n:,.0f}") for v, n in counted(series, "tlsprotocol")]
    return {"title": "TLS", "facts": facts}
