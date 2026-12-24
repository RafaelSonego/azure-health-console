"""A storage account's Details for an incident, from what Reader can see: which service's requests are failing or
being slowed down, and who was refused and why; is the secondary region keeping up; what it holds (containers, file
shares and how full, queues and their backlog); and could deleted data be recovered (soft delete, versioning, restore,
lifecycle rules). Settings, names and counts only: no keys, no data inside the account."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from . import storage_access, storage_contents
from .details_parts import Reads, ago, fact, moment

RPO = timedelta(minutes=15)  # Azure's stated recovery point for geo-redundant storage
# What each request result means, and its colour: red when Azure failed it, yellow when callers were slowed down or
# refused; the rest is normal traffic. Azure's names; one it adds later shows with no meaning.
RESULTS = {
    "Success": ("answered", None),
    "ServerOtherError": ("Azure failed the request", CRITICAL),
    "ServerTimeoutError": ("Azure took too long and gave up", CRITICAL),
    "ServerBusyError": ("Azure asked callers to slow down: the account is at a scale limit", WARNING),
    "ClientThrottlingError": ("throttled: the account's request or bandwidth limit", WARNING),
    "ClientAccountBandwidthThrottlingError": ("throttled: the account's bandwidth limit", WARNING),
    "ClientAccountRequestThrottlingError": ("throttled: the account's request-rate limit", WARNING),
    "AuthenticationError": ("callers' keys, SAS or tokens were refused", WARNING),
    "AuthorizationError": ("callers were signed in but not allowed: a role, the firewall or the SAS's permissions",
                           WARNING),
    "ClientOtherError": ("mostly not found or already exists (404, 409): normal for many apps", None),
    "ClientTimeoutError": ("callers gave up waiting", None),
    "NetworkError": ("the connection dropped between caller and storage", None),
}
RESULT_NAMES = {name.lower(): name for name in RESULTS}  # Azure reports some in lower case ("success")
SERVICES = {"blob": "Blob", "file": "File", "queue": "Queue", "table": "Table"}
FAILED = "ResponseType ne 'Success' and ApiName eq '*'"
TOP_OPERATIONS = 3
TIERS = {"tierToCool": "move to Cool", "tierToCold": "move to Cold", "tierToArchive": "move to Archive",
         "tierToHot": "move to Hot", "delete": "delete"}
AFTER = {"daysAfterModificationGreaterThan": "after their last change", "daysAfterCreationGreaterThan": "after they're made",
         "daysAfterLastAccessTimeGreaterThan": "after they were last read",
         "daysAfterLastTierChangeGreaterThan": "after their last tier change"}
TARGETS = {"baseBlob": "blobs", "snapshot": "snapshots", "version": "old versions"}


def sections(client, row, tolerant, now=None):
    """Details sections for one account (details_parts.Reads), every read side by side, all Reader."""
    hour = Reads(client, row, tolerant, now)
    day, rid = Reads(client, row, tolerant, hour.now, window=timedelta(hours=24)), row["id"]
    (account, availability, blob, file, policies, *by_service) = Reads.all(
        lambda: hour.get(rid, params={"$expand": "geoReplicationStats"}),
        lambda: hour.series("Availability", "Average", "PT5M"),
        lambda: hour.get(f"{rid}/blobServices/default"), lambda: hour.get(f"{rid}/fileServices/default"),
        lambda: hour.get(f"{rid}/managementPolicies/default"),
        *[lambda s=s: day.series("Transactions", "Total", "PT5M", FAILED, 100, resource=f"{s}Services/default")
          for s in SERVICES],
        *[lambda s=s: day.series("Transactions", "Total", "PT1H", "ResponseType eq '*'", resource=f"{s}Services/default")
          for s in SERVICES])
    failed = _failures(dict(zip(SERVICES, by_service[:len(SERVICES)])), hour.now - timedelta(hours=1))
    out = [_account(row), _requests(availability, failed, dict(zip(SERVICES, by_service[len(SERVICES):])))]
    logged = any(RESULTS.get(result, ("", None))[1] for _, result in failed)
    refused, contents = Reads.all(lambda: storage_access.refused(client, day) if logged else None,
                                  lambda: storage_contents.sections(day, row))  # the log query is the slow read
    out += [refused] if refused else []
    geo = (account.get("properties") or {}).get("geoReplicationStats")
    if geo:
        out.append(_geo(row, geo, hour.now))
    out += contents
    out.append(_recovery(blob.get("properties") or {}, file.get("properties") or {}))
    out.append(_lifecycle(((policies.get("properties") or {}).get("policy") or {}).get("rules") or []))
    return out


def _account(row):
    props = row.get("properties") or {}
    primary, secondary = props.get("statusOfPrimary"), props.get("statusOfSecondary")
    return {"title": "Storage", "facts": [
        fact("Primary", primary, HEALTHY if primary == "available" else CRITICAL),
        fact("Secondary", secondary, None if secondary in (None, "available") else WARNING),
        fact("Replication", (row.get("sku") or {}).get("name")),
        fact("Last geo-failover", props.get("lastGeoFailoverTime")),
        fact("Hierarchical namespace", props.get("isHnsEnabled")),
    ]}


def _result(name):
    """Azure's result name in one case; one Azure adds later keeps its own."""
    return RESULT_NAMES.get(str(name).lower(), name)


def _failures(by_service, hour_start):
    """{(service, result): {"day", "hour", "operations": {operation: requests}}} from 5-minute points over 24 h."""
    out = {}
    for service, series in by_service.items():
        for s in series:
            result = _result(s["dims"].get("responsetype") or s["label"])
            if result == "Success":
                continue
            day = sum(v or 0 for _, v in s["points"])
            if not day:
                continue
            entry = out.setdefault((service, result), {"day": 0, "hour": 0, "operations": {}})
            entry["day"] += day
            entry["hour"] += sum(v or 0 for t, v in s["points"] if (moment(t) or hour_start) >= hour_start)
            operation = s["dims"].get("apiname") or "unknown"
            entry["operations"][operation] = entry["operations"].get(operation, 0) + day
    return out


def _operations(found):
    top = sorted(found.items(), key=lambda x: (-x[1], x[0]))[:TOP_OPERATIONS]
    return ", ".join(f"{op} {n:,.0f}" for op, n in top)


def _requests(availability, failed, totals):
    """Availability over the last hour at its lowest, then each service's failing results over 24 h: coloured only when
    they're still happening in the last hour; then what each service answered."""
    points = [v for s in availability for _, v in s["points"] if v is not None]
    lowest = min(points) if points else None
    facts = [fact("Availability, lowest in the last hour", "no requests" if lowest is None else f"{lowest:g}%",
                  None if lowest is None else HEALTHY if lowest >= 100 else WARNING)]
    rank = {CRITICAL: 0, WARNING: 1, None: 2}
    rows = []
    for (service, result), found in failed.items():
        meaning, colour = RESULTS.get(result, ("", None))
        colour = colour if found["hour"] else None
        text = f"{found['day']:,.0f} in 24 h, {found['hour']:,.0f} in the last hour" + (f": {meaning}" if meaning else "")
        rows.append((rank[colour], -found["day"], fact(f"{SERVICES[service]}: {result}",
                                                       f"{text}. {_operations(found['operations'])}", colour)))
    facts += [f for _, _, f in sorted(rows, key=lambda r: (r[0], r[1]))]
    if not any(RESULTS.get(result, ("", None))[1] for _, result in failed):
        facts.insert(1, fact("Requests", "nothing refused, throttled or failing in 24 h", HEALTHY))
    answered = {service: sum(v or 0 for s in series if _result(s["dims"].get("responsetype") or s["label"]) == "Success"
                             for _, v in s["points"]) for service, series in totals.items()}
    facts.append(fact("Answered in 24 h", ", ".join(f"{SERVICES[s]} {n:,.0f}" for s, n in answered.items() if n)
                      or "nothing"))
    return {"title": "Requests", "facts": facts, "note": (
        "From Azure Monitor, per service (blob, file, queue, table) with the operations failing most. Red: Azure failed "
        "it. Yellow: callers were throttled or refused, in the last hour; the 24-hour count says for how long. The rest "
        "is normal traffic.")}


def _geo(row, stats, now):
    synced, status = moment(stats.get("lastSyncTime")), stats.get("status")
    behind = synced is not None and now - synced > RPO
    return {"title": "Secondary region", "facts": [
        fact("Region", (row.get("properties") or {}).get("secondaryLocation")),
        fact("Copying", status, HEALTHY if status == "Live" else WARNING),
        fact("Up to date as of", ago(synced, now) if synced else "unknown", WARNING if behind or not synced else HEALTHY),
        fact("Can fail over", "yes" if stats.get("canFailover") else "no"),
    ], "note": "Writes after *up to date as of* aren't in the secondary yet: a failover now would lose them. Azure "
               "aims to keep it within 15 minutes, so older is yellow."}


def _kept(policy, what, gone):
    policy = policy or {}
    if not policy.get("enabled"):
        return f"off: {gone}"
    return f"on: {what} kept {policy.get('days')} days" if policy.get("days") else "on"


def _recovery(blob, file):
    facts = []
    if blob:
        restore = blob.get("restorePolicy") or {}
        facts += [
            fact("Blob soft delete", _kept(blob.get("deleteRetentionPolicy"), "deleted blobs",
                                           "a deleted blob is gone for good")),
            fact("Container soft delete", _kept(blob.get("containerDeleteRetentionPolicy"), "deleted containers",
                                                "a deleted container is gone for good")),
            fact("Versioning", "on: an overwritten blob keeps its old version" if blob.get("isVersioningEnabled")
                 else "off: an overwrite replaces the blob"),
            fact("Point-in-time restore", f"on: up to {restore.get('days')} days back" if restore.get("enabled")
                 else "off"),
        ]
    if file:
        facts.append(fact("File share soft delete", _kept(file.get("shareDeleteRetentionPolicy"), "deleted shares",
                                                          "a deleted share is gone for good")))
    return {"title": "Could deleted data be recovered?", "facts": facts or [fact("Recovery settings", "not readable")],
            "note": "Settings, not a check: whether they matter depends on what the account holds."}


def _lifecycle(rules):
    """What Azure deletes or moves by itself, one line per rule: a blob that vanished may be a rule's doing."""
    facts = [fact(r.get("name") + ("" if r.get("enabled", True) else " (off)"), _rule_text(r.get("definition") or {}))
             for r in rules]
    return {"title": f"Lifecycle rules ({len(rules)})", "facts": facts or [fact("Rules", "none: Azure deletes and moves "
                                                                                "nothing by itself")],
            "note": "What Azure deletes or moves on its own schedule: a blob that disappeared may be a rule's doing."}


def _rule_text(definition):
    """"logs/, temp/: delete blobs 30 days after their last change; move to Cool snapshots 7 days after they're made"."""
    scope = ", ".join((definition.get("filters") or {}).get("prefixMatch") or []) or "every container"
    steps = []
    for target, actions in (definition.get("actions") or {}).items():
        for action, condition in (actions or {}).items():
            if action in TIERS:
                when = next((f" {days:g} days {AFTER[key]}" for key, days in (condition or {}).items() if key in AFTER), "")
                steps.append(f"{TIERS[action]} {TARGETS.get(target, target)}{when}")
    return f"{scope}: {'; '.join(steps) or 'no actions'}"
