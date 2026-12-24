"""An Event Hubs namespace's Details for an incident, from what Reader can see: is anything written but not read, is it
throttled, how full its throughput units are, each hub's consumer groups and where it fails over to. Never its keys
or connection strings, never the events themselves."""
from datetime import timedelta

from .. import ids
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import ENTITY_STATUS_MEANS, Reads, ago, counted, fact, moment

BUSY, FULL = 80, 100  # % of what its throughput units take, per minute
THROTTLED_SHARE = 1  # % of requests throttled in the hour before it's yellow: a few are retried by Azure's SDKs
GROUPS_SHOWN = 5
MB = 2**20
# Microsoft's limits per throughput unit (Basic and Standard): what comes in per second, whichever is reached first.
TU_IN_BYTES, TU_IN_EVENTS, TU_OUT_BYTES = 1 * MB, 1000, 2 * MB
SPLIT = "EntityName eq '*'"
REPLICATION = {"Primary": "primary", "Secondary": "secondary",
               "PrimaryNotReplicating": "primary, not copying to its partner any more"}


def sections(client, row, tolerant):
    """Details sections for one namespace (details_parts.Reads): its hubs, then their metrics and consumer groups at once."""
    hour, day = Reads(client, row, tolerant), Reads(client, row, tolerant, window=timedelta(hours=24))
    hubs, pairing = hour.get_all(f"{row['id']}/eventhubs", f"{row['id']}/disasterRecoveryConfigs")
    hubs = hubs.get("value") or []
    if not hubs:
        return []
    top = max(len(hubs), 10)  # a split answers only the top 10 series unless told more

    def split(reads, name):
        return lambda: reads.series(name, "Total", "PT1H" if reads is day else "PT5M", SPLIT, top)
    names = ("IncomingMessages", "OutgoingMessages", "ThrottledRequests", "IncomingRequests", "ServerErrors", "UserErrors")
    answers = Reads.all(*[split(hour, n) for n in names], split(day, "IncomingMessages"), split(day, "OutgoingMessages"),
                        *_load_reads(hour, row),
                        *[lambda hub=hub: hour.get(f"{hub['id']}/consumergroups") for hub in hubs])
    last_hour = dict(zip(names, (_by_hub(a) for a in answers[:6])))
    written, read_out = answers[6:8]
    load = answers[8:-len(hubs)]
    traffic = {h["name"]: _traffic(h, last_hour, written, read_out, hour.now) for h in hubs}
    groups = {h["name"]: (a.get("value") or []) for h, a in zip(hubs, answers[-len(hubs):])}
    out = [_attention(hubs, traffic), _load(row, load, sum(last_hour["UserErrors"].values())),
           _hub_table(hubs, traffic, groups)]
    recovery = _recovery(pairing.get("value") or [], (row.get("properties") or {}).get("geoDataReplication") or {})
    return out + ([recovery] if recovery else [])


def _by_hub(series):
    """{hub name in lower case: its total}; Azure doesn't keep one case for entity names."""
    out = {}
    for name, value in counted(series, "entityname"):
        out[name.lower()] = out.get(name.lower(), 0) + value
    return out


def _last_read(series):
    """{hub in lower case: the newest hour with events read out}."""
    out = {}
    for s in series:
        hours = [t for t, v in s["points"] if v]
        if hours:
            out[(s["dims"].get("entityname") or s["label"]).lower()] = moment(max(hours))
    return out


def _traffic(hub, last_hour, written, read_out, now):
    key, props = hub["name"].lower(), hub.get("properties") or {}
    day_in, last = _by_hub(written).get(key, 0), _last_read(read_out).get(key)
    return {**{name: counts.get(key, 0) for name, counts in last_hour.items()}, "day_in": day_in,
            "last_read": ago(last, now) if last else "not in 24 h",
            "capture": bool((props.get("captureDescription") or {}).get("enabled"))}


def _problems(hub, t):
    """What's wrong with one hub now, most urgent first."""
    status, found = (hub.get("properties") or {}).get("status"), []
    if status not in (None, "Active"):
        found.append(f"{status}: {ENTITY_STATUS_MEANS.get(status, 'not Active')}")
    if t["day_in"] and t["last_read"] == "not in 24 h" and not t["capture"]:
        found.append(f"{t['day_in']:,.0f} event{'s' if t['day_in'] != 1 else ''} in the last 24 h, none read: are its readers running? Events are deleted "
                     f"after {_retention(hub.get('properties') or {})}")
    if t["IncomingRequests"] and t["ThrottledRequests"] * 100 / t["IncomingRequests"] >= THROTTLED_SHARE:
        found.append(f"{t['ThrottledRequests']:,.0f} of {t['IncomingRequests']:,.0f} requests throttled in the last hour: "
                     "the namespace is at its throughput limit")
    if t["ServerErrors"]:
        found.append(f"{t['ServerErrors']:,.0f} server errors in the last hour: Azure failed requests")
    return found


def _attention(hubs, traffic):
    rows = [fact(h["name"], " · ".join(found), WARNING) for h in hubs if (found := _problems(h, traffic[h["name"]]))]
    return {"title": "Needs attention", "facts": rows or [fact(
        "Event hubs", "every hub written to in 24 h was read, none throttled past 1% or failing", HEALTHY)],
        "note": "From Azure Monitor. Azure doesn't know how far behind a reader is (readers keep their own place), so a "
                "hub is flagged only when nothing read it at all; one written to by Capture alone isn't. A few throttled "
                f"requests are retried by Azure's SDKs, so throttling is yellow from {THROTTLED_SHARE}% of requests."}


def _load_reads(reads, row):
    if _dedicated(row):
        return []
    if (row.get("sku") or {}).get("name") == "Premium":
        return [lambda: reads.series("NamespaceCpuUsage", "Maximum", "PT1M")]
    return [lambda name=name: reads.series(name, "Total", "PT1M")
            for name in ("IncomingBytes", "IncomingMessages", "OutgoingBytes")]


def _dedicated(row):
    return bool((row.get("properties") or {}).get("clusterArmId"))


def _peak(series):
    return max((v for s in series for _, v in s["points"] if v is not None), default=None)


def _share(label, peak, per_unit_second, units, unit_text):
    if peak is None:
        return fact(label, "no data")
    share = peak * 100 / (per_unit_second * 60 * units)
    status = CRITICAL if share >= FULL else WARNING if share >= BUSY else HEALTHY
    return fact(label, f"{unit_text(peak)} a minute, {share:.0f}% of what {units} throughput "
                       f"unit{'s' if units != 1 else ''} take", status)


def _load(row, load, user_errors):
    """The busiest minute in the last hour against what the namespace is sized for."""
    sku, props = row.get("sku") or {}, row.get("properties") or {}
    units, facts = sku.get("capacity") or 1, []
    mb = lambda v: f"{v / MB:,.1f} MB"  # noqa: E731
    if _dedicated(row):
        facts.append(fact("Capacity", f"in the dedicated cluster {ids.name_of(props['clusterArmId'])}: sized there"))
    elif sku.get("name") == "Premium":
        cpu = _peak(load[0])
        facts += [fact("Processing units", units),
                  fact("CPU, highest", "no data" if cpu is None else f"{cpu:g}%")]
    else:
        ceiling = props.get("maximumThroughputUnits") if props.get("isAutoInflateEnabled") else None
        facts.append(fact("Throughput units", f"{units}" + (
            f" (auto-inflate up to {ceiling}" + (": at its ceiling, it can't grow more)" if units >= ceiling else ")")
            if ceiling else "")))
        facts += [_share("Data in, busiest minute", _peak(load[0]), TU_IN_BYTES, units, mb),
                  _share("Events in, busiest minute", _peak(load[1]), TU_IN_EVENTS, units, lambda v: f"{v:,.0f}"),
                  _share("Data out, busiest minute", _peak(load[2]), TU_OUT_BYTES, units, mb)]
    facts.append(fact("Requests refused as the caller's mistake", f"{user_errors:,.0f}" + (
        ": a wrong name, no permission or a bad request; Azure doesn't say which" if user_errors else "")))
    return {"title": "Load, last hour", "facts": facts, "note": (
        "Each throughput unit takes 1 MB or 1,000 events a second in and 2 MB out (Microsoft's limits); past that, "
        f"senders are throttled. Yellow from {BUSY}%, red at 100%. A minute's average hides bursts inside it, so a "
        "namespace can be throttled below 100%: see Throttled on each hub. Microsoft names no CPU limit for Premium.")}


def _retention(props):
    hours = (props.get("retentionDescription") or {}).get("retentionTimeInHours")
    if hours:
        return f"{hours // 24} days" if hours % 24 == 0 else f"{hours} h"
    days = props.get("messageRetentionInDays")
    return f"{days} day{'s' if days != 1 else ''}" if days else "its retention"


def _groups(found):
    names = [g.get("name") for g in found]
    more = len(names) - GROUPS_SHOWN
    return ", ".join(names[:GROUPS_SHOWN]) + (f" and {more} more" if more > 0 else "") if names else None


def _hub_table(hubs, traffic, groups):
    def row(hub):
        props, t = hub.get("properties") or {}, traffic[hub["name"]]
        compacted = (props.get("retentionDescription") or {}).get("cleanupPolicy") == "Compact"
        return [hub["name"], props.get("status"), props.get("partitionCount"),
                "compacted (each key's latest kept)" if compacted else _retention(props),
                f"{t['IncomingMessages']:,.0f}", f"{t['OutgoingMessages']:,.0f}", f"{t['ThrottledRequests']:,.0f}",
                t["last_read"], "on" if t["capture"] else "off", _groups(groups[hub["name"]])]
    return {"title": f"Event hubs ({len(hubs)})", "note": (
        "In, read and throttled are the last hour; Last read looks back 24 hours. Consumer groups are the ones Azure "
        "lists; Kafka clients' groups aren't among them."), "table": {
        "columns": ["Event hub", "Status", "Partitions", "Kept for", "In", "Read", "Throttled", "Last read", "Capture",
                    "Consumer groups"], "rows": [row(h) for h in hubs]}}


def _recovery(pairings, replication):
    """Geo-disaster recovery aliases (metadata only) and geo-replication regions (the events too)."""
    facts = []
    for p in pairings:
        props = p.get("properties") or {}
        role = props.get("role")
        partner = ids.name_of(props.get("partnerNamespace") or "") or props.get("partnerNamespace")
        facts.append(fact(f"Alias {p.get('name')}", f"{REPLICATION.get(role, role)}, paired with {partner}"
                          + (f", {props['pendingReplicationOperationsCount']} changes waiting to copy"
                             if props.get("pendingReplicationOperationsCount") else ""),
                          WARNING if role == "PrimaryNotReplicating" else None))
    places = replication.get("locations") or []
    for place in places if len(places) > 1 else []:  # every namespace lists its own region
        facts.append(fact(place.get("locationName"), ", ".join(filter(None, [
            (place.get("roleType") or "").lower(), (place.get("replicaState") or "").lower()]))))
    return {"title": "Failover", "facts": facts, "note": (
        "Geo-disaster recovery copies the namespace's settings, not its events, to the partner; geo-replication copies "
        "the events too.")} if facts else None
