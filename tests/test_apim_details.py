"""An API Management service's Details: state and capacity, what it depends on, 5xx split into the backends' and its
own with Azure's reasons in words, which backend failed and why from its logs, and what it holds."""
from datetime import datetime, timedelta, timezone

from healthconsole.core import config
from healthconsole.core.explore import apim_details, apim_logs
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, rid, timed_metrics

APIM = rid("api", "Microsoft.ApiManagement/service", "shop-apim")
CODES = ("Requests", "PT5M", apim_details.CODES)
REASONS = ("Requests", "PT1H", "LastErrorReason ne 'None'")
APIS = ("Requests", "PT1H", "GatewayResponseCodeCategory eq '5xx' and ApiId eq '*'")
DIMS = {CODES: ("GatewayResponseCodeCategory", "BackendResponseCodeCategory"), REASONS: ("LastErrorReason",),
        APIS: ("ApiId", "GatewayResponseCodeCategory"), ("Capacity", "PT5M"): ("Location",),
        ("NetworkConnectivity", "PT5M"): ("ResourceType",)}
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "GatewayLogs", "enabled": True}]}}]}
BUSY = {CODES: {("2xx", "2xx"): [1000] * 288, ("5xx", "5xx"): [0] * 276 + [30] * 12, ("5xx", "None"): [4] + [0] * 287,
                ("4xx", "None"): [10] * 288},
        REASONS: {("SubscriptionKeyNotFound",): [100] * 24, ("BackendConnectionFailure",): [4], ("Odd thing",): [1]},
        APIS: {("orders", "5xx"): [360], ("carts", "5xx"): [4]},
        ("Capacity", "PT5M"): {("Canada Central",): [98] * 200 + [40] * 76 + [83] * 12},
        ("NetworkConnectivity", "PT5M"): {("KeyVault",): [0, 1, 0, 0], ("BlobStorage",): [0, 0, 0, 0], ("Gcs",): [0, 0],
                                          ("Queue",): [0.5, 0, 0]},
        ("Duration", "PT1H"): {(): [100, 140]}, ("BackendDuration", "PT1H"): {(): [90, 120]}}
COLUMNS = ["api", "op", "code", "backend", "host", "reason", "source", "section", "n", "recent", "seen"]


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def logs(rows):
    return {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in rows]}]}


def tab(by_key=BUSY, sku="Premium", diag=SENDS, log_rows=(), gets=None, clients=None, limits=None, **props):
    row = {"id": APIM, "name": "shop-apim", "type": "microsoft.apimanagement/service", "location": "canadacentral",
           "sku": {"name": sku, "capacity": 2},
           "properties": {"provisioningState": "Succeeded", "virtualNetworkType": "Internal", "platformVersion": "stv2", **props}}
    answers = {"/diagnosticSettings": diag, "/providers/Microsoft.Insights/metrics": timed_metrics(by_key, DIMS)}
    answers.update(gets or {})
    return details_tab(row, answers, posts={"/providers/microsoft.insights/logs": logs(log_rows)}, client_out=clients,
                       app_gateway_limits=limits)


def test_state_capacity_and_dependencies_in_words():
    sections, errors = tab()
    shown = facts_of(sections["Service"])
    assert shown["State"] == ("running", HEALTHY) and shown["Regions"] == ("canadacentral (2 units)", None)
    assert shown["Network"][0] == "in a virtual network, reachable only from inside it"
    assert shown["Capacity, Canada Central"] == ("83% at most in the last hour, 98% in 24 h", WARNING)
    assert shown["Can't reach BlobStorage"][1] == CRITICAL and "Can't reach KeyVault" not in shown  # 1 once: reached
    assert "Can't reach Gcs" not in shown and "Can't reach Queue" not in shown  # 2 points: too few; half: reached
    assert "Platform" not in shown and "Gateway CPU" not in shown and errors == []


def test_a_failed_service_is_red_and_old_platform_and_v2_load_are_said():
    shown = facts_of(tab({}, provisioningState="Failed")[0]["Service"])
    assert shown["State"][1] == CRITICAL and shown["State"][0].startswith("failed")
    v2 = {("CpuPercent_Gateway", "PT5M"): {(): [10, 97]}, ("MemoryPercent_Gateway", "PT5M"): {(): [50]}}
    asked, answer = [], timed_metrics(v2, DIMS)

    def metrics(params):
        asked.append(params["metricnames"])
        return answer(params)
    shown = facts_of(tab(v2, sku="StandardV2", platformVersion="stv1", virtualNetworkType="None",
                         gets={"/providers/Microsoft.Insights/metrics": metrics})[0]["Service"])
    assert "NetworkConnectivity" not in asked and "CpuPercent_Gateway" in asked
    asked.clear()
    tab(v2, gets={"/providers/Microsoft.Insights/metrics": metrics})
    assert "CpuPercent_Gateway" not in asked and "MemoryPercent_Gateway" not in asked and "NetworkConnectivity" in asked
    assert shown["Gateway CPU"][1] == CRITICAL and shown["Gateway memory"][1] == HEALTHY
    assert shown["Platform"][1] == WARNING and shown["Network"][0].startswith("public")
    assert "Reaches the Azure services it needs to run" not in shown  # not in a virtual network: not read


def test_dependencies_read_only_inside_a_virtual_network_and_say_all_reached():
    ok = {("NetworkConnectivity", "PT5M"): {("KeyVault",): [1, 0, 1], ("Gcs",): [0, 1, 1]}}
    assert facts_of(tab(ok)[0]["Service"])["Reaches the Azure services it needs to run"] == (
        "yes, all 2 in the last hour: Gcs, KeyVault", HEALTHY)


def test_5xx_split_into_the_backends_and_the_gateways_with_reasons_and_apis():
    sections, _ = tab()
    shown = facts_of(sections["Requests"])
    assert shown["Server errors (5xx) from its backends"] == ("360 in the last hour, 360 in 24 h", WARNING)
    assert shown["Server errors (5xx) made by the gateway"] == ("0 in the last hour, 4 in 24 h", None)
    assert shown["Failed because no subscription key was sent"] == (
        "2,400 in 24 h: the caller's side (SubscriptionKeyNotFound)", None)
    assert shown["Failed because the backend couldn't be reached"][0].endswith("the backend's side (BackendConnectionFailure)")
    assert shown["Failed, Azure's reason Odd thing"] == ("1 in 24 h", None)  # not described here: Azure's name, no side
    assert shown["APIs with the most 5xx"] == ("orders 360, carts 4", None)
    assert shown["Average time, last hour"][0] == "140 ms, of which the backend 120 ms: the gateway adds 20 ms"
    assert shown["Refused (4xx)"][0].startswith("2,880 in 24 h")


def test_5xx_colour_follows_the_gateway_thresholds():
    limits = {**config.DEFAULTS["app_gateway"], "errors_warning_percent": 50, "errors_critical_percent": 90,
              "errors_warning_count": 10**6, "errors_critical_count": 10**7}
    shown = facts_of(tab(limits=limits)[0]["Requests"])
    assert shown["Server errors (5xx) from its backends"][1] == HEALTHY
    quiet = {CODES: {("2xx", "2xx"): [10] * 12 + [0] * 24}, ("Duration", "PT1H"): {(): [100]}}
    shown = facts_of(tab(quiet)[0]["Requests"])
    assert shown["Server errors (5xx)"] == ("none in 24 h", HEALTHY)
    assert "Average time, last hour" not in shown  # nothing in the last hour: no average to speak of


def test_which_backend_failed_and_why_from_the_logs():
    rows = [{"api": "orders", "op": "GetOrder", "code": 502, "backend": 502, "host": "orders.internal", "n": 900,
             "recent": 40, "seen": ago(2)},
            {"api": "price", "op": "Get", "code": 500, "backend": None, "host": "price.internal",
             "reason": "BackendConnectionFailure", "source": "forward-request", "section": "backend", "n": 12,
             "recent": 0, "seen": ago(300)},
            {"api": "cart", "op": "Add", "code": 500, "backend": None, "host": "", "reason": "ExpressionValueEvaluationFailure",
             "source": "set-variable[1]", "section": "inbound", "n": 3, "recent": 3, "seen": ago(9)},
            {"api": "cart", "op": "Add", "code": 503, "backend": None, "host": "", "n": 1, "recent": 0, "seen": ago(99)}]
    section = tab(log_rows=rows)[0]["Which backend failed and why"]
    assert facts_of(section)["Failing in the last hour"] == ("orders.internal 40, no backend (the gateway itself) 3", None)
    table = section["table"]["rows"]
    assert table[0] == ["orders", "GetOrder", "orders.internal", "502", "502", "the backend answered with an error",
                        "the backend's side", "900", "40", "2 min ago"]
    assert table[1][4] is None and table[1][5] == "the backend couldn't be reached at forward-request (backend)"
    assert table[1][6] == "the backend's side"
    assert table[2][5:7] == ["a policy expression failed at set-variable[1] (inbound)", "the service's own policy"]
    assert table[3][5:7] == [None, None]  # the gateway's 503 with no reason: nothing to say


def test_logs_not_sent_say_so_and_the_query_reads_both_tables():
    clients = []
    section = tab(diag={"value": []}, clients=clients)[0]["Which backend failed and why"]
    assert facts_of(section)["Logs"][0].startswith("not sent:") and clients[0].posted == []
    assert "AzureDiagnostics | where Category == 'GatewayLogs'" in apim_logs.QUERY
    assert "ApiManagementGatewayLogs" in apim_logs.QUERY and "parse_url(url).Host" in apim_logs.QUERY
    assert "| where code >= 500 or backend >= 500\n" in apim_logs.QUERY  # failures only: a 4xx is the caller's
    quiet = tab(log_rows=[])[0]["Which backend failed and why"]
    assert facts_of(quiet)["Failed requests"][0] == "none in its gateway logs for 24 h"


def soon(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_certificates_coloured_only_when_a_domain_or_backend_uses_them():
    certs = {"value": [
        {"name": "client-a", "properties": {"subject": "CN=client-a", "expirationDate": soon(-100), "thumbprint": "AA"}},
        {"name": "client-b", "properties": {"subject": "CN=client-b", "expirationDate": soon(10), "thumbprint": "BB"}},
        {"name": "old", "properties": {"subject": "CN=old", "expirationDate": soon(-900), "thumbprint": "CC"}},
        {"name": "fine", "properties": {"subject": "CN=fine", "expirationDate": soon(200), "thumbprint": "DD"}}]}
    backends = {"value": [
        {"name": "b1", "properties": {"url": "https://orders.internal/api?x=1", "credentials": {
            "certificateIds": [f"{APIM}/certificates/client-a"], "header": {"x-key": ["secret"]}}}},
        {"name": "b2", "properties": {"url": "https://price.internal", "type": "Pool", "circuitBreaker": {"rules": [{}]},
                                      "credentials": {"certificate": ["bb"]}}}]}
    hosts = [{"type": "Proxy", "hostName": "api.shop.example", "certificate": {"expiry": soon(3)}, "keyVaultId": "https://kv"},
             {"type": "Proxy", "hostName": "shop-apim.azure-api.net"}]
    sections, _ = tab({}, gets={"/certificates": certs, "/backends": backends}, hostnameConfigurations=hosts)
    shown = facts_of(sections["Certificates and domains"])
    domain = shown["Domain api.shop.example (gateway)"]
    assert domain[1] == CRITICAL and domain[0].startswith("from Key Vault")
    assert shown["Certificate client-a"][1] == WARNING and "1 backend presents it; a backend checking it" in shown["Certificate client-a"][0]
    assert shown["Certificate client-b"][1] == WARNING and "refuses" not in shown["Certificate client-b"][0]
    assert shown["Expired or expiring, no backend uses them"][0].startswith("1: old") and "Certificate old" not in shown
    assert "Certificate fine" not in shown and "Expiry" not in shown  # healthy: in the table only; problems above it
    rows = sections["Certificates and domains"]["table"]["rows"]
    assert [r[0] for r in rows] == ["old", "client-a", "api.shop.example", "client-b", "fine"]  # soonest to expire first
    assert rows[1][1:] == ["uploaded; 1 backend presents it", rows[1][2], "the service"] and rows[1][2].startswith(soon(-100)[:10])
    assert rows[2][1:2] == ["custom domain: gateway"] and rows[2][3] == "Key Vault" and rows[0][1] == "uploaded; no backend uses it"
    rows = sections["What it holds"]["table"]["rows"]
    assert rows == [["b1", "https://orders.internal/api", "single", "no", "b1"], ["b2", "https://price.internal", "pool", "yes", "b2"]]
    assert "secret" not in str(sections)


def test_what_it_holds_counts_and_subscriptions_needing_attention():
    subs = {"value": [{"name": "s1", "properties": {"displayName": "Partner A", "state": "active", "expirationDate": soon(20)}},
                      {"name": "s2", "properties": {"displayName": "Partner B", "state": "active", "expirationDate": soon(90)}},
                      {"name": "s3", "properties": {"displayName": "Old", "state": "active", "expirationDate": soon(-3)}},
                      {"name": "s4", "properties": {"displayName": "Paused", "state": "suspended", "expirationDate": soon(9)}}]}

    def subscriptions(params):
        flt = (params or {}).get("$filter") or ""
        if "suspended" in flt:
            return {"count": 3, "value": [{"name": "x", "properties": {"displayName": "Mobile app", "state": "suspended"}}]}
        return {"value": []} if "expired" in flt else subs
    loggers = {"value": [{"properties": {"loggerType": "applicationInsights", "credentials": {"instrumentationKey": "ikey-7f3a"}}}]}
    sections, _ = tab({}, gets={"/apis": {"count": 365}, "/products": {"count": 9}, "shop-apim/subscriptions": subscriptions,
                                "/loggers": loggers})
    shown = facts_of(sections["What it holds"])
    assert shown["APIs"] == (365, None) and shown["Products"] == (9, None) and shown["Subscriptions (keys)"] == ("4", None)
    assert shown["Subscriptions (keys) suspended"][0] == (
        "3: Mobile app. calls with its key are refused until someone activates it again")
    assert "Subscriptions (keys) expired" not in shown
    assert shown["Subscription Partner A expires"][1] == WARNING and "Subscription Partner B expires" not in shown
    assert "Subscription Old expires" not in shown  # already past: Azure marks it expired
    assert "Subscription Paused expires" not in shown  # suspended: its key already doesn't work
    assert shown["Sends telemetry to"] == ("Application Insights", None) and "ikey-7f3a" not in str(sections)


def test_backends_read_up_to_ten_pages(monkeypatch):
    from tests.conftest import FakeClient
    pages, real = {}, FakeClient.get_pages

    def get_pages(self, path, api_version, params=None, max_pages=10, timeout=None):
        pages[path.rsplit("/", 1)[-1]] = max_pages
        return real(self, path, api_version, params, max_pages, timeout)
    monkeypatch.setattr(FakeClient, "get_pages", get_pages)
    tab({})
    assert pages["backends"] == 10  # a backend's certificate use decides a colour: read past the usual 5 pages


def test_identical_backends_are_one_row_with_how_many_and_their_names():
    same = {"title": "Orders", "url": "https://orders.internal/api"}
    backends = {"value": [{"name": f"orders-{i}", "properties": dict(same)} for i in range(5)]
                + [{"name": "orders-pool", "properties": {**same, "type": "Pool"}},
                   {"name": "other", "properties": {"title": "Orders", "url": "https://orders-dr.internal/api"}}]}
    sections, _ = tab({}, gets={"/backends": backends})
    assert sections["What it holds"]["table"]["rows"] == [
        ["Orders", "https://orders.internal/api", "single", "no", "5: orders-0, orders-1, orders-2, …"],
        ["Orders", "https://orders.internal/api", "pool", "no", "orders-pool"],
        ["Orders", "https://orders-dr.internal/api", "single", "no", "other"]]
    assert facts_of(sections["What it holds"])["Backends"][0] == "7 (3 different); 1 load-balanced pool"


def test_certificates_show_their_cn_and_a_healthy_line_when_nothing_expires_soon():
    certs = {"value": [{"name": "c1", "properties": {"subject": "CN=api.shop.example, O=Shop, C=CA", "expirationDate": soon(300)}},
                       {"name": "c2", "properties": {"subject": "O=Shop, C=CA", "expirationDate": soon(200), "keyVault": {}}},
                       {"name": "c3", "properties": {"subject": "CN=nodate"}}]}
    hosts = [{"type": "DeveloperPortal", "hostName": "dev.shop.example", "certificate": {"expiry": soon(250)}}]
    sections, _ = tab({}, gets={"/certificates": certs}, hostnameConfigurations=hosts)
    section = sections["Certificates and domains"]
    assert facts_of(section) == {"Expiry": ("none of its 4 certificates expires within 30 days", HEALTHY)}
    assert [r[0] for r in section["table"]["rows"]] == ["c2", "dev.shop.example", "api.shop.example", "nodate"]
    assert section["table"]["rows"][1][1] == "custom domain: developer portal"  # no CN: its name; no date: last
    assert section["table"]["rows"][3][2] is None
    assert facts_of(tab({})[0]["Certificates and domains"]) == {"Certificates": ("none, and no custom domains", None)}


def test_a_subscription_without_a_display_name_says_what_it_is_for():
    from healthconsole.core.explore.apim_contents import _sub_name
    product = {"name": "674f", "properties": {"scope": f"{APIM}/products/starter", "ownerId": f"{APIM}/users/1"}}
    assert _sub_name(product) == "unnamed (ID 674f, a developer portal user's), for product starter"
    assert _sub_name({"name": "a", "properties": {"displayName": "Partner A", "scope": f"{APIM}/apis"}}) == "Partner A, for all APIs"
    assert _sub_name({"name": "b", "properties": {"displayName": "B", "scope": f"{APIM}/apis/orders"}}) == "B, for API orders"
    assert _sub_name({"name": "c", "properties": {}}) == "unnamed (ID c)"
