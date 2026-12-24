"""A SQL database's Details for an incident, from what Reader can see: its tier in words, how close each limit came in
the last hour and over 24 h, failed connections, deadlocks/blocking/timeouts/errors from its logs, and Azure's
tuning suggestions. Names and counts only: never rows or query text."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, fact, limit_colour, peak, summed
from . import sql_logs
from .scale_own import pause_text

DTU_TIERS = {"Basic", "Standard", "Premium"}
# (metric, label, what it means at 100%); DTU only on DTU tiers, memory not on a pool's databases and never
# coloured: SQL fills memory with cache by design.
LIMITS = [("dtu_consumption_percent", "DTU", "the tier's blend of CPU, reads and log writes is used up"),
          ("cpu_percent", "CPU", "queries wait for CPU"),
          ("physical_data_read_percent", "Data reads", "queries wait for disk reads"),
          ("log_write_percent", "Log writes", "inserts, updates and deletes wait"),
          ("workers_percent", "Workers", "new requests are refused"),
          ("sessions_percent", "Sessions", "new connections are refused"),
          ("sql_instance_memory_percent", "Memory", None),
          ("storage_percent", "Storage", "writes fail")]
WARN_AT, CRIT_AT = 80, 95  # limit_colour's
# (metric, label, colour while it happens in the last hour)
CONNECTIONS = [("connection_failed", "Failed, Azure's side", CRITICAL),
               ("connection_failed_user_error", "Failed, client's side (sign-in, wrong database)", WARNING),
               ("blocked_by_firewall", "Blocked by the firewall", WARNING),
               ("deadlock", "Deadlocks", WARNING)]
STATUS = {"Online": (HEALTHY, "online"),
          "Paused": (None, "paused: serverless, it wakes on the next connection, which waits up to a minute"),
          "Pausing": (None, "pausing: serverless, nothing used it for its pause delay"),
          "Resuming": (None, "resuming: waking up for a connection"), "Scaling": (None, "changing size or tier")}
ACTIONS = {"CreateIndex": "Create index", "DropIndex": "Drop index", "DbParameterization": "Parameterize queries",
           "ForceLastGoodPlan": "Use the last good plan", "DefragmentIndex": "Rebuild index"}
TUNING = {"createIndex": "create indexes", "dropIndex": "drop unused indexes", "forceLastGoodPlan": "fix plan regressions"}


def sections(client, row, tolerant):
    """Database, Load, Connections, Deadlocks/blocking/timeouts/errors, Tuning, Geo-replication."""
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    hour_start = day.now - timedelta(hours=1)
    names = limit_names(row)
    found = Reads.all(*[lambda m=m: day.series(m, "Maximum", "PT5M") for m in names],
                      *[lambda m=m: day.series(m, "Total", "PT5M") for m, _, _ in CONNECTIONS],
                      lambda: day.series("connection_successful", "Total", "PT1H"),
                      lambda: day.series("availability", "Minimum", "PT1H"),
                      lambda: day.get(f"{row['id']}/usages"),
                      lambda: day.get(f"{row['id']}/advisors", unreadable=[], params={"$expand": "recommendedActions"}),
                      lambda: day.get(f"{row['id']}/automaticTuning/current"),
                      lambda: day.get(f"{row['id']}/replicationLinks"),
                      lambda: sql_logs.problems(client, day))
    limits, rest = dict(zip(names, found[:len(names)])), found[len(names):]
    connections = dict(zip([m for m, _, _ in CONNECTIONS], rest[:len(CONNECTIONS)]))
    ok, available, usages, advisors, tuning, links, problems = rest[len(CONNECTIONS):]
    out = [_database(row, usages), load_section(row, limits, hour_start), _connections(connections, ok, available, hour_start),
           *problems, _tuning(advisors, tuning)]
    if (links or {}).get("value"):
        out.append(_geo(links["value"]))
    return out


def limit_names(row):
    """The LIMITS metrics that apply: DTU only on DTU tiers, memory not on a pool's databases."""
    tier = (row.get("sku") or {}).get("tier")
    return [m for m, _, _ in LIMITS if (m != "dtu_consumption_percent" or tier in DTU_TIERS)
            and (m != "sql_instance_memory_percent" or not (row.get("properties") or {}).get("elasticPoolId"))]


def tier_text(row):
    sku, props = row.get("sku") or {}, row.get("properties") or {}
    name, tier, size = sku.get("name") or "", sku.get("tier") or "", sku.get("capacity")
    if props.get("elasticPoolId"):
        return f"in elastic pool {props['elasticPoolId'].rsplit('/', 1)[-1]}: its limits are the pool's"
    if "_S_" in name:
        return f"{tier} serverless: {props.get('minCapacity') or 0:g} to {size or 0:g} vCores with load, {pause_text(props)}"
    if tier in DTU_TIERS:
        return f"{tier} {props.get('currentServiceObjectiveName') or name} ({size} DTUs)"
    return f"{tier}, {size} vCores ({sku.get('family') or name})"


def _database(row, usages):
    props = row.get("properties") or {}
    status = props.get("status")
    colour, words = STATUS.get(status, (WARNING, status))
    facts = [fact("Status", words, colour), fact("Tier", tier_text(row)),
             fact("Zone redundant", "yes" if props.get("zoneRedundant") else "no: one zone"),
             fact("Read replicas", "readable secondary on" if props.get("readScale") == "Enabled" else None),
             fact("Max size", f"{props['maxSizeBytes'] / 2**30:,.0f} GiB" if props.get("maxSizeBytes") else None),
             fact("Backup copies", (props.get("currentBackupStorageRedundancy") or "").replace("Geo", "geo-redundant") or None)]
    for usage in (usages or {}).get("value") or []:
        u = usage.get("properties") or usage
        current, limit = u.get("currentValue"), u.get("limit")
        if current is not None and limit:
            ratio, reserved = current / limit, "allocated" in str(usage.get("name") or u.get("displayName")).lower()
            label = (u.get("displayName") or usage.get("name")) + (" (file space reserved, not all used)" if reserved else "")
            facts.append(fact(label, f"{ratio:.0%} of limit", None if reserved
                              else CRITICAL if ratio > 0.95 else WARNING if ratio > 0.85 else HEALTHY))
    return {"title": "Database", "facts": [f for f in facts if f["value"] != "–" or f["label"] in ("Status", "Tier")]}


def load_section(row, limits, hour_start):
    facts = []
    for metric, label, means in LIMITS:
        if metric not in limits:
            continue
        recent, worst = peak(limits[metric], hour_start), peak(limits[metric])
        if worst is None:
            continue
        colour = limit_colour(recent) if means else None
        last = "no data in the last hour" if recent is None else f"{recent:.0f}% at most in the last hour"
        facts.append(fact(label, f"{last}, {worst:.0f}% in 24 h" + (f"; at 100% {means}" if colour in (WARNING, CRITICAL) else ""),
                          colour))
    paused = (row.get("properties") or {}).get("status") == "Paused"
    if not facts:
        facts.append(fact("Load", "no data in 24 h" + (": it was paused" if paused else "")))
    return {"title": "Load, against its limits", "facts": facts, "note": (
        f"The highest 5-minute share of each limit, from Azure Monitor. Yellow from {WARN_AT}% in the last hour, red "
        f"from {CRIT_AT}%; the 24-hour peak says whether it's new. Memory isn't coloured: SQL fills it with cache "
        "by design." + (
            " A database in an elastic pool shares the pool's limits: the server's Details show the pool."
            if (row.get("properties") or {}).get("elasticPoolId") else ""))}


def _connections(connections, ok, available, hour_start):
    facts = []
    for metric, label, colour in CONNECTIONS:
        day, hour = summed(connections.get(metric) or []), summed(connections.get(metric) or [], hour_start)
        if day:
            facts.append(fact(label, f"{day:,.0f} in 24 h, {hour:,.0f} in the last hour", colour if hour else None))
    if not facts:
        facts.append(fact("Connections", "none failed, blocked or deadlocked in 24 h", HEALTHY))
    lowest = min((v for s in available for _, v in s["points"] if v is not None), default=None)
    facts += [fact("Connected in 24 h", f"{summed(ok):,.0f}"),
              fact("Availability, lowest hour", "no data" if lowest is None else f"{lowest:g}%",
                   None if lowest is None else HEALTHY if lowest >= 100 else WARNING)]
    return {"title": "Connections", "facts": facts, "note": (
        "From Azure Monitor. Coloured while it happens in the last hour. Client's side: a wrong password, an "
        "account without access or a database that doesn't exist; Azure's side: the service itself failed.")}


def _tuning(advisors, tuning):
    options = (tuning or {}).get("properties", {}).get("options") or {}
    on = [words for key, words in TUNING.items() if (options.get(key) or {}).get("actualState") == "On"]
    rows = []
    for advisor in advisors if isinstance(advisors, list) else []:
        for action in (advisor.get("properties") or {}).get("recommendedActions") or []:
            p = action.get("properties") or {}
            state = (p.get("state") or {}).get("currentValue")
            if state in ("Expired", "Ignored", "Reverted", "Success"):
                continue
            d = p.get("details") or {}
            rows.append([ACTIONS.get(advisor.get("name"), advisor.get("name")),
                         ".".join(x.strip("[]") for x in (d.get("schema"), d.get("table")) if x) or None,
                         " ".join(filter(None, [d.get("indexName"), f"on {d['indexColumns']}" if d.get("indexColumns") else ""])) or None,
                         _impact(p.get("estimatedImpact") or []), state, (p.get("validSince") or "")[:10] or None])
    facts = [fact("Azure applies on its own", ", ".join(on) if on else "nothing: suggestions wait for someone"),
             fact("Suggestions waiting", f"{len(rows)}" if rows else "none", WARNING if rows and not on else None,
                  setting=True)]
    return {"title": "Tuning", "facts": facts, "note": (
        "Azure's own index and plan suggestions from how the database is used. Applying one is a change to the "
        "database: do it from the portal or by its owner." if rows else None),
        "table": {"columns": ["Suggestion", "Table", "Index", "Estimated", "State", "Since"], "rows": rows} if rows else None}


def _impact(estimates):
    words = []
    for e in estimates:
        value, name = e.get("absoluteValue") or e.get("changeValueAbsolute"), e.get("dimensionName")
        if value is None:
            continue
        if name == "SpaceChange":
            words.append(f"{value:+,.1f} MB space")
        elif name == "AffectedQueriesCpuUtilization":
            words.append(f"{value:,.0f}% CPU of the queries it helps")
        elif name == "QueriesWithImprovedPerformance":
            words.append(f"{value:,.0f} queries faster")
    return ", ".join(words) or None


def _geo(links):
    facts = []
    for link in links:
        p = link.get("properties") or {}
        state = p.get("replicationState")
        facts.append(fact(f"{p.get('role')} → {p.get('partnerServer')}/{p.get('partnerDatabase') or ''}".rstrip("/"),
                          f"{state or 'unknown'}" + (f", {p['percentComplete']}% seeded" if state == "SEEDING" else ""),
                          HEALTHY if state in ("CATCH_UP", "SEEDING", None) else WARNING))
    return {"title": "Geo-replication", "facts": facts, "note": "CATCH_UP: the copy is current; SEEDING: being created."}
