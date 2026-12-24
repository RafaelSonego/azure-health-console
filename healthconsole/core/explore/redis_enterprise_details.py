"""An Azure Managed Redis (Redis Enterprise) cache's Details for an incident: its state, the last hour at its worst
(server load, memory, the busiest node, evictions, a replica link down, geo-replication), and each database's
eviction policy, persistence and geo-replication in words. Never its access keys, never what's in the cache."""
import re

from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, fact, total
from .redis_cache import BUSY, POLICIES, busiest, level

NODES = "InstanceId eq '*'"
CLUSTERING = {"OSSCluster": "OSS cluster: clients must support Redis Cluster and connect to each node",
              "EnterpriseCluster": "Enterprise cluster: one endpoint, clients needn't support Redis Cluster",
              "NoCluster": "not clustered: one shard"}
REDUNDANCY = {"ZR": "across zones", "LR": "in one zone", "None": "none"}


def sections(client, row, tolerant):
    """Cache, Load (last hour), Databases."""
    reads = Reads(client, row, tolerant)
    (databases, _), load, memory, cpu, clients, evicted, latency, links, geo = Reads.all(
        lambda: reads.list(f"{row['id']}/databases"),
        lambda: reads.series("serverLoad", "Maximum", "PT5M"),
        lambda: reads.series("usedmemorypercentage", "Maximum", "PT5M"),
        lambda: reads.series("percentProcessorTime", "Maximum", "PT5M", NODES),
        lambda: reads.series("connectedclients", "Maximum", "PT5M", NODES),
        lambda: reads.series("evictedkeys", "Total", "PT1H"),
        lambda: reads.series("cacheLatency", "Average", "PT5M"),
        lambda: reads.series("ShardReplicationLinkUp", "Minimum", "PT5M"),
        lambda: reads.series("geoReplicationHealthy", "Minimum", "PT5M"))
    geo_on = any(_linked(d) for d in databases)
    return [_cache(row, databases),
            _load(load, memory, cpu, clients, evicted, latency, links, geo if geo_on else None),
            _databases(databases)]


def state_colour(state):
    """Running is healthy, a failed operation red, anything else (updating, disabled) yellow."""
    return HEALTHY if state == "Running" else CRITICAL if (state or "").endswith("Failed") else WARNING if state else None


def _cache(row, databases):
    p = row.get("properties") or {}
    ha = p.get("highAvailability")
    versions = sorted({(d.get("properties") or {}).get("redisVersion") for d in databases} - {None})
    return {"title": "Cache", "facts": [
        fact("State", p.get("resourceState") or p.get("provisioningState"), state_colour(p.get("resourceState"))),
        fact("SKU", ((row.get("sku") or {}).get("name") or "").replace("_", " ") or None),
        fact("High availability", "on: a replica takes over when a node fails" if ha != "Disabled"
             else "off: no replica, a node failure loses the cache's data", WARNING if ha == "Disabled" else None,
             setting=True),
        fact("Spread", REDUNDANCY.get(p.get("redundancyMode"), p.get("redundancyMode"))),
        fact("Redis version", ", ".join(versions) or None),
        fact("Host", p.get("hostName"))]}


def _peak(label, series):
    value, node, nodes = busiest(series)
    return value, fact(label, "no data" if value is None else f"{value:g}%" + (f" (node {node})" if nodes > 1 else ""),
                       level(value))


def _load(load, memory, cpu, clients, evicted, latency, links, geo):
    _, load_fact = _peak("Server load, highest", load)
    _, memory_fact = _peak("Memory used, highest", memory)
    _, cpu_fact = _peak("CPU, busiest node", cpu)
    most, node, nodes = busiest(clients)
    removed = total(evicted)
    slowest = max((v for s in latency for _, v in s["points"] if v is not None), default=None)
    facts = [load_fact, memory_fact, cpu_fact,
             fact("Connected clients, highest", "no data" if most is None else f"{most:g}" + (
                 f" (node {node})" if nodes > 1 else "")),
             fact("Keys evicted", f"{removed:,.0f}" + (": removed to make room, the cache is full for its policy"
                                                       if removed else ""), WARNING if removed else None),
             fact("Latency, slowest 5 minutes", "no data" if slowest is None else f"{slowest / 1000:.2f} ms")]
    down = min((v for s in links for _, v in s["points"] if v is not None), default=None)
    if down is not None:
        facts.append(fact("Replica links", "a link between a shard and its replica was down" if down < 1 else "up",
                          CRITICAL if down < 1 else HEALTHY))
    if geo is not None:
        healthy = min((v for s in geo for _, v in s["points"] if v is not None), default=None)
        if healthy is not None:
            facts.append(fact("Geo-replication", "unhealthy: the other region's copy isn't keeping up" if healthy < 1
                              else "healthy", CRITICAL if healthy < 1 else HEALTHY))
    return {"title": "Load, last hour", "facts": facts, "note": (
        f"From Azure Monitor, at its worst in the last hour. Yellow from {BUSY}% (expect timeouts), red at 100%. "
        "Azure doesn't publish a client limit for this tier, so clients aren't coloured. A replica link down or "
        "geo-replication unhealthy is red: a failover then would lose recent writes.")}


def policy_words(policy):
    """Words for an eviction policy, as Azure names it here (AllKeysLFU) or as Redis does (allkeys-lfu)."""
    key = re.sub(r"^(allkeys|volatile)(?!-)", r"\1-", (policy or "").lower())
    return f"{policy}: {POLICIES[key]}" if key in POLICIES else policy


def _persistence(p):
    saved = p.get("persistence") or {}
    ways = ([f"append-only file every {saved.get('aofFrequency') or '1s'}"] if saved.get("aofEnabled") else []) \
        + ([f"snapshot every {saved.get('rdbFrequency')}"] if saved.get("rdbEnabled") else [])
    return ", ".join(ways) if ways else "none: the data lives only in memory, so losing a node and its replica loses it"


def _linked(database):
    return [d for d in ((database.get("properties") or {}).get("geoReplication") or {}).get("linkedDatabases") or []
            if d.get("id")]


def _cache_name(database_id):
    return (re.search(r"/redisenterprise/([^/]+)", database_id, re.I) or [None, database_id])[1]


def _databases(databases):
    facts = []
    for d in databases:
        p, name = d.get("properties") or {}, d.get("name")
        state = p.get("resourceState")
        facts += [fact(f"{name}: state", state, state_colour(state)),
                  fact(f"{name}: eviction policy", policy_words(p.get("evictionPolicy"))),
                  fact(f"{name}: persistence", _persistence(p)),
                  fact(f"{name}: clustering", CLUSTERING.get(p.get("clusteringPolicy"), p.get("clusteringPolicy"))),
                  fact(f"{name}: access keys", "off: only Entra ID sign-in" if p.get("accessKeysAuthentication") == "Disabled"
                       else "on: clients may sign in with a key")]
        for link in _linked(d):
            link_state = link.get("state")
            facts.append(fact(f"{name}: geo-replica", f"{_cache_name(link['id'])}: {link_state}",
                              HEALTHY if link_state == "Linked" else CRITICAL if (link_state or "").endswith("Failed") else WARNING))
    return {"title": f"Databases ({len(databases)})", "facts": facts or [fact("Databases", "none")], "note": (
        "Each database's settings. A state other than Running is yellow, a failed one red; a geo-replica not "
        "Linked is yellow.")}
