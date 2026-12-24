"""The Network tab at the edge: a Front Door profile (routes, origins and whether they answer its probes, custom
domains, the WAF on them) and a WAF policy (what it blocks and what it protects), for App Gateway and Front Door
alike. Each returns {facts, sections, hosts, path_ids}, red where the data says requests fail. Reads only."""
from .. import ids
from ..model import CRITICAL, HEALTHY, WARNING
from . import network_reads as nr
from .network_reads import fact, line, props, read, ref, section

FD_API = "2024-02-01"
# A custom domain's validation: anything but these leaves it without a certificate (or about to lose it).
VALIDATED = {"Approved": HEALTHY, "Pending": WARNING, "Submitting": WARNING, "PendingRevalidation": WARNING,
             "RefreshingValidationToken": WARNING}
LINK_STATUS = {"Approved": HEALTHY, "Pending": WARNING}


def _get(client, path, errors, what):
    return read(errors, what, lambda: client.get_paged(path, FD_API), [])


def _front_door(client, target, errors, limits):
    sku = (target.get("sku") or {}).get("name") or ""
    if "AzureFrontDoor" not in sku:
        return {"facts": [fact("SKU", sku, note="A classic CDN profile: its endpoints and origins show in the portal.")]}
    pid = target["id"]
    endpoints, groups, domains, policies = nr.each([
        lambda: _get(client, f"{pid}/afdEndpoints", errors, "endpoints"),
        lambda: _get(client, f"{pid}/originGroups", errors, "origin groups"),
        lambda: _get(client, f"{pid}/customDomains", errors, "custom domains"),
        lambda: _get(client, f"{pid}/securityPolicies", errors, "security policies")], lambda fetch: fetch())
    routes = nr.each(endpoints, lambda e: (e, _get(client, f"{e['id']}/routes", errors, "routes")))
    origins = nr.each(groups, lambda g: (g, _get(client, f"{g['id']}/origins", errors, "origins")))
    health = nr.metric(client, pid, "OriginHealthPercentage", "Average", errors, metric_filter="Origin eq '*'")
    names = {(d.get("id") or "").lower(): props(d).get("hostName") or d.get("name") for d in domains}
    names.update({(e.get("id") or "").lower(): props(e).get("hostName") or e.get("name") for e in endpoints})
    group_facts, origin_section = _origins(origins, {k.lower(): v for k, v in health.items()})
    hosts = [(h, None, 443) for h in names.values()]
    return {"facts": [fact("Tier", sku.split("_")[0]), fact("Endpoints", len(endpoints)),
                      fact("Origin response timeout", f"{props(target).get('originResponseTimeoutSeconds') or 60} seconds"),
                      *group_facts],
            "sections": [_routes(routes, names), origin_section, _domains(domains), _security(policies, names)],
            "hosts": hosts, "path_ids": [ref((props(p).get("parameters") or {}).get("wafPolicy")) for p in policies]}


def _routes(routes, names):
    out = []
    for endpoint, found in routes:
        own = props(endpoint).get("hostName")
        for r in found:
            p = props(r)
            domains = ([own] if p.get("linkToDefaultDomain") == "Enabled" and own else []) + [
                names.get(ref(d), ids.name_of(ref(d))) for d in p.get("customDomains") or []]
            out.append(line(r.get("name"), endpoint.get("name"), ", ".join(domains) or "none",
                            ", ".join(p.get("patternsToMatch") or []), ids.name_of(ref(p.get("originGroup"))),
                            p.get("forwardingProtocol"), "on" if p.get("httpsRedirect") == "Enabled" else "off",
                            (p.get("enabledState") or "").lower() or "–"))
    return section("fd-routes", "Routes", ["Route", "Endpoint", "Domains", "Paths", "Origin group", "Forwards over",
                                           "Redirects HTTP to HTTPS", "Enabled"], out, "" if out else "No routes: it serves nothing.")


def _origins(origins, health):
    """(a fact per origin group whose origins are all off, the origins table with each one's probe answers)."""
    facts, out = [], []
    for group, found in origins:
        gp = props(group)
        probe = gp.get("healthProbeSettings") or {}
        check = " ".join(str(x) for x in (probe.get("probeRequestType"), probe.get("probeProtocol"), probe.get("probePath")) if x)
        if found and all((props(o).get("enabledState") or "") == "Disabled" for o in found):
            facts.append(fact(f"Origin group {group.get('name')}", "every origin disabled", CRITICAL,
                              "Routes to it have nowhere to send requests: they fail."))
        for o in found:
            out.append(_origin(group.get("name"), o, check or "off", health))
    reported = bool(health)
    note = "" if reported else "Front Door reported no origin health in the last 30 minutes."
    return facts, section("fd-origins", "Origins", ["Origin group", "Origin", "Host", "Enabled", "Priority / weight",
                                                    "Private link", "Health probe", "Probes answered"], out, note)


def _origin(group, origin, check, health):
    p = props(origin)
    link = p.get("sharedPrivateLinkResource") or {}
    link_state = link.get("status") or ""
    key = f"{p.get('hostName') or ''}:{p.get('httpsPort') or 443}".lower()
    answered = nr.latest(health.get(key) or [])
    on = (p.get("enabledState") or "Enabled") != "Disabled"
    status, note = None, ""
    if link_state and link_state != "Approved":  # left empty by Azure on many origins: then not judged
        status = LINK_STATUS.get(link_state, CRITICAL)
        note = f"Private link {link_state}: Front Door can't reach it until the owner approves the connection."
    elif on and answered is not None:
        status = HEALTHY if answered >= 100 else CRITICAL if answered == 0 else WARNING
        note = ("No probe gets an answer: Front Door sends it nothing." if status == CRITICAL else
                "Some probes fail: it drops in and out of rotation." if status == WARNING else "")
    return line(group, origin.get("name"), p.get("hostName"), "on" if on else "off",
                f"{p.get('priority')} / {p.get('weight')}",
                " ".join(x for x in (ids.name_of(ref(link.get("privateLink"))), f"({link_state})" if link_state else "") if x)
                if link else "no",
                check, "–" if answered is None else f"{round(answered)}%", status=status, note=note)


def _domains(domains):
    out = []
    for d in domains:
        p = props(d)
        state, tls = p.get("domainValidationState") or "", p.get("tlsSettings") or {}
        status = VALIDATED.get(state, CRITICAL if state else None)
        note = ("" if status in (None, HEALTHY) else
                "Validation is due: the certificate isn't renewed until it passes." if state == "PendingRevalidation" else
                "Not validated yet: no certificate, so browsers refuse it." if status == WARNING else
                f"Validation {state}: no certificate, so browsers refuse it.")
        out.append(line(p.get("hostName"), state, "managed by Azure" if tls.get("certificateType") == "ManagedCertificate"
                        else "your own" if tls.get("certificateType") else "–", tls.get("minimumTlsVersion"),
                        ids.name_of(ref(p.get("azureDnsZone"))) or "–", status=status, note=note))
    return section("fd-domains", "Custom domains", ["Domain", "Validation", "Certificate", "Minimum TLS", "Azure DNS zone"],
                   out, "" if out else "No custom domains: only the endpoints' own names answer.")


def _security(policies, names):
    out = []
    for policy in policies:
        params = props(policy).get("parameters") or {}
        waf = ref(params.get("wafPolicy"))
        covered = [names.get(ref(d), ids.name_of(ref(d))) for a in params.get("associations") or [] for d in a.get("domains") or []]
        out.append(line(ids.name_of(waf) or policy.get("name"), ", ".join(covered) or "none", link=waf or None))
    return section("fd-waf", "Web application firewall", ["WAF policy", "Domains it inspects"], out,
                   "" if out else "No WAF policy: requests reach the origins uninspected.")


# ----------------------------------------------------------------- WAF policies

def _waf(client, target, errors, limits):
    """A WAF policy, App Gateway's or Front Door's: one shape, their fields named a little differently."""
    p = props(target)
    settings, managed = p.get("policySettings") or {}, p.get("managedRules") or {}
    mode, state = settings.get("mode") or "", settings.get("state") or settings.get("enabledState") or ""
    sets = [" ".join(x for x in (s.get("ruleSetType"), s.get("ruleSetVersion")) if x) for s in managed.get("managedRuleSets") or []]
    body = settings.get("requestBodyCheck")
    custom = p.get("customRules") or []  # a list on App Gateway's, {"rules": […]} on Front Door's
    custom = (custom.get("rules") or []) if isinstance(custom, dict) else custom
    protects = _protects(p)
    facts = [fact("Mode", mode, WARNING if mode == "Detection" else None,
                  "Detection: it logs attacks and blocks nothing." if mode == "Detection" else "", setting=True),
             fact("State", state, WARNING if state == "Disabled" else None,
                  "Off: it inspects nothing." if state == "Disabled" else "", setting=True),
             fact("Managed rule sets", sets or "none"),
             fact("Checks request bodies", "on" if body in (True, "Enabled") else "off" if body is not None else "–"),
             fact("Exclusions", len(managed.get("exclusions") or []), note="Parts of requests the managed rules skip."),
             fact("Protects", len(protects), note="" if protects else "Attached to nothing: it inspects no traffic.")]
    rules = [line(r.get("priority"), r.get("name"), r.get("ruleType"), r.get("action"),
                  (r.get("state") or r.get("enabledState") or "Enabled").lower())
             for r in sorted(custom, key=lambda r: r.get("priority") or 0)]
    return {"facts": facts, "path_ids": [ids.top_level(i) for i in protects],
            "sections": [section("waf-rules", "Custom rules, by priority", ["Priority", "Name", "Type", "Action", "Enabled"],
                                 rules, "" if rules else "No custom rules: only the managed rule sets apply."),
                         section("waf-protects", "What it protects", ["Name", "Kind", "On"],
                                 [_protected(i) for i in protects])]}


def _protects(p):
    keys = ("applicationGateways", "httpListeners", "pathBasedRules", "securityPolicyLinks", "frontendEndpointLinks")
    return [ref(x) for k in keys for x in p.get(k) or [] if ref(x)]


def _protected(resource_id):
    kind = ids.resource_type_of(resource_id).rsplit("/", 1)[-1]
    words = {"applicationgateways": "application gateway", "httplisteners": "listener", "pathbasedrules": "path rule",
             "securitypolicies": "Front Door security policy", "frontendendpoints": "Front Door frontend"}.get(kind, kind)
    top = ids.top_level(resource_id)
    return line(ids.name_of(resource_id), words, "–" if top == resource_id else ids.name_of(top), link=top)


VIEWS = {
    "microsoft.cdn/profiles": _front_door,
    "microsoft.network/applicationgatewaywebapplicationfirewallpolicies": _waf,
    "microsoft.network/frontdoorwebapplicationfirewallpolicies": _waf,
}
