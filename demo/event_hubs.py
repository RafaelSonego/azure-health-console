"""The Event Hubs namespace's Details story (`demo-shop-hub`, defined in scale.py for the Scaling tab): order events
nobody has read for a day, telemetry throttled past 1%, clicks read fine, an archive only Capture reads, and a
geo-disaster recovery alias."""
from .base import RG, metric_payload, rid

HUB_ID = rid(RG, "Microsoft.EventHub/namespaces", "demo-shop-hub")


def _hub(name, partitions, groups, capture=False, **props):
    return {"id": f"{HUB_ID}/eventhubs/{name}", "name": name, "groups": groups, "properties": {
        "status": "Active", "partitionCount": partitions, "messageRetentionInDays": 7,
        "captureDescription": {"enabled": capture}, **props}}


HUBS = [_hub("clickstream", 8, ["$Default", "analytics", "search-indexer"], messageRetentionInDays=1),
        _hub("order-events", 4, ["$Default", "fulfilment"]),
        _hub("telemetry", 32, ["$Default"], retentionDescription={"cleanupPolicy": "Compact"}),
        _hub("audit-archive", 2, ["$Default"], capture=True)]
# {(metric, grain): {hub: [values]}}: PT5M the last hour, PT1H the last day, PT1M the namespace's busiest minutes.
METRICS = {("IncomingMessages", "PT5M"): {"clickstream": [9000] * 12, "order-events": [40] * 12, "telemetry": [3000] * 12,
                                          "audit-archive": [20] * 12},
           ("OutgoingMessages", "PT5M"): {"clickstream": [17800] * 12, "telemetry": [2900] * 12},
           ("IncomingRequests", "PT5M"): {"clickstream": [900] * 12, "order-events": [40] * 12, "telemetry": [400] * 12},
           ("ThrottledRequests", "PT5M"): {"clickstream": [0] * 11 + [2], "telemetry": [0] * 8 + [40, 60, 30, 20]},
           ("UserErrors", "PT5M"): {"order-events": [0] * 10 + [5, 7]},
           ("IncomingMessages", "PT1H"): {"clickstream": [100_000] * 24, "order-events": [480] * 24,
                                          "telemetry": [36_000] * 24, "audit-archive": [240] * 24},
           ("OutgoingMessages", "PT1H"): {"clickstream": [200_000] * 24, "telemetry": [35_000] * 24},
           ("IncomingBytes", "PT1M"): {"": [40 * 2**20] * 50 + [62 * 2**20] + [40 * 2**20] * 9},
           ("IncomingMessages", "PT1M"): {"": [2100] * 55 + [2600] * 5},
           ("OutgoingBytes", "PT1M"): {"": [70 * 2**20] * 60}}
PAIRING = {"name": "demo-shop-hub-alias", "properties": {
    "role": "Primary", "partnerNamespace": rid(RG, "Microsoft.EventHub/namespaces", "demo-shop-hub-dr"),
    "provisioningState": "Succeeded", "pendingReplicationOperationsCount": 0}}


def arm_get(lowered, query):
    """The namespace's hubs, consumer groups, pairing and metrics, or None."""
    prefix = HUB_ID.lower()
    if not lowered.startswith(prefix + "/"):
        return None
    rest = lowered[len(prefix):]
    if rest == "/eventhubs":
        return {"value": [{k: v for k, v in h.items() if k != "groups"} for h in HUBS]}
    if rest == "/disasterrecoveryconfigs":
        return {"value": [PAIRING]}
    for h in HUBS:
        if rest == f"/eventhubs/{h['name']}/consumergroups":
            return {"value": [{"name": g} for g in h["groups"]]}
    if rest == "/providers/microsoft.insights/metrics":
        found = METRICS.get((query.get("metricnames"), query.get("interval")))
        split = bool(query.get("$filter"))
        series = {(("EntityName", k),) if split else k: v for k, v in (found or {}).items()}
        return metric_payload(query.get("metricnames"), query, series) if found else None  # the rest: network's
    return None
