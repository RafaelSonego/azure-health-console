"""Details for monitoring and service types that had only the generic section, coloured only on what Azure states:
a target or workspace answering 404, a rule that sends nothing, a cap reached, a connection refused, events dropped.
The cases are the ones a read-only audit of a large tenant found."""
from healthconsole.core.explore import details
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import SUB, FakeClient, facts_of, monitor, series


def rid(kind, name, rg="rg-ops"):
    return f"/subscriptions/{SUB}/resourceGroups/{rg}/providers/{kind}/{name}"


STORE = rid("Microsoft.Storage/storageAccounts", "shopdata")
OLD_IP = rid("Microsoft.Network/publicIPAddresses", "old-ip")
GROUP = rid("Microsoft.Insights/actionGroups", "oncall")
WORKSPACE = rid("Microsoft.OperationalInsights/workspaces", "shop-logs")


def tab(row, gets=None, queries=None, metrics=None):
    """The Details sections by title. A GET with no answer is a 404, as for a deleted resource."""
    answers = {"/providers/Microsoft.Insights/metrics": monitor(metrics or {})}
    answers.update(gets or {})
    handlers = [("tolower(id) ==", lambda kql: [row])] + list((queries or {}).items())
    out = details.details(FakeClient([row], answers, query_handlers=handlers), row["id"])
    return {s["title"]: facts_of(s) for s in out["sections"]}


def alert(scopes, actions=(), enabled=True, **props):
    return {"id": rid("Microsoft.Insights/metricAlerts", "availability"), "name": "availability",
            "type": "microsoft.insights/metricalerts", "properties": {
                "enabled": enabled, "severity": 1, "scopes": scopes, "evaluationFrequency": "PT1M", "windowSize": "PT5M",
                "actions": [{"actionGroupId": a} for a in actions], "criteria": {"allOf": [
                    {"metricName": "Availability", "operator": "LessThan", "threshold": 90, "timeAggregation": "Average"}]},
                **props}}


def test_an_alert_rule_on_a_deleted_resource_says_it_cant_fire():
    found = tab(alert([STORE, OLD_IP], [GROUP]), gets={STORE: {"id": STORE}},
                queries={"actiongroups": lambda kql: [{"id": GROUP, "enabled": True}]})
    assert found["Watches"]["old-ip"] == ("no longer exists: this rule can't fire for it", WARNING)
    assert found["Watches"]["shopdata"][1] is None
    assert found["Rule"]["Condition, checked every 1 min over 5 min"][0] == "average Availability < 90"
    assert found["When it fires"]["Action group oncall"] == ("enabled", HEALTHY)


def test_an_alert_rule_with_no_action_group_sends_nothing_unless_a_processing_rule_adds_one():
    silent = tab(alert([STORE]), gets={STORE: {"id": STORE}})
    assert silent["When it fires"]["Action groups"][1] == WARNING
    assert "nothing is sent when it fires" in silent["When it fires"]["Action groups"][0]
    rule = {"name": "page-ops", "scopes": [f"/subscriptions/{SUB}/resourceGroups/rg-ops"],
            "actions": [{"actionType": "AddActionGroups"}], "conditions": None, "schedule": None}
    other = {**rule, "name": "elsewhere", "scopes": [f"/subscriptions/{SUB}/resourceGroups/rg-other"]}
    added = tab(alert([STORE]), gets={STORE: {"id": STORE}}, queries={"actionrules": lambda kql: [rule, other]})
    assert added["When it fires"] == {"Alert processing rule": ("page-ops adds action groups", HEALTHY)}
    quiet = {**rule, "name": "maintenance", "actions": [{"actionType": "RemoveAllActionGroups"}]}
    muted = tab(alert([STORE]), gets={STORE: {"id": STORE}}, queries={"actionrules": lambda kql: [quiet]})["When it fires"]
    assert muted["Action groups"][1] == WARNING  # removing notifications adds none
    assert muted["Alert processing rule"] == ("maintenance removes all notifications", WARNING)
    planned = tab(alert([STORE]), gets={STORE: {"id": STORE}},
                  queries={"actionrules": lambda kql: [{**quiet, "schedule": {"recurrences": []}}]})["When it fires"]
    assert planned["Alert processing rule"] == ("maintenance removes all notifications, on its schedule", None)


def test_an_alert_rule_s_disabled_or_deleted_action_group_sends_nothing():
    gone = rid("Microsoft.Insights/actionGroups", "old-oncall")
    found = tab(alert([STORE], [GROUP, gone]), gets={STORE: {"id": STORE}},
                queries={"actiongroups": lambda kql: [{"id": GROUP, "enabled": False}]})
    assert found["When it fires"]["Action group oncall"] == ("disabled: nothing is sent through it", WARNING)
    assert found["When it fires"]["Action group old-oncall"] == ("no longer exists: nothing is sent through it", WARNING)
    off = tab(alert([STORE], [GROUP], enabled=False), gets={STORE: {"id": STORE}},
              queries={"actiongroups": lambda kql: [{"id": GROUP, "enabled": True}]})
    assert off["Rule"]["Enabled"] == ("no: it never fires", WARNING)


def test_an_activity_log_alert_reads_its_conditions_in_words():
    row = {"id": rid("Microsoft.Insights/activityLogAlerts", "deletes"), "type": "microsoft.insights/activitylogalerts",
           "properties": {"enabled": True, "scopes": [f"/subscriptions/{SUB}"], "actions": {"actionGroups": [
               {"actionGroupId": GROUP}]}, "condition": {"allOf": [
                   {"field": "category", "equals": "ResourceHealth"},
                   {"anyOf": [{"field": "properties.currentHealthStatus", "equals": "Degraded"},
                              {"field": "properties.currentHealthStatus", "equals": "Unavailable"}]}]}}}
    found = tab(row, queries={"actiongroups": lambda kql: [{"id": GROUP, "enabled": True}]})
    assert found["Rule"]["When the Activity Log has"][0] == ("category = ResourceHealth and (properties.currentHealthStatus = "
                                                             "Degraded or properties.currentHealthStatus = Unavailable)")
    assert found["Watches"][SUB][0] == "a whole subscription"


def test_an_action_group_counts_its_receivers_never_names_them_and_says_who_uses_it():
    row = {"id": GROUP, "type": "microsoft.insights/actiongroups", "properties": {
        "enabled": True, "groupShortName": "oncall", "emailReceivers": [{"emailAddress": "a@contoso.com"}] * 2,
        "webhookReceivers": [{"serviceUri": "https://hooks.contoso.com/x"}]}}
    found = tab(row, queries={"summarize n=count() by type": lambda kql: [
        {"type": "microsoft.insights/metricalerts", "n": 12}]})["Action group"]
    assert found["Sends to"] == ("2 email, 1 webhook", None) and "contoso" not in str(found)
    assert found["Used by"][0] == "12 metric alert rule(s)"
    empty = tab({**row, "properties": {"enabled": False}}, queries={"summarize n=count() by type": lambda kql: []})
    assert empty["Action group"]["Sends to"] == ("no one: it has no receivers", WARNING)
    assert empty["Action group"]["Enabled"][1] == WARNING
    assert empty["Action group"]["Used by"][0] == "no alert rule in your subscriptions"


def test_an_autoscale_setting_on_a_deleted_target_scales_nothing():
    plan = rid("Microsoft.Web/serverfarms", "old-plan")
    row = {"id": rid("Microsoft.Insights/autoscaleSettings", "scale"), "type": "microsoft.insights/autoscalesettings",
           "properties": {"enabled": True, "targetResourceUri": plan}}
    assert tab(row)["Autoscale setting"]["Scales"] == ("old-plan: no longer exists, so this setting scales nothing", WARNING)
    assert tab(row, gets={plan: {"id": plan}})["Autoscale setting"]["Scales"][1] is None


def test_a_component_says_where_its_data_goes_and_never_shows_its_keys():
    row = {"id": rid("Microsoft.Insights/components", "shop-ai"), "type": "microsoft.insights/components", "properties": {
        "WorkspaceResourceId": WORKSPACE, "SamplingPercentage": 10, "RetentionInDays": 90, "InstrumentationKey": "SECRET-KEY",
        "ConnectionString": "InstrumentationKey=SECRET-KEY"}}
    kept = tab(row, gets={WORKSPACE: {"id": WORKSPACE}})["Application Insights"]
    assert kept["Stores its data in"] == ("shop-logs", None) and kept["Sampling"][0] == "keeps 10% of telemetry"
    assert "SECRET" not in str(kept)
    lost = tab(row)["Application Insights"]["Stores its data in"]
    assert lost == ("shop-logs, which no longer exists: the telemetry sent here isn't kept", WARNING)
    classic = tab({**row, "properties": {}})["Application Insights"]["Stores its data in"]
    assert classic[1] == WARNING and "classic" in classic[0]


def test_a_workspace_says_when_its_daily_cap_drops_data():
    def ws(status):
        return {"id": WORKSPACE, "type": "microsoft.operationalinsights/workspaces", "properties": {
            "retentionInDays": 30, "sku": {"name": "PerGB2018"}, "workspaceCapping": {
                "dailyQuotaGb": 5, "dataIngestionStatus": status, "quotaNextResetTime": "2026-12-18T00:00:00Z"}}}
    assert tab(ws("OverQuota"))["Log Analytics workspace"]["Data arriving"] == (
        "daily cap reached: new data is dropped until the cap resets (resets 2026-12-18 00:00 UTC)", CRITICAL)
    assert tab(ws("ApproachingQuota"))["Log Analytics workspace"]["Data arriving"][1] == WARNING
    found = tab(ws("RespectQuota"))["Log Analytics workspace"]
    assert found["Data arriving"] == ("taking in data", HEALTHY) and found["Daily cap"][0] == "5 GB a day"


def test_a_private_endpoint_s_network_entry_says_why_its_connection_is_refused():
    """The Network tab already colours the connection; a refused one now says why, so Overview lists it once."""
    from healthconsole.core.explore import network_path
    redis = rid("Microsoft.Cache/redis", "shop-cache")

    def entry(state, note="", gets=None):
        pe = {"id": rid("Microsoft.Network/privateEndpoints", "pe"), "name": "pe", "properties": {
            "privateLinkServiceConnections": [{"properties": {"privateLinkServiceId": redis, "groupIds": ["redisCache"],
                                                              "privateLinkServiceConnectionState": {"status": state, "description": note}}}]}}
        return network_path._endpoint(pe, {}, [], {}, FakeClient(gets=gets or {}))
    assert entry("Disconnected", "Cache has been deleted")["state"] == "Disconnected: the service it reached no longer exists"
    kept = entry("Rejected", "Not approved for production", gets={redis: {"id": redis}})
    assert kept["state"] == "Rejected: Not approved for production" and kept["state_status"] == CRITICAL
    assert entry("Approved", "Auto-Approved")["state"] == "Approved"  # nothing asked of Azure for a working one
    assert entry("Pending", "waiting")["state_status"] == WARNING


def test_a_load_balancer_is_red_only_when_no_backend_passes_its_probe():
    def lb(sku):
        return {"id": rid("Microsoft.Network/loadBalancers", "kubernetes"), "type": "microsoft.network/loadbalancers",
                "sku": {"name": sku}, "properties": {"frontendIPConfigurations": [{}], "backendAddressPools": [
                    {"name": "kubernetes", "properties": {"backendIPConfigurations": [{}, {}]}}]}}

    def probes(*values):
        return {("DipAvailability", "BackendIPAddress eq '*'"): series(
            *[({"BackendIPAddress": f"10.0.0.{i}"}, [v]) for i, v in enumerate(values, 4)])}
    some = tab(lb("Standard"), metrics=probes(100, 0))["Health probes now"]  # a node without the service's pod
    assert some["Backend 10.0.0.5"] == ("fails its health probe: gets no new connections", None)
    assert some["Backend 10.0.0.4"] == ("answers 100% of probes", None)
    none = tab(lb("Standard"), metrics=probes(0, 0))["Health probes now"]
    assert none == {"Backends": ("none of 2 passes its health probe: new connections fail", CRITICAL)}
    basic = tab(lb("Basic"))
    assert basic["Load balancer"]["SKU"][1] == WARNING and "Health probes now" not in basic
    assert basic["Load balancer"]["Backend pools"][0] == "kubernetes (2 backends)"


def test_a_system_topic_says_which_subscription_dropped_or_failed_events():
    row = {"id": rid("Microsoft.EventGrid/systemTopics", "vault-events"), "type": "microsoft.eventgrid/systemtopics",
           "properties": {"source": rid("Microsoft.KeyVault/vaults", "shop-kv"), "topicType": "Microsoft.KeyVault.vaults"}}
    subs = {"value": [{"name": "to-func", "properties": {"provisioningState": "Succeeded",
                                                         "destination": {"endpointType": "AzureFunction"}}}]}
    by_sub = "EventSubscriptionName eq '*'"
    found = tab(row, gets={"/eventSubscriptions": subs}, metrics={
        ("DroppedEventCount", by_sub): series(({"EventSubscriptionName": "to-func"}, [3])),
        ("DeliveryAttemptFailCount", by_sub): series(({"EventSubscriptionName": "to-func"}, [12]))})
    assert found["System topic"]["Events from"][0] == "shop-kv (Microsoft.KeyVault.vaults)"
    assert found["Delivery, last 24 hours"]["to-func: dropped"] == ("3 events never delivered", CRITICAL)
    assert found["Delivery, last 24 hours"]["to-func: failed deliveries"] == ("12 attempts (retried)", WARNING)
    quiet = tab(row, gets={"/eventSubscriptions": subs})["Delivery, last 24 hours"]
    assert quiet == {"Delivery": ("nothing dropped or failed", HEALTHY)}
