"""A Front Door profile's Details: requests and 5xx by origin and endpoint, which origin failed and why from its access
log, what its WAF did, and its certificates against their expiry and renewal."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.explore import front_door_logs
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, rid

FD = rid("edge", "Microsoft.Cdn/profiles", "shop-fd")
CODES = ("RequestCount", "PT5M", "HttpStatusGroup eq '*'")
ORIGINS = ("OriginRequestCount", "PT5M", "HttpStatusGroup eq '5XX' and Origin eq '*'")
ENDPOINTS = ("RequestCount", "PT1H", "HttpStatusGroup eq '5XX' and Endpoint eq '*'")
ACTIONS = ("WebApplicationFirewallRequestCount", "PT5M", "Action eq '*'")
RULES = ("WebApplicationFirewallRequestCount", "PT1H", "RuleName eq '*' and Action ne 'Allow'")
DIMS = {CODES: ("HttpStatusGroup",), ORIGINS: ("Origin",), ENDPOINTS: ("Endpoint",), ACTIONS: ("Action",), RULES: ("RuleName",)}
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "FrontDoorAccessLog", "enabled": True}]}}]}
QUIET_DAY = [0] * 276  # 23 hours of 5-minute points before the last hour's 12
BUSY = {CODES: {("2XX",): [1000] * 288, ("5XX",): QUIET_DAY + [30] * 12, ("4XX",): [5] * 288},
        ORIGINS: {("old.example:443",): [100] * 200 + [0] * 88, ("east.example:443",): QUIET_DAY + [30] * 12,
                  ("idle.example:443",): [0] * 288},
        ENDPOINTS: {("shop.azurefd.net",): [360]},
        ("TotalLatency", "PT1H"): {(): [100, 250]}, ("OriginLatency", "PT1H"): {(): [90, 400]},
        ("ByteHitRatio", "PT1H"): {(): [55, 61]}}
COLUMNS = ["route", "domain", "origin", "host", "code", "err", "n", "recent", "seen"]


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def soon(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def metrics(by_key):
    """timed_metrics, keyed by (metric, grain, filter) or (metric, grain)."""
    from tests.conftest import timed_metrics
    return timed_metrics(by_key, DIMS)


def tab(by_key=BUSY, sku="Standard_AzureFrontDoor", log_rows=(), gets=None, clients=None, limits=None, **props):
    row = {"id": FD, "name": "shop-fd", "type": "microsoft.cdn/profiles", "location": "global", "sku": {"name": sku},
           "properties": {"provisioningState": "Succeeded", **props}}
    answers = {"/diagnosticSettings": SENDS, "/providers/Microsoft.Insights/metrics": metrics(by_key),
               "/secrets": {"value": []}, "/customDomains": {"value": []}}
    answers.update(gets or {})
    logs = {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in log_rows]}]}
    return details_tab(row, answers, posts={"/providers/microsoft.insights/logs": logs}, client_out=clients,
                       app_gateway_limits=limits)


def test_5xx_coloured_by_the_shared_thresholds_with_origins_failing_now_first():
    sections, errors = tab()
    shown = facts_of(sections["Requests"])
    assert shown["Requests"][0].endswith("in the last hour") and errors == []
    assert shown["Server errors (5xx)"] == ("360 in the last hour, 360 in 24 h", WARNING)  # 360 of 12,420: 2.9%
    assert shown["Origins with the most 5xx, now first"][0] == (
        "east.example:443 360 (360 in the last hour), old.example:443 20,000 (0 in the last hour)")
    assert shown["Endpoints with the most 5xx"] == ("shop.azurefd.net 360", None)
    assert shown["Refused (4xx)"][0].startswith("1,440 in 24 h")
    assert shown["Average time, last hour"][0] == ("250 ms to answer callers; the origin's own answers took 400 ms "
                                                   "(cached answers skip it)")
    assert shown["Served from its cache, last hour"] == ("61% of the bytes", None)
    assert "Settings → Thresholds → Server errors (5xx)" in sections["Requests"]["note"]
    quiet = {CODES: {("2XX",): [10] * 12 + [0] * 276 + [10] * 12}}
    shown = facts_of(tab(quiet)[0]["Requests"])
    assert shown["Server errors (5xx)"] == ("none in 24 h", HEALTHY) and "Origins with the most 5xx, now first" not in shown
    idle = {CODES: {("2XX",): [0] * 288}}
    assert facts_of(tab(idle)[0]["Requests"])["Server errors (5xx)"] == ("none in 24 h", None)  # no traffic: nothing to praise
    earlier = {CODES: {("2XX",): [1000] * 288, ("5XX",): [50] + [0] * 287}}
    assert facts_of(tab(earlier)[0]["Requests"])["Server errors (5xx)"] == ("0 in the last hour, 50 in 24 h", None)
    strict = {"errors_min": 1, "errors_warning_percent": 1, "errors_critical_percent": 2, "errors_warning_count": 10**6,
              "errors_critical_count": 10**6}
    assert facts_of(tab(limits=strict)[0]["Requests"])["Server errors (5xx)"][1] == CRITICAL


def test_a_classic_cdn_profile_gets_only_the_generic_facts():
    sections, _ = tab(sku="Standard_Microsoft")
    assert "Requests" not in sections and "Which origin failed and why" not in sections


def test_which_origin_failed_and_why_from_the_access_log():
    rows = [{"route": "all", "domain": "shop.example", "origin": "east", "host": "east.example", "code": 504,
             "err": "OriginTimeout", "n": 300, "recent": 280, "seen": ago(1)},
            {"route": "all", "domain": "shop.example", "origin": "old", "host": "old.example", "code": 500,
             "err": "NoError", "n": 20000, "recent": 0, "seen": ago(300)},
            {"route": "api", "domain": "", "origin": "", "host": "", "code": 502, "err": "SomethingNew", "n": 2, "recent": 1,
             "seen": ago(5)},
            {"route": "all", "domain": "shop.example", "origin": "east", "host": "east", "code": 504,
             "err": "ClientDisconnected", "n": 4, "recent": 4, "seen": ago(2)}]
    section = tab(log_rows=rows, originResponseTimeoutSeconds=120)[0]["Which origin failed and why"]
    assert facts_of(section)["Failing in the last hour"][0] == "east 284, no origin (Front Door itself) 1"
    table = section["table"]["rows"]
    assert table[0] == ["all", "shop.example", "east (east.example)", "504", "the origin took longer than the 120 s Front "
                        "Door waits", "the origin's side", "300", "280", table[0][8]]
    assert table[1][4:6] == ["the origin answered with an error", "the origin's side"]
    assert table[2][1:6] == [None, None, "502", "SomethingNew", None]  # a reason not described here: Azure's name, no side
    assert table[3][2] == "east" and table[3][4:6] == ["the caller hung up before the answer", "the caller's side"]
    default = tab(log_rows=rows[:1])[0]["Which origin failed and why"]["table"]["rows"][0]
    assert default[4] == "the origin took longer than the 60 s Front Door waits"  # Azure's default when unset
    assert front_door_logs.reason_words("RestrictedIP") == ("the caller's address is blocked", "Front Door's own rules")


def test_logs_are_read_only_after_a_5xx_and_say_when_not_sent():
    clients = []
    quiet = {CODES: {("2XX",): [10] * 288}}
    section = tab(quiet, clients=clients)[0]["Which origin failed and why"]
    assert facts_of(section) == {"Failed requests": ("no 5xx in 24 h, so its logs weren't read", None)}
    assert not any("/logs" in p for p in clients[0].posted)
    unsent = tab(gets={"/diagnosticSettings": {"value": []}})[0]["Which origin failed and why"]
    assert facts_of(unsent)["Logs"][0].startswith("not sent: the profile's diagnostic settings don't send FrontDoorAccessLog")
    assert "where Category == 'FrontDoorAccessLog' and column_ifexists('httpStatusCode_d', real(null)) >= 500" in \
        front_door_logs.QUERY  # the status filter first: the query is 3-8 s live, minutes without it
    empty = tab()[0]["Which origin failed and why"]
    assert facts_of(empty) == {"Failed requests": ("none in its access log for 24 h", None)}


def test_waf_blocks_are_coloured_only_when_they_rise():
    rising = {**BUSY, ACTIONS: {("Block",): [1] * 276 + [10] * 12, ("Allow",): [900] * 288},
              RULES: {("Microsoft_DefaultRuleSet-2.1-SQLI-942100",): [50, 70], ("Bot00001",): [3]}}
    shown = facts_of(tab(rising)[0]["Web application firewall"])
    assert shown["Requests blocked"] == ("121 in the last hour, 396 in 24 h", None)  # the hour boundary takes one usual point
    assert shown["Blocks rising"] == ("121 in the last hour against about 12 an hour before: an attack, or a rule "
                                      "stopping real users", WARNING)
    assert shown["Requests allowed"][0].startswith("11,700 in the last hour")
    assert shown["Rule Microsoft_DefaultRuleSet-2.1-SQLI-942100 (SQL injection)"][0].startswith("acted on 120 requests")
    assert "Rule Bot00001" in shown
    few = {**BUSY, ACTIONS: {("Block",): [0] * 276 + [5] * 12}}  # 60: under the minimum of 100
    assert "Blocks rising" not in facts_of(tab(few)[0]["Web application firewall"])
    usual = {**BUSY, ACTIONS: {("Block",): [10] * 288}}  # 120 an hour all day: not a rise
    assert "Blocks rising" not in facts_of(tab(usual)[0]["Web application firewall"])
    assert "Web application firewall" not in tab()[0]  # no WAF data: no section


def test_certificates_coloured_by_whether_they_can_renew():
    secrets = {"value": [
        {"id": f"{FD}/secrets/a", "properties": {"parameters": {"type": "ManagedCertificate", "subject": "a.example",
                                                                 "expirationDate": soon(-2)}}},
        {"id": f"{FD}/secrets/b", "properties": {"parameters": {"type": "ManagedCertificate", "subject": "b.example",
                                                                 "expirationDate": soon(10)}}},
        {"id": f"{FD}/secrets/c", "properties": {"parameters": {"type": "ManagedCertificate", "subject": "c.example",
                                                                 "expirationDate": soon(10)}}},
        {"id": f"{FD}/secrets/old", "properties": {"parameters": {"type": "ManagedCertificate", "subject": "old.example",
                                                                   "expirationDate": soon(-90)}}},
        {"id": f"{FD}/secrets/own", "properties": {"parameters": {
            "type": "CustomerCertificate", "expirationDate": soon(5), "useLatestVersion": False, "secretVersion": "v7",
            "secretSource": {"id": "/subscriptions/s/resourceGroups/g/providers/Microsoft.KeyVault/vaults/kv/secrets/own-cert"}}}},
        {"id": f"{FD}/secrets/undated", "properties": {"parameters": {"type": "ManagedCertificate", "subject": "u.example"}}},
        {"id": f"{FD}/secrets/fresh", "properties": {"parameters": {
            "type": "CustomerCertificate", "expirationDate": soon(200), "useLatestVersion": True,
            "secretSource": {"id": "/subscriptions/s/resourceGroups/g/providers/Microsoft.KeyVault/vaults/kv/secrets/fresh"}}}}]}

    def domain(name, secret, state="Approved"):
        return {"name": name, "properties": {"hostName": f"{name}.example", "domainValidationState": state,
                                             "tlsSettings": {"secret": {"id": f"{FD}/secrets/{secret}"}}}}
    domains = {"value": [domain("a", "a", "PendingRevalidation"), domain("b", "b", "Pending"), domain("c", "c"),
                         domain("d", "own"), domain("e", "fresh")]}
    section = tab({}, gets={"/secrets": secrets, "/customDomains": domains})[0]["Certificates and domains"]
    shown = facts_of(section)
    assert shown["Certificate a.example"][1] == CRITICAL and shown["Certificate a.example"][0].endswith(
        "callers to a.example get a certificate error; Azure couldn't renew it: a.example isn't validated")
    assert shown["Certificate b.example"] == (shown["Certificate b.example"][0], WARNING)
    assert shown["Certificate b.example"][0].endswith("Azure can't renew it until b.example validates")
    assert "Certificate c.example" not in shown  # validated: Azure renews it by itself
    assert "Certificate old.example" not in shown  # serves no domain: a leftover
    assert shown["Certificate own-cert"][1] == CRITICAL  # your own, under 7 days
    assert "Expiry" not in shown and "Certificate fresh" not in shown and "Certificate fresh renewal" not in shown
    assert [f.get("setting") for f in section["facts"]][-1] is True  # how it's set up, after the problems
    assert section["facts"][-1]["label"] == "Certificate own-cert renewal"
    assert shown["Certificate own-cert renewal"][1] == WARNING and "pinned to version v7" in shown["Certificate own-cert renewal"][0]
    rows = section["table"]["rows"]
    assert [r[0] for r in rows] == ["old.example", "a.example", "own-cert", "b.example", "c.example", "fresh", "u.example"]
    assert rows[0][1:3] == ["no domain", "managed by Azure"] and rows[2][1:] == [
        "d.example", "your own, from Key Vault", rows[2][3], "pinned to version v7"]
    fine = {"value": [secrets["value"][2], secrets["value"][6]]}
    assert facts_of(tab({}, gets={"/secrets": fine, "/customDomains": {"value": [domain("c", "c"), domain("e", "fresh")]}})[0][
        "Certificates and domains"]) == {"Expiry": ("nothing expires within 30 days or waits for a renewal it can't get "
                                                    "(2 certificates)", HEALTHY)}
    assert facts_of(tab({})[0]["Certificates and domains"]) == {
        "Certificates": ("none: only its endpoints' own names answer", None)}
