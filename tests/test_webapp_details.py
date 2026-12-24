"""An App Service app's Details: custom domains and their certificates, the last deployments, the health check."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, metric_answer, rid

APP = rid("web", "Microsoft.Web/sites", "shop")


def day(offset):
    return (datetime.now(timezone.utc) + timedelta(days=offset, hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def binding(domain, thumb=None, ssl="SniEnabled"):
    return {"name": f"shop/{domain}", "properties": {"thumbprint": thumb, "sslState": ssl if thumb else "Disabled"}}


CERTS = {"AAA1": {"subject": "shop.contoso.com", "expires": day(90)},
         "BBB2": {"subject": "api.contoso.com,admin.contoso.com,old.contoso.com", "expires": day(12),
                  "keyVault": rid("sec", "Microsoft.KeyVault/vaults", "shop-kv")},
         "CCC3": {"subject": "pay.contoso.com", "expires": day(-2)},
         "DDD4": {"subject": "www.contoso.com", "expires": day(20), "managed": True},
         "EEE5": {"subject": "gone.contoso.com", "expires": day(-1), "managed": True}}
BINDINGS = [binding("shop.azurewebsites.net"), binding("shop.contoso.com", "aaa1"), binding("api.contoso.com", "BBB2"),
            binding("pay.contoso.com", "CCC3"), binding("www.contoso.com", "DDD4"), binding("gone.contoso.com", "EEE5"),
            binding("plain.contoso.com"), binding("other.contoso.com", "FFF6"),
            binding("legacy.contoso.com", "GGG7", ssl="Disabled")]


def deploy(days_ago, status=4, active=False, by="GitHub", start=True):
    return {"properties": {"status": status, "active": active, "deployer": by, "author": "N/A",
                           "start_time": (datetime.now(timezone.utc) - timedelta(days=days_ago, hours=1)).isoformat()
                           if start else None}}


def certificates(kql):
    return [{"thumb": t, **c} for t, c in CERTS.items() if f'"{t}"' in kql]


def tab(kind="app", config=None, bindings=BINDINGS, deploys=(), health=None, refuse=()):
    row = {"id": APP, "name": "shop", "type": "microsoft.web/sites", "kind": kind,
           "properties": {"state": "Running", "availabilityState": "Normal"}}
    config = {"healthCheckPath": "/health", "alwaysOn": True} if config is None else config
    return details_tab(row, {
        "/config/web": {"properties": config},
        "/hostNameBindings": {"value": bindings},
        "/deployments": {"value": list(deploys)},
        "/slots": {"value": []},
        "/functions": {"value": [{"name": "shop/nightly", "properties": {"isDisabled": True}}]},
        "/providers/Microsoft.Insights/metrics": metric_answer({"HealthCheckStatus": health or {}}, "minimum")},
        refuse, queries=[("microsoft.web/certificates", certificates)])


def test_each_custom_domain_names_its_certificate_and_how_long_is_left():
    domains = facts_of(tab()[0]["Custom domains (8)"])
    assert "shop.azurewebsites.net" not in domains  # Microsoft's own name and certificate
    assert domains["shop.contoso.com"] == (f"certificate for shop.contoso.com, expires {day(90)[:10]} (in 90 days)",
                                           HEALTHY)  # thumbprints match whatever their case
    assert domains["api.contoso.com"] == (f"certificate for api.contoso.com +2 more, from Key Vault shop-kv, expires "
                                          f"{day(12)[:10]} (in 12 days)", WARNING)
    assert domains["pay.contoso.com"][1] == CRITICAL and "expired 2 days ago" in domains["pay.contoso.com"][0]
    assert domains["www.contoso.com"] == (f"managed certificate: renews by itself (expires {day(20)[:10]})", HEALTHY)
    assert domains["gone.contoso.com"][1] == CRITICAL  # managed, but past its date: not "renews by itself"
    assert domains["plain.contoso.com"] == ("no certificate: HTTPS to this name shows a browser warning", WARNING)
    assert domains["legacy.contoso.com"] == domains["plain.contoso.com"]  # a certificate uploaded, TLS binding off
    assert domains["other.contoso.com"] == ("certificate FFF6… not found in scope: its expiry can't be read", None)


def test_no_custom_domain_no_section_and_no_certificate_query():
    sections, _ = tab(bindings=[binding("shop.azurewebsites.net")])
    assert not [title for title in sections if title.startswith("Custom domains")]
    sections, _ = tab(bindings=[binding("plain.contoso.com")])  # bound without TLS: nothing to look up
    assert facts_of(sections["Custom domains (1)"])["plain.contoso.com"][1] == WARNING


def test_last_deployments_newest_first_with_the_live_one_and_a_failed_latest_in_yellow():
    found = facts_of(tab(deploys=[deploy(40), deploy(1, status=3, by="N/A"), deploy(3, active=True),
                                  deploy(90), deploy(0, start=False)])[0]["Last deployments"])
    assert list(found.items()) == [("25 h ago", ("failed", WARNING)),
                                   ("3 days ago", ("succeeded, by GitHub, live now", None)),
                                   ("40 days ago", ("succeeded, by GitHub", None))]


def test_an_older_failure_stays_uncoloured_and_none_recorded_says_why():
    found = facts_of(tab(deploys=[deploy(1, active=True), deploy(2, status=3)])[0]["Last deployments"])
    assert found["2 days ago"] == ("failed, by GitHub", None)
    empty = tab()[0]["Last deployments"]
    assert facts_of(empty) == {"Deployments": ("none recorded by App Service", None)}
    assert "Container images" in empty["note"]


def test_health_check_per_instance_in_the_last_hour():
    app = lambda **kw: facts_of(tab(**kw)[0]["App"])  # noqa: E731
    assert app(health={"web0": [100, 100], "web1": [100]})["Health check, last hour"] == (
        "every instance passed (2)", HEALTHY)
    assert app(health={"web0": [100, 100], "web1": [100, 60, 100], "web2": [None]})["Health check, last hour"] == (
        "1 of 2 instances failed checks, lowest 60% (web1)", WARNING)
    assert app(health={"web0": [100, 0], "web1": [50]})["Health check, last hour"] == (
        "2 of 2 instances failed checks, lowest 0% (web0)", CRITICAL)
    assert app()["Health check, last hour"] == ("no data", None)
    no_path = app(config={"alwaysOn": True}, health={"web0": [0]})
    assert no_path["Health check path"] == ("not set", WARNING) and "Health check, last hour" not in no_path


def test_state_and_availability_are_coloured_only_when_azure_reports_them():
    sections, _ = tab()
    assert facts_of(sections["App"])["State"] == ("Running", HEALTHY)
    row = {"id": APP, "name": "shop", "type": "microsoft.web/sites", "kind": "app",
           "properties": {"state": "Stopped"}}
    app = facts_of(details_tab(row, {})[0]["App"])
    assert app["State"] == ("Stopped", WARNING) and app["Availability"] == ("–", None)


def test_a_function_app_lists_its_functions_and_a_refused_read_is_named():
    sections, errors = tab(kind="functionapp", refuse=("/deployments",))
    assert facts_of(sections["Functions (1)"]) == {"nightly": ("disabled", WARNING)}  # no trigger listed
    assert len(errors) == 1 and "Required: Reader" in errors[0]
    sections, errors = tab(refuse=("/functions",))
    assert "Functions (1)" not in sections and errors == []  # a web app never reads functions


def fn(name, *bindings, disabled=False):
    return {"name": f"jobs/{name}", "properties": {"isDisabled": disabled, "config": {"bindings": list(bindings)}}}


def trig(kind, **fields):
    return {"type": kind, "direction": "in", **fields}


def function_tab(host=None, functions=(), state="Running", instances=None, refuse=()):
    row = {"id": APP, "name": "jobs", "type": "microsoft.web/sites", "kind": "functionapp,linux",
           "properties": {"state": state, "availabilityState": "Normal"}}
    gets = {"/host/default/properties/status": {"properties": host} if host is not None else None,
            "/functions": {"value": list(functions)},
            "/instances": {"value": instances if instances is not None else [{"properties": {"state": "UNKNOWN"}}]},
            "/config/web": {"properties": {}}, "/hostNameBindings": {"value": []},
            "/deployments": {"value": []}, "/slots": {"value": []}}
    return details_tab(row, gets, refuse)


def test_a_host_in_error_is_red_with_azure_s_reason_though_the_app_says_running():
    sections, _ = function_tab({"state": "Error", "version": "4.1046.100.1", "extensionBundle": {"version": "4.4.0"},
                                "errors": ["Azure.Storage.Blobs: Key based authentication is not permitted.", "second"]})
    assert facts_of(sections["App"])["State"] == ("Running", HEALTHY)
    host = facts_of(sections["Functions host"])
    assert host["Host state"] == ("in error: no function runs. Azure says: Azure.Storage.Blobs: Key based authentication "
                             "is not permitted.", CRITICAL)
    assert host["Error"] == ("second", None)  # only the state is red, so Overview lists the host once
    assert host["Functions runtime"] == ("4.1046.100.1", None) and host["Extension bundle"] == ("4.4.0", None)


def test_a_running_host_and_old_runtime_or_bundle_in_yellow_as_a_setting():
    sections, _ = function_tab({"state": "Running", "version": "3.17.0", "extensionBundle": {"version": "[2.*, 3.0.0)"}})
    facts = {f["label"]: f for f in sections["Functions host"]["facts"]}
    assert (facts["Host state"]["value"], facts["Host state"]["status"]) == ("running", HEALTHY)
    assert facts["Functions runtime"]["status"] == WARNING and facts["Functions runtime"].get("setting")
    assert "runtime 3.x is out of support" in facts["Functions runtime"]["value"]
    assert facts["Extension bundle"]["status"] == WARNING and "bundle 2.x" in facts["Extension bundle"]["value"]
    sections, _ = function_tab({"state": "Default"})
    host = facts_of(sections["Functions host"])
    assert host["Host state"][1] is None and host["Extension bundle"] == ("not used (extensions come with the app)", None)


def test_a_host_that_does_not_answer_says_so_and_is_asked_with_a_short_limit():
    from healthconsole.core.explore import webapp
    sections, _ = function_tab(refuse=("/host/default/properties/status",))
    state = facts_of(sections["Functions host"])["Host state"]
    assert state[1] is None and f"within {webapp.HOST_TIMEOUT_SECONDS} s" in state[0]

    from tests.conftest import FakeClient
    asked = {}

    class Timed(FakeClient):
        def get(self, path, api_version, params=None, tolerate=(), timeout=None):
            asked["host" if path.endswith("/properties/status") else path.rsplit("/", 1)[-1]] = timeout
            return super().get(path, api_version, params, tolerate, timeout)
    row = {"id": APP, "kind": "functionapp", "properties": {"state": "Running"}}
    webapp.sections(Timed([row]), row, lambda read, empty: read() or empty)
    assert asked["host"] == webapp.HOST_TIMEOUT_SECONDS == 10 and asked["web"] is None


def test_a_stopped_app_reads_no_host_and_no_instances():
    sections, _ = function_tab({"state": "Error"}, state="Stopped")
    assert "Functions host" not in sections and "Instances now" not in facts_of(sections["App"])
    from healthconsole.core.explore import webapp
    from tests.conftest import FakeClient
    paths = []

    class Seen(FakeClient):
        def get(self, path, api_version, params=None, tolerate=(), timeout=None):
            paths.append(path)
            return super().get(path, api_version, params, tolerate, timeout)
    row = {"id": APP, "kind": "functionapp", "properties": {"state": "Stopped"}}
    webapp.sections(Seen([row]), row, lambda read, empty: read() or empty)
    assert paths and not [p for p in paths if p.endswith(("/properties/status", "/instances"))]


def test_instances_now_with_zones_only_when_azure_names_them():
    zoned = [{"properties": {"state": "READY", "physicalZone": z}} for z in ("3", "1", "2")]
    assert facts_of(function_tab({}, instances=zoned)[0]["App"])["Instances now"] == ("3 (zones 1, 2, 3)", None)
    assert facts_of(function_tab({}, instances=[{"properties": {}}] * 2)[0]["App"])["Instances now"] == ("2", None)
    assert facts_of(tab()[0]["App"])["Instances now"] == ("–", None)  # web apps too: nothing answered here


def test_each_function_says_what_starts_it_in_words():
    sections, _ = function_tab({}, [
        fn("api", trig("httpTrigger", methods=["post", "get"], authLevel="anonymous"), {"type": "http", "direction": "out"}),
        fn("hook", trig("httpTrigger")),
        fn("every5", trig("timerTrigger", schedule="0 */5 * * * *")),
        fn("nightly", trig("timerTrigger", schedule="0 30 2 * * *")),
        fn("hourly", trig("timerTrigger", schedule="0 0 */6 * * *")),
        fn("odd", trig("timerTrigger", schedule="0 0 9 * * 1-5")),
        fn("fromsetting", trig("timerTrigger", schedule="%CRON%")),
        fn("orders", trig("serviceBusTrigger", queueName="%ORDERS_QUEUE%")),
        fn("events", trig("serviceBusTrigger", topicName="events", subscriptionName="audit")),
        fn("images", trig("blobTrigger", path="uploads/{name}")),
        fn("grid", trig("eventGridTrigger")),
        fn("stream", trig("eventHubTrigger", eventHubName="telemetry")),
        fn("old", trig("timerTrigger", schedule="0 0 * * * *"), disabled=True)])
    found = facts_of(sections["Functions (13)"])
    assert found["api"] == ("HTTP POST, GET, no key needed", None)
    assert found["hook"] == ("HTTP any method, needs a function key", None)
    assert [found[n][0] for n in ("every5", "nightly", "hourly", "odd", "fromsetting")] == [
        "timer: every 5 minutes", "timer: every day at 02:30", "timer: every 6 hours", "timer: 0 0 9 * * 1-5",
        "timer: the schedule in app setting CRON"]
    assert found["orders"] == ("Service Bus queue named in app setting ORDERS_QUEUE", None)
    assert found["events"][0] == "Service Bus topic events, subscription audit"
    assert found["images"][0] == "new or changed blobs in uploads/{name}" and found["grid"][0] == "Event Grid events"
    assert found["stream"][0] == "Event Hub telemetry"
    assert found["old"] == ("disabled (timer: every hour)", WARNING)


def test_durable_functions_are_counted_in_one_line_but_a_disabled_one_is_listed():
    activities = [fn(f"step{n}", {"type": "activityTrigger", "direction": "IN"}) for n in range(60)]
    sections, _ = function_tab({}, [fn("flow", {"type": "orchestrationTrigger", "direction": "IN"}),
                                    fn("cart", {"type": "entityTrigger", "direction": "IN"}), *activities,
                                    fn("paused", {"type": "activityTrigger", "direction": "IN"}, disabled=True),
                                    fn("start", trig("httpTrigger", authLevel="function"))])
    found = facts_of(sections["Functions (64)"])
    assert found["Durable Functions"] == ("60 activities, 1 entity, 1 orchestrator", None)
    assert found["paused"] == ("disabled (activity)", WARNING) and "step1" not in found and len(found) == 3


def test_a_long_function_list_says_how_many_are_left_out():
    from healthconsole.core.explore import webapp
    many = [fn(f"f{n}", trig("queueTrigger", queueName="q")) for n in range(webapp.FUNCTIONS_SHOWN + 5)]
    section = function_tab({}, many)[0][f"Functions ({webapp.FUNCTIONS_SHOWN + 5})"]
    assert len(section["facts"]) == webapp.FUNCTIONS_SHOWN and f"first {webapp.FUNCTIONS_SHOWN} of 45" in section["note"]
    assert section["facts"][0]["value"] == "storage queue q"
