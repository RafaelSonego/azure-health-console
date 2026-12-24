"""A SQL server's Details for an incident: its databases with tier, status and busiest hour, its elastic pools against
their limits, failover groups, and how it lets people in, in words. What Reader sees; never logins' passwords."""
from datetime import timedelta

from ..model import CRITICAL, WARNING
from .details_parts import Reads, fact, limit_colour, peak
from .scale_rules import plural
from .sql_details import DTU_TIERS, STATUS, tier_text

LOAD_READS = 50  # databases whose busiest hour is read, one read each
RESTING = {"Online", "Paused", "Pausing", "Resuming", "Scaling"}
WEAK_TLS = {"None", "1.0", "1.1"}
POOL_COLUMNS = ["Pool", "Size", "Databases", "Busiest hour (24 h)", "Storage", "Each database gets"]


def sections(client, row, tolerant):
    """Server, Databases, Elastic pools (when it has any), Failover groups (when it has any)."""
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    (databases, _), (pools, _), (groups, _), (rules, _), audit = Reads.all(
        lambda: day.list(f"{row['id']}/databases"), lambda: day.list(f"{row['id']}/elasticPools"),
        lambda: day.list(f"{row['id']}/failoverGroups"), lambda: day.list(f"{row['id']}/firewallRules"),
        lambda: day.get(f"{row['id']}/auditingSettings/default"))
    databases = [d for d in databases if d.get("name") != "master"]
    shown = databases[:LOAD_READS]
    loads = Reads.all(*[lambda d=d: _busiest(day, f"databases/{d.get('name')}", d) for d in shown],
                      *[lambda p=p: _busiest(day, f"elasticPools/{p.get('name')}", p, storage=True) for p in pools])
    hour_start = day.now - timedelta(hours=1)
    out = [_server(row, rules, audit), _databases(databases, loads[:len(shown)], hour_start)]
    if pools:
        out.append(_pools(pools, databases, loads[len(shown):], hour_start))
    if groups:
        out.append(_groups(groups))
    return out


def _busiest(reads, child, item, storage=False):
    """(label, its load series, its storage series): CPU, or DTU on a DTU tier, at its highest each hour over 24 h."""
    dtu = (item.get("sku") or {}).get("tier") in DTU_TIERS
    load = reads.series("dtu_consumption_percent" if dtu else "cpu_percent", "Maximum", "PT1H", resource=child)
    return "DTU" if dtu else "CPU", load, reads.series("storage_percent", "Maximum", "PT1H", resource=child) if storage else []


def _server(row, rules, audit):
    props = row.get("properties") or {}
    admin = props.get("administrators") or {}
    tls = props.get("minimalTlsVersion")
    anyone_azure = any((r.get("properties") or {}).get("startIpAddress") == "0.0.0.0"
                       and (r.get("properties") or {}).get("endIpAddress") == "0.0.0.0" for r in rules)
    return {"title": "Server", "facts": [
        fact("State", props.get("state")),
        fact("Entra admin", f"{admin.get('login')} ({(admin.get('principalType') or '').lower() or 'unknown'})"
             if admin.get("login") else "none: only SQL logins can manage it"),
        fact("Sign-in", "only Entra ID: no SQL logins with passwords" if admin.get("azureADOnlyAuthentication")
             else "Entra ID and SQL logins with passwords"),
        fact("Minimum TLS", tls if tls not in (None, "None") else "not set: old TLS versions are accepted",
             WARNING if tls in WEAK_TLS or tls is None else None, setting=True),
        fact("Public network access", "on: the firewall rules below decide who gets in"
             if props.get("publicNetworkAccess") == "Enabled" else "off: only private endpoints"),
        fact("Firewall rules", f"{len(rules)}" + ("; one lets any Azure service in, any customer's included"
                                                  if anyone_azure else "")),
        fact("Auditing", "on" if (audit.get("properties") or {}).get("state") == "Enabled" else "off")]}


def _databases(databases, loads, hour_start):
    rows, busy, down = [], [], []
    for i, d in enumerate(databases):
        status = (d.get("properties") or {}).get("status")
        if status not in RESTING:
            down.append(f"{d.get('name')} ({status})")
        label, series, _ = loads[i] if i < len(loads) else (None, [], [])
        recent, worst = peak(series, hour_start), peak(series)
        if limit_colour(recent) in (WARNING, CRITICAL):
            busy.append((recent, d.get("name"), label))
        rows.append([d.get("name"), tier_text(d), STATUS.get(status, (None, status))[1].split(":")[0],
                     None if worst is None else f"{label} {worst:.0f}%"])
    facts = [fact("Databases", f"{len(databases)}")]
    if down:
        facts.append(fact("Not online", ", ".join(down), WARNING))
    for recent, name, label in sorted(busy, reverse=True):
        facts.append(fact(f"Busy: {name}", f"{label} {recent:.0f}% at most in the last hour", limit_colour(recent)))
    unread = max(0, len(databases) - LOAD_READS)
    return {"title": "Databases", "facts": facts, "note": (
        "Busiest hour: the highest share of CPU (DTU on a DTU tier) in an hour over 24 h; a database's own Details "
        "show every limit." + (f" Read for the first {LOAD_READS}; {unread:,} more aren't." if unread else "")),
        "table": {"columns": ["Database", "Tier", "Status", "Busiest hour (24 h)"], "rows": rows} if rows else None}


def _pools(pools, databases, loads, hour_start):
    facts, rows = [], []
    for pool, (label, load, storage) in zip(pools, loads):
        props, sku = pool.get("properties") or {}, pool.get("sku") or {}
        members = sum(1 for d in databases if ((d.get("properties") or {}).get("elasticPoolId") or "").lower()
                      == (pool.get("id") or "").lower())
        recent, worst, space = peak(load, hour_start), peak(load), peak(storage)
        colour = limit_colour(recent)
        if colour in (WARNING, CRITICAL):
            facts.append(fact(f"Pool {pool.get('name')}", f"{label} {recent:.0f}% at most in the last hour: every "
                              "database in it slows down", colour))
        per = props.get("perDatabaseSettings") or {}
        unit = "DTUs" if sku.get("tier") in DTU_TIERS else "vCores"
        rows.append([pool.get("name"), f"{sku.get('tier')}, {sku.get('capacity')} {unit}", f"{members}",
                     None if worst is None else f"{label} {worst:.0f}%", None if space is None else f"{space:.0f}%",
                     f"{per.get('minCapacity', 0):g} to {per.get('maxCapacity', 0):g} {unit}" if per else None])
    return {"title": f"Elastic pools ({len(pools)})", "facts": facts, "note": (
        "Databases in a pool share its limits: one busy database slows the others. Busiest hour over 24 h; coloured "
        "from the last hour."), "table": {"columns": POOL_COLUMNS, "rows": rows}}


def _groups(groups):
    facts = []
    for group in groups:
        p = group.get("properties") or {}
        partners = ", ".join(f"{(s.get('id') or '').rsplit('/', 1)[-1]} ({(s.get('replicationRole') or '').lower()})"
                             for s in p.get("partnerServers") or [])
        policy = p.get("readWriteEndpoint") or {}
        when = (f"automatic after {policy.get('failoverWithDataLossGracePeriodMinutes')} min"
                if policy.get("failoverPolicy") == "Automatic" else "manual")
        state = p.get("replicationState")
        facts.append(fact(group.get("name"), f"this server is {(p.get('replicationRole') or '').lower()}; partner {partners}; "
                          f"failover {when}; {plural(len(p.get('databases') or []), 'database')}"
                          + (f"; {state}" if state else ""),
                          WARNING if state not in (None, "CATCH_UP", "SEEDING") else None))
    return {"title": "Failover groups", "facts": facts, "note": (
        "A failover group moves its databases to the partner server together; apps that use its listener name follow.")}
