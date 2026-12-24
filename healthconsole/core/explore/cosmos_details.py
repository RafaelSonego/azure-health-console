"""A Cosmos DB account's Details for an incident, from what Reader can see: which containers are throttled (429) or
failing and who that was (its request logs), each container's throughput against its busiest partition, how far
behind the other regions are, and the account's set-up in words. Names and counts only: never keys or documents."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, fact, moment
from . import cosmos_logs

NORMAL = "StatusCode ne '200' and StatusCode ne '201' and StatusCode ne '204' and StatusCode ne '304'"
SPLIT = f"{NORMAL} and DatabaseName eq '*' and CollectionName eq '*'"
THROUGHPUT_READS = 50  # containers whose own throughput is read, one read each
# (bucket, label, colour while it happens in the last hour); the rest of the answers are normal for many apps.
BUCKETS = [("429", "Throttled (429)", WARNING), ("5xx", "Server errors (5xx)", CRITICAL),
           ("408", "Timed out (408)", WARNING), ("403", "Refused (403)", WARNING), ("401", "Not signed in (401)", WARNING)]
LOGGED = {bucket for bucket, _, _ in BUCKETS}
NEUTRAL = "Other answers"
CONSISTENCY = {"Strong": "strong: every read sees the latest write", "BoundedStaleness": "bounded staleness: reads lag "
               "writes by a set limit", "Session": "session: a client always reads its own writes",
               "ConsistentPrefix": "consistent prefix: reads never see writes out of order",
               "Eventual": "eventual: reads may lag and arrive out of order"}


def api(row):
    """(database list, container list under each database) for its API; Table has no database level."""
    caps = {c.get("name") for c in (row.get("properties") or {}).get("capabilities") or []}
    if (row.get("kind") or "").lower() == "mongodb":
        return "mongodbDatabases", "collections"
    for cap, paths in (("EnableCassandra", ("cassandraKeyspaces", "tables")), ("EnableGremlin", ("gremlinDatabases", "graphs")),
                       ("EnableTable", (None, "tables"))):
        if cap in caps:
            return paths
    return "sqlDatabases", "containers"


def sections(client, row, tolerant):
    """Account, Requests, Who was throttled or failed (only when the metrics saw it), Throughput, Regions."""
    hour = Reads(client, row, tolerant)
    day = Reads(client, row, tolerant, hour.now, window=timedelta(hours=24))
    props, multi = row.get("properties") or {}, len((row.get("properties") or {}).get("locations") or []) > 1
    failed, total, available, peaks, lag, held = Reads.all(
        lambda: day.series("TotalRequests", "Count", "PT5M", SPLIT, 100),
        lambda: day.series("TotalRequests", "Count", "PT1H"),
        lambda: day.series("ServiceAvailability", "Minimum", "PT1H"),
        lambda: day.series("NormalizedRUConsumption", "Maximum", "PT1H", "DatabaseName eq '*' and CollectionName eq '*'", 100),
        lambda: day.series("ReplicationLatency", "Maximum", "PT1H", "SourceRegion eq '*' and TargetRegion eq '*'")
        if multi else [],
        lambda: _containers(day, row))
    counts = _counts(failed, hour.now - timedelta(hours=1))
    out = [_account(props), _requests(counts, total, available)]
    if any(counts.get(bucket) for bucket in LOGGED):
        out.append(cosmos_logs.refused(client, day))
    out.append(_throughput(row, held, _peaks(peaks), counts.get("429", {})))
    out.append(_regions(props, lag))
    return out


def _account(props):
    serverless = any(c.get("name") == "EnableServerless" for c in props.get("capabilities") or [])
    backup = props.get("backupPolicy") or {}
    return {"title": "Account", "facts": [
        fact("Throughput model", "serverless: billed per request, no RU/s set" if serverless
             else "provisioned: each database or container has its RU/s (below)"),
        fact("Consistency", CONSISTENCY.get((props.get("consistencyPolicy") or {}).get("defaultConsistencyLevel"),
                                            (props.get("consistencyPolicy") or {}).get("defaultConsistencyLevel"))),
        fact("Writes", "in every region" if props.get("enableMultipleWriteLocations") else "in one region"),
        fact("Automatic failover", "on: Azure moves writes to the next region if this one goes down"
             if props.get("enableAutomaticFailover") else "off: a region outage needs a manual failover"),
        fact("Backup", "continuous: restore to any second in its window" if backup.get("type") == "Continuous"
             else "periodic: restored by a support request" if backup.get("type") == "Periodic" else backup.get("type")),
        fact("Keys", "turned off: only Entra ID sign-in (roles) works" if props.get("disableLocalAuth")
             else "allowed: anyone with the account key can read and write")]}


def _bucket(code):
    code = str(code or "")
    if code.startswith("5"):
        return "5xx"
    return code if code in LOGGED else NEUTRAL


def _place(dims):
    db, coll = dims.get("databasename") or "", dims.get("collectionname") or ""
    return f"{db}/{coll}" if db and coll else db or coll or "the account"


def _counts(series, hour_start):
    """{bucket: {place: {"day", "hour", "codes"}}} from 5-minute points over 24 h."""
    out = {}
    for s in series:
        code = s["dims"].get("statuscode") or ""
        day = sum(v or 0 for _, v in s["points"])
        if not day:
            continue
        entry = out.setdefault(_bucket(code), {}).setdefault(_place(s["dims"]), {"day": 0, "hour": 0, "codes": set()})
        entry["day"] += day
        entry["hour"] += sum(v or 0 for t, v in s["points"] if (moment(t) or hour_start) >= hour_start)
        entry["codes"].add(code)
    return out


def _top(places):
    top = sorted(places.items(), key=lambda x: (-x[1]["day"], x[0]))[:3]
    return ", ".join(f"{place} {found['day']:,.0f}" for place, found in top)


def _requests(counts, total, available):
    facts = []
    for bucket, label, colour in BUCKETS:
        places = counts.get(bucket) or {}
        day, hour = sum(p["day"] for p in places.values()), sum(p["hour"] for p in places.values())
        if day:
            facts.append(fact(label, f"{day:,.0f} in 24 h, {hour:,.0f} in the last hour: {_top(places)}",
                              colour if hour else None))
    if not facts:
        facts.append(fact("Requests", "nothing throttled, refused or failing in 24 h", HEALTHY))
    other = counts.get(NEUTRAL) or {}
    if other:
        codes = sorted({c for p in other.values() for c in p["codes"]})
        facts.append(fact(f"{NEUTRAL} ({', '.join(codes)})", f"{sum(p['day'] for p in other.values()):,.0f} in 24 h: "
                          "not found, bad request, conflict or partial batch: normal for many apps"))
    lowest = min((v for s in available for _, v in s["points"] if v is not None), default=None)
    facts += [fact("Requests in 24 h", f"{sum(v or 0 for s in total for _, v in s['points']):,.0f}"),
              fact("Availability, lowest hour", "no data" if lowest is None else f"{lowest:g}%",
                   None if lowest is None else HEALTHY if lowest >= 100 else WARNING)]
    return {"title": "Requests", "facts": facts, "note": (
        "From Azure Monitor, by database/container. Yellow while it happens in the last hour (red for Azure's own "
        "errors); the 24-hour count says for how long. Throttled: a container or database used all its RU/s in that "
        "second; Cosmos clients retry, so a few are normal, a steady stream slows the app.")}


def _containers(reads, row):
    """[(database, container, own throughput, database throughput, resource)] with their RU/s reads side by side."""
    databases, containers = api(row)
    rid = row["id"]
    if databases is None:
        dbs = [(None, rid)]
    else:
        listed, _ = reads.list(f"{rid}/{databases}")
        dbs = [(d.get("name"), f"{rid}/{databases}/{d.get('name')}") for d in listed]
    found = Reads.all(*[lambda path=path: reads.list(f"{path}/{containers}")[0] for _, path in dbs])
    shared = Reads.all(*[lambda path=path: _ru(reads, path) for name, path in dbs if name])
    shared = dict(zip([name for name, _ in dbs if name], shared))
    items = [(name, c, path) for (name, path), listed in zip(dbs, found) for c in listed]
    own = Reads.all(*[lambda c=c, path=path: _ru(reads, f"{path}/{containers}/{c.get('name')}")
                      for _, c, path in items[:THROUGHPUT_READS]])
    own += [None] * (len(items) - len(own))
    return {"shared": shared, "rows": [(name, c, ru) for (name, c, _), ru in zip(items, own)],
            "unread": max(0, len(items) - THROUGHPUT_READS)}


def _ru(reads, path):
    """{"throughput", "max"} set on this database or container, None when it has none of its own (404)."""
    found = (reads.get(f"{path}/throughputSettings/default").get("properties") or {}).get("resource") or {}
    if not found:
        return None
    return {"throughput": found.get("throughput"), "max": (found.get("autoscaleSettings") or {}).get("maxThroughput")}


def _ru_text(ru):
    if not ru:
        return None
    if ru.get("max"):
        return f"autoscale up to {ru['max']:,} RU/s"
    return f"{ru['throughput']:,} RU/s" if ru.get("throughput") else None


def _peaks(series):
    return {_place(s["dims"]): max((v for _, v in s["points"] if v is not None), default=None) for s in series}


def _throughput(row, held, peaks, throttled):
    """One row per container: its RU/s (own, or the database's shared), its busiest partition and 429s in 24 h."""
    facts = [fact(f"Database {name}", f"{_ru_text(ru)}, shared by its containers without their own")
             for name, ru in held["shared"].items() if ru]
    rows = []
    for db, c, own in held["rows"]:
        place = f"{db}/{c.get('name')}" if db else c.get("name")
        peak, hits = peaks.get(place), (throttled.get(place) or {}).get("day", 0)
        rows.append([db, c.get("name"), _ru_text(own) or ("the database's" if held["shared"].get(db) else None),
                     None if peak is None else f"{peak:g}%", f"{hits:,.0f}" if hits else "0",
                     _key(c), _ttl(c)])
    note = ("Busiest partition: the highest share of its RU/s any partition used in an hour over 24 h. 100% with no "
            "throttling is fine; 100% with 429s means it needs more RU/s or a better partition key."
            + (f" Throughput is read for the first {THROUGHPUT_READS} containers; {held['unread']:,} more aren't."
               if held["unread"] else ""))
    return {"title": f"Throughput ({len(rows)} container{'s' if len(rows) != 1 else ''})", "facts": facts,
            "note": note, "table": {"columns": ["Database", "Container", "Throughput", "Busiest partition", "Throttled (24 h)",
                                                "Partition key", "Time to live"], "rows": rows} if rows else None}


def _key(container):
    res = (container.get("properties") or {}).get("resource") or {}
    paths = (res.get("partitionKey") or {}).get("paths") or list((res.get("shardKey") or {}).keys())
    paths = paths or [k.get("name") for k in (res.get("schema") or {}).get("partitionKeys") or []]
    return ", ".join(p for p in paths if p) or None


def _ttl(container):
    res = (container.get("properties") or {}).get("resource") or {}
    ttl = res.get("defaultTtl")
    if ttl is None:
        indexed = [i for i in res.get("indexes") or [] if (i.get("options") or {}).get("expireAfterSeconds") is not None]
        ttl = (indexed[0]["options"]["expireAfterSeconds"] if indexed else None)
    if ttl is None:
        return "off"
    if ttl == -1:
        return "on, per item"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if ttl >= size and ttl % size == 0:
            return f"{ttl // size:,} {unit}{'s' if ttl // size != 1 else ''}"
    return f"about {round(ttl / 86400):,} days" if ttl >= 86400 else f"{ttl:,} s"


def _regions(props, lag):
    facts = [fact(f"{loc.get('locationName')} (priority {loc.get('failoverPriority')})",
                  ("writes here" if loc.get("failoverPriority") == 0 or props.get("enableMultipleWriteLocations")
                   else "reads only") + (", zone redundant" if loc.get("isZoneRedundant") else ", single zone"))
             for loc in sorted(props.get("locations") or [], key=lambda loc: loc.get("failoverPriority", 0))]
    for s in lag:
        worst = max((v for _, v in s["points"] if v is not None), default=None)
        if worst is not None:
            facts.append(fact(f"{s['dims'].get('sourceregion')} → {s['dims'].get('targetregion')}",
                              f"at most {worst:,.0f} ms behind in 24 h"))
    return {"title": "Regions", "facts": facts, "note": (
        "How far behind each region was at its worst hour, from Azure Monitor: a failover could lose that much of the "
        "newest writes." if lag else None)}
