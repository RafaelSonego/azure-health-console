"""The Network tab at the edge: a Front Door profile's routes, origins, domains and WAF, and a WAF policy's mode and
what it protects, red where requests fail."""
from healthconsole.core.explore import network_path
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import FakeClient, metric_answer, rid

FD = rid("edge", "Microsoft.Cdn/profiles", "shop-fd")
ENDPOINT = f"{FD}/afdEndpoints/shop"
GROUP = f"{FD}/originGroups/web"
DOMAIN = f"{FD}/customDomains/www"
WAF = rid("edge", "Microsoft.Network/frontdoorWebApplicationFirewallPolicies", "shopwaf")
AGW = rid("edge", "Microsoft.Network/applicationGateways", "shop-agw")


def row(resource_id, kind, properties, **extra):
    return {"id": resource_id, "name": resource_id.rsplit("/", 1)[-1], "type": kind, "properties": properties, **extra}


def section(out, kind):
    return next(s for s in out["sections"] if s["kind"] == kind)


def facts(out):
    return {f["label"]: f for f in out["facts"]}


def origin(name, host, enabled="Enabled", link=None):
    return {"name": name, "properties": {"hostName": host, "httpsPort": 443, "enabledState": enabled, "priority": 1,
                                         "weight": 50, "sharedPrivateLinkResource": link}}


def front_door(origins, domains=(), policies=(), health=None):
    profile = row(FD, "microsoft.cdn/profiles", {"originResponseTimeoutSeconds": 30}, sku={"name": "Premium_AzureFrontDoor"})
    route = {"name": "all", "properties": {"linkToDefaultDomain": "Enabled", "customDomains": [{"id": DOMAIN}],
                                           "patternsToMatch": ["/*"], "originGroup": {"id": GROUP},
                                           "forwardingProtocol": "HttpsOnly", "httpsRedirect": "Enabled", "enabledState": "Enabled"}}
    gets = {"Microsoft.Insights/metrics": metric_answer({"OriginHealthPercentage": health or {}}),
            "/routes": {"value": [route]}, "/origins": {"value": origins},
            "/afdEndpoints": {"value": [{"id": ENDPOINT, "name": "shop", "properties": {"hostName": "shop-abc.z01.azurefd.net"}}]},
            "/originGroups": {"value": [{"id": GROUP, "name": "web", "properties": {"healthProbeSettings": {
                "probeRequestType": "HEAD", "probeProtocol": "Https", "probePath": "/health"}}}]},
            "/customDomains": {"value": list(domains)}, "/securityPolicies": {"value": list(policies)}}
    return network_path.network_path(FakeClient([profile], gets=gets), FD)


def domain(state, host="www.shop.example"):
    return {"id": DOMAIN, "name": "www", "properties": {"hostName": host, "domainValidationState": state, "tlsSettings": {
        "certificateType": "ManagedCertificate", "minimumTlsVersion": "TLS12"}}}


def test_front_door_routes_name_every_domain_they_serve_and_the_checks_cover_them():
    out = front_door([origin("a", "a.shop.example")], [domain("Approved")])
    assert section(out, "fd-routes")["rows"][0]["cells"] == [
        "all", "shop", "shop-abc.z01.azurefd.net, www.shop.example", "/*", "web", "HttpsOnly", "on", "enabled"]
    assert {c["names"][0] for c in out["commands"]} == {"shop-abc.z01.azurefd.net", "www.shop.example"}
    assert facts(out)["Origin response timeout"]["value"] == "30 seconds"


def test_an_origin_is_judged_by_its_probes_answers_matched_by_host_and_port():
    health = {"up.shop.example:443": [100, 100], "down.shop.example:443": [50, 0], "flaky.shop.example:443": [100, 60]}
    out = front_door([origin("up", "up.shop.example"), origin("down", "down.shop.example"),
                      origin("flaky", "flaky.shop.example"), origin("quiet", "quiet.shop.example")], health=health)
    rows = {r["cells"][1]: r for r in section(out, "fd-origins")["rows"]}
    assert [rows[n]["status"] for n in ("up", "down", "flaky", "quiet")] == [HEALTHY, CRITICAL, WARNING, None]
    assert rows["down"]["cells"][-1] == "0%" and rows["quiet"]["cells"][-1] == "–"
    assert rows["up"]["cells"][6] == "HEAD Https /health" and section(out, "fd-origins")["note"] == ""
    assert "no origin health" in section(front_door([origin("up", "up.shop.example")]), "fd-origins")["note"]


def test_a_group_with_every_origin_disabled_is_red_and_a_private_link_is_judged_only_when_azure_says():
    off = front_door([origin("a", "a.x", "Disabled"), origin("b", "b.x", "Disabled")])
    assert facts(off)["Origin group web"]["status"] == CRITICAL
    assert "Origin group web" not in facts(front_door([origin("a", "a.x", "Disabled"), origin("b", "b.x")]))
    pls = {"id": rid("app", "Microsoft.Network/privateLinkServices", "agw-pls")}
    rows = section(front_door([origin("p", "p.x", link={"privateLink": pls, "status": "Pending"}),
                               origin("q", "q.x", link={"privateLink": pls, "status": None})]), "fd-origins")["rows"]
    assert (rows[0]["status"], rows[0]["cells"][5]) == (WARNING, "agw-pls (Pending)")
    assert (rows[1]["status"], rows[1]["cells"][5]) == (None, "agw-pls")


def test_a_custom_domain_not_validated_has_no_certificate():
    states = {"Approved": HEALTHY, "Pending": WARNING, "PendingRevalidation": WARNING, "Rejected": CRITICAL}
    for state, status in states.items():
        got = section(front_door([], [domain(state)]), "fd-domains")["rows"][0]
        assert got["status"] == status and got["cells"][:3] == ["www.shop.example", state, "managed by Azure"]
    assert "certificate isn't renewed" in section(front_door([], [domain("PendingRevalidation")]), "fd-domains")["rows"][0]["note"]


def test_the_waf_on_a_front_door_names_its_policy_and_the_domains_it_inspects():
    policy = {"name": "sp", "properties": {"parameters": {"wafPolicy": {"id": WAF}, "associations": [
        {"domains": [{"id": DOMAIN}, {"id": ENDPOINT}]}]}}}
    out = front_door([], [domain("Approved")], [policy])
    got = section(out, "fd-waf")["rows"][0]
    assert got["cells"] == ["shopwaf", "www.shop.example, shop-abc.z01.azurefd.net"] and got["id"] == WAF.lower()
    assert "uninspected" in section(front_door([]), "fd-waf")["note"]


def test_a_classic_cdn_profile_says_where_to_look():
    classic = row(FD, "microsoft.cdn/profiles", {}, sku={"name": "Standard_Microsoft"})
    out = network_path.network_path(FakeClient([classic]), FD)
    assert out["sections"] == [] and "classic CDN" in facts(out)["SKU"]["note"]


def test_a_waf_policy_in_detection_or_switched_off_blocks_nothing():
    listener = f"{AGW}/httpListeners/https"
    policy = row(rid("edge", "Microsoft.Network/ApplicationGatewayWebApplicationFirewallPolicies", "agw-waf"),
                 "microsoft.network/applicationgatewaywebapplicationfirewallpolicies", {
                     "policySettings": {"mode": "Detection", "state": "Enabled", "requestBodyCheck": True},
                     "managedRules": {"managedRuleSets": [{"ruleSetType": "OWASP", "ruleSetVersion": "3.2"}],
                                      "exclusions": [{}, {}]},
                     "customRules": [{"name": "late", "priority": 20, "ruleType": "MatchRule", "action": "Block"},
                                     {"name": "first", "priority": 5, "ruleType": "RateLimitRule", "action": "Log"}],
                     "httpListeners": [{"id": listener}]})
    out = network_path.network_path(FakeClient([policy]), policy["id"])
    got = facts(out)
    assert got["Mode"]["status"] == WARNING and got["State"]["status"] is None
    assert (got["Managed rule sets"]["value"], got["Exclusions"]["value"], got["Checks request bodies"]["value"]) == (
        "OWASP 3.2", "2", "on")
    assert [r["cells"][1] for r in section(out, "waf-rules")["rows"]] == ["first", "late"]
    assert section(out, "waf-protects")["rows"][0]["cells"] == ["https", "listener", "shop-agw"]

    front = row(WAF, "microsoft.network/frontdoorwebapplicationfirewallpolicies", {
        "policySettings": {"mode": "Prevention", "enabledState": "Disabled"},
        "customRules": {"rules": [{"name": "geo", "priority": 1, "action": "Block", "enabledState": "Disabled"}]},
        "securityPolicyLinks": [{"id": f"{FD}/securityPolicies/sp"}]})
    out = network_path.network_path(FakeClient([front]), WAF)
    assert facts(out)["State"]["status"] == WARNING and facts(out)["Mode"]["status"] is None
    assert section(out, "waf-rules")["rows"][0]["cells"][-1] == "disabled"
    assert section(out, "waf-protects")["rows"][0]["cells"] == ["sp", "Front Door security policy", "shop-fd"]
    lonely = row(WAF, "microsoft.network/frontdoorwebapplicationfirewallpolicies", {"policySettings": {"mode": "Prevention"}})
    assert "inspects no traffic" in facts(network_path.network_path(FakeClient([lonely]), WAF))["Protects"]["note"]
