"""An Event Hubs namespace's Details: hubs written to but not read, throttling, load against its throughput units,
consumer groups and failover."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, rid

NS = rid("data", "Microsoft.EventHub/namespaces", "shop-events")
MB = 2**20


def hub(name, status="Active", capture=False, **props):
    return {"id": f"{NS}/eventhubs/{name}", "name": name, "properties": {
        "status": status, "partitionCount": 4, "messageRetentionInDays": 7,
        "captureDescription": {"enabled": capture}, **props}}


def metrics(by_key, asked=None):
    """{(metric, grain): {hub or "": [values, oldest first]}}: grain PT5M is the last hour, PT1H the last day, PT1M load;
    `asked` collects each read's parameters."""
    def answer(params):
        if asked is not None:
            asked.append(params)
        series = by_key.get((params["metricnames"], params["interval"]), {})
        step = {"PT1H": 60, "PT5M": 5, "PT1M": 1}[params["interval"]]
        now = datetime.now(timezone.utc)
        return {"value": [{"timeseries": [
            {"metadatavalues": [{"name": {"value": "EntityName"}, "value": label}] if label else [],
             "data": [{"timeStamp": (now - timedelta(minutes=step * (len(values) - i))).isoformat(),
                       params["aggregation"].lower(): v} for i, v in enumerate(values)]}
            for label, values in series.items()]}]}
    return answer


def tab(hubs, by_key=None, sku=None, groups=None, pairings=None, refuse=(), asked=None, **props):
    row = {"id": NS, "name": "shop-events", "type": "microsoft.eventhub/namespaces",
           "sku": sku or {"name": "Standard", "capacity": 2}, "properties": props}
    gets = {f"/eventhubs/{h['name']}/consumergroups": {"value": [{"name": g} for g in (groups or {}).get(h["name"], [])]}
            for h in hubs}
    return details_tab(row, {**gets, "/providers/Microsoft.Insights/metrics": metrics(by_key or {}, asked),
                             "/disasterRecoveryConfigs": {"value": pairings or []},
                             "/eventhubs": {"value": hubs}}, refuse)


def test_a_hub_written_to_and_never_read_in_24_hours_is_yellow_unless_capture_reads_it():
    by_key = {("IncomingMessages", "PT1H"): {"orders": [10, 0, 5], "audit": [1], "archive": [9], "ok": [4]},
              ("OutgoingMessages", "PT1H"): {"OK": [0, 4, 0, 0]}}  # Azure's case for a name can differ
    sections, errors = tab([hub("orders", messageRetentionInDays=1), hub("archive", capture=True), hub("ok"),
                            hub("audit", retentionDescription={"retentionTimeInHours": 36})], by_key)
    needs = facts_of(sections["Needs attention"])
    assert needs["orders"] == ("15 events in the last 24 h, none read: are its readers running? Events are deleted "
                               "after 1 day", WARNING)
    assert needs["audit"][0].startswith("1 event in") and needs["audit"][0].endswith("after 36 h")
    assert "archive" not in needs and "ok" not in needs
    rows = {r[0]: r for r in sections["Event hubs (4)"]["table"]["rows"]}
    assert rows["ok"][7] == "2 h ago" and rows["orders"][7] == "not in 24 h"
    assert rows["archive"][8] == "on" and rows["audit"][3] == "36 h"
    assert errors == []


def test_throttling_is_yellow_from_one_percent_of_requests_and_server_errors_always():
    by_key = {("ThrottledRequests", "PT5M"): {"busy": [5, 5], "calm": [1]},
              ("IncomingRequests", "PT5M"): {"busy": [500, 500], "calm": [101]},
              ("ServerErrors", "PT5M"): {"calm": [2]}}
    needs = facts_of(tab([hub("busy"), hub("calm")], by_key)[0]["Needs attention"])
    assert needs["busy"] == ("10 of 1,000 requests throttled in the last hour: the namespace is at its throughput "
                             "limit", WARNING)
    assert needs["calm"] == ("2 server errors in the last hour: Azure failed requests", WARNING)  # 1 of 101: no


def test_a_quiet_namespace_is_green_and_a_disabled_hub_says_what_that_means():
    sections, _ = tab([hub("quiet")])
    assert facts_of(sections["Needs attention"])["Event hubs"][1] == HEALTHY
    needs = facts_of(tab([hub("off", status="SendDisabled")])[0]["Needs attention"])
    assert needs["off"] == ("SendDisabled: senders are refused", WARNING)
    assert set(tab([])[0]) == {"Overview"}  # no hubs, nothing more than the generic part


def test_standard_load_is_read_against_its_throughput_units():
    by_key = {("IncomingBytes", "PT1M"): {"": [10 * MB, 96 * MB]}, ("IncomingMessages", "PT1M"): {"": [120_000]},
              ("OutgoingBytes", "PT1M"): {"": [24 * MB]}, ("UserErrors", "PT5M"): {"a": [3], "b": [4]}}
    load = facts_of(tab([hub("a"), hub("b")], by_key, isAutoInflateEnabled=True, maximumThroughputUnits=2)[0]
                    ["Load, last hour"])
    assert load["Throughput units"] == ("2 (auto-inflate up to 2: at its ceiling, it can't grow more)", None)
    assert load["Data in, busiest minute"] == ("96.0 MB a minute, 80% of what 2 throughput units take", WARNING)
    assert load["Events in, busiest minute"] == ("120,000 a minute, 100% of what 2 throughput units take", CRITICAL)
    assert load["Data out, busiest minute"] == ("24.0 MB a minute, 10% of what 2 throughput units take", HEALTHY)
    assert load["Requests refused as the caller's mistake"][0].startswith("7: a wrong name")
    quiet = facts_of(tab([hub("a")], sku={"name": "Standard", "capacity": 1})[0]["Load, last hour"])
    assert quiet["Throughput units"] == ("1", None) and quiet["Data in, busiest minute"] == ("no data", None)


def test_premium_shows_cpu_uncoloured_and_a_dedicated_namespace_points_to_its_cluster():
    premium = facts_of(tab([hub("a")], {("NamespaceCpuUsage", "PT1M"): {"": [12, 69]}},
                           sku={"name": "Premium", "capacity": 4})[0]["Load, last hour"])
    assert premium["CPU, highest"] == ("69%", None) and premium["Processing units"] == (4, None)
    asked = []
    dedicated = facts_of(tab([hub("a")], asked=asked, clusterArmId=rid("data", "Microsoft.EventHub/clusters", "big"))[0]
                         ["Load, last hour"])
    assert dedicated["Capacity"][0] == "in the dedicated cluster big: sized there"
    assert not [a for a in asked if a["interval"] == "PT1M"]  # its load is the cluster's: nothing read for it
    assert "Data in, busiest minute" not in dedicated


def test_consumer_groups_are_listed_per_hub_and_cut_after_five():
    names = ["$Default", "billing", "search", "audit", "ml", "export", "debug"]
    rows = {r[0]: r[9] for r in tab([hub("orders"), hub("lonely")], groups={"orders": names})[0]
            ["Event hubs (2)"]["table"]["rows"]}
    assert rows == {"orders": "$Default, billing, search, audit, ml and 2 more", "lonely": None}


def test_failover_names_the_partner_and_a_broken_pairing_is_yellow():
    pairings = [{"name": "shop-alias", "properties": {"role": "PrimaryNotReplicating",
                                                      "partnerNamespace": rid("dr", "Microsoft.EventHub/namespaces", "shop-dr")}},
                {"name": "ok-alias", "properties": {"role": "Primary", "partnerNamespace": "ok-dr",
                                                    "pendingReplicationOperationsCount": 3}}]
    failover = facts_of(tab([hub("a")], pairings=pairings, geoDataReplication={"locations": [
        {"locationName": "canadacentral", "roleType": "Primary", "replicaState": "Ready"},
        {"locationName": "canadaeast", "roleType": "Secondary", "replicaState": "Ready"}]})[0]["Failover"])
    assert failover["Alias shop-alias"] == ("primary, not copying to its partner any more, paired with shop-dr", WARNING)
    assert failover["Alias ok-alias"] == ("primary, paired with ok-dr, 3 changes waiting to copy", None)
    assert failover["canadaeast"] == ("secondary, ready", None)
    assert "Failover" not in tab([hub("a")])[0]
    alone = [{"locationName": "canadacentral", "roleType": "Primary", "replicaState": "Ready"}]
    assert "Failover" not in tab([hub("a")], geoDataReplication={"locations": alone})[0]  # its own region only


def test_a_refused_consumer_group_read_leaves_the_rest():
    sections, errors = tab([hub("orders")], groups={"orders": ["$Default"]}, refuse=("/eventhubs/orders/consumergroups",))
    assert sections["Event hubs (1)"]["table"]["rows"][0][9] is None
    assert len(errors) == 1 and "Reader" in errors[0]


def test_every_hub_is_asked_for_past_azures_ten_and_names_match_in_any_case():
    asked, hubs = [], [hub(f"h{i}") for i in range(12)]
    sections, _ = tab(hubs + [hub("Orders", retentionDescription={"retentionTimeInHours": 48})],
                      {("IncomingMessages", "PT5M"): {"ORDERS": [7]}}, asked=asked)
    assert {a["top"] for a in asked if a.get("$filter")} == {"13"}  # a split answers only 10 series unless asked
    row = {r[0]: r for r in sections["Event hubs (13)"]["table"]["rows"]}["Orders"]
    assert row[4] == "7" and row[3] == "2 days"
