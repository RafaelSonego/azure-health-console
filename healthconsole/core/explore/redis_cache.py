"""An Azure Cache for Redis's Details for an incident, from what Reader can see: is it overloaded, full or out of
connections now (the busiest shard, against the cache's own limits), what Redis reported going wrong, and its
settings: eviction policy, patch schedule, geo-replication. Never its access keys, never what's in the cache."""
from .. import ids
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, fact, total

BUSY, FULL = 80, 100  # Microsoft's guidance: above 80% server load or memory, expect timeouts; at 100% they fail
SHARDS = "ShardId eq '*'"
UNREAD = {"unread": True}
# What maxmemory-policy does when the cache is full (Redis's own policy names).
POLICIES = {"noeviction": "when full, writes fail: nothing is removed",
            "allkeys-lru": "when full, removes the least recently used keys",
            "allkeys-lfu": "when full, removes the least often used keys",
            "allkeys-random": "when full, removes random keys",
            "volatile-lru": "when full, removes the least recently used keys that have an expiry",
            "volatile-lfu": "when full, removes the least often used keys that have an expiry",
            "volatile-random": "when full, removes random keys that have an expiry",
            "volatile-ttl": "when full, removes the keys closest to expiring"}
# Redis's error types (the `errors` metric), what each means and its colour; one Azure adds later shows uncoloured.
ERRORS = {"Dataloss": ("data was lost: both copies restarted, or a failover lost recent writes", CRITICAL),
          "Failover": ("the cache failed over to its replica: clients had to reconnect", WARNING),
          "UnresponsiveClients": ("clients didn't read replies fast enough, so Redis dropped them", WARNING),
          "AOF": ("saving to its append-only file failed", WARNING), "RDB": ("saving a snapshot failed", WARNING),
          "Import": ("an import failed", WARNING), "Export": ("an export failed", WARNING),
          "AADAuthenticationFailure": ("Entra ID sign-ins were refused", WARNING),
          "MicrosoftEntraAuthenticationFailure": ("Entra ID sign-ins were refused", WARNING),
          "AADTokenExpired": ("clients used expired Entra ID tokens", WARNING),
          "MicrosoftEntraTokenExpired": ("clients used expired Entra ID tokens", WARNING)}


def sections(client, row, tolerant):
    """Details sections for one cache (details_parts.Reads): seven metric reads and two GETs, all Reader."""
    reads, props = Reads(client, row, tolerant), row.get("properties") or {}
    config = props.get("redisConfiguration") or {}
    load = _load(reads, config)
    out = [_cache(props, config, load["memory"]), load["section"]]
    out.append(_patches(reads.get(f"{row['id']}/patchSchedules/default", unreadable=UNREAD)))
    linked = reads.get(f"{row['id']}/linkedServers").get("value") or []
    if linked:
        out.append({"title": "Geo-replication", "facts": [
            fact(ids.name_of((link.get("properties") or {}).get("linkedRedisCacheId")),
                 (link.get("properties") or {}).get("serverRole")) for link in linked]})
    return out


def _patches(answer):
    entries = (answer.get("properties") or {}).get("scheduleEntries") or []
    return {"title": "Patch schedule", "facts": [
        fact(e.get("dayOfWeek"), f"{e.get('startHourUtc')}:00 UTC for {e.get('maintenanceWindow', 'PT5H')}")
        for e in entries] or [fact("Schedule", "not readable") if answer is UNREAD
                              else fact("Schedule", "none set: Azure patches at any time", WARNING, setting=True)]}


def _cache(props, config, memory):
    """Its settings, the eviction policy in words: yellow when it would refuse writes and memory is already high."""
    policy = config.get("maxmemory-policy") or ""
    refuses = policy == "noeviction" and memory is not None and memory >= BUSY
    return {"title": "Cache", "facts": [
        fact("Version", props.get("redisVersion")),
        fact("Shards", props.get("shardCount") or 1),
        fact("Replicas per primary", props.get("replicasPerPrimary") or props.get("replicasPerMaster")),
        fact("Eviction policy", f"{policy}: {POLICIES[policy]}" if policy in POLICIES else policy,
             WARNING if refuses else None),
        fact("Client limit", f"{config['maxclients']} per shard" if config.get("maxclients") else None),
        fact("Non-TLS port", props.get("enableNonSslPort")),
        fact("Host", props.get("hostName")),
    ]}


def busiest(series):
    """(highest value in the last hour, the shard it was on, how many shards report)."""
    peaks = {s["label"]: max((v for _, v in s["points"] if v is not None), default=None) for s in series}
    peaks = {shard: v for shard, v in peaks.items() if v is not None}
    if not peaks:
        return None, "", 0
    shard = max(peaks, key=peaks.get)
    return peaks[shard], shard, len(peaks)


def level(percent):
    return None if percent is None else CRITICAL if percent >= FULL else WARNING if percent >= BUSY else HEALTHY


def _peak(label, series):
    value, shard, shards = busiest(series)
    where = f" (shard {shard})" if shards > 1 else ""
    return value, fact(label, "no data" if value is None else f"{value:g}%{where}", level(value))


def _load(reads, config):
    """The last hour at its worst: server load, memory, clients against maxclients, keys removed, Redis's errors."""
    load, load_fact = _peak("Server load, highest", reads.series("serverLoad", "Maximum", "PT5M", SHARDS))
    memory, memory_fact = _peak("Memory used, highest", reads.series("usedmemorypercentage", "Maximum", "PT5M", SHARDS))
    clients, shard, shards = busiest(reads.series("connectedclients", "Maximum", "PT5M", SHARDS))
    limit = int(config["maxclients"]) if str(config.get("maxclients") or "").isdigit() else None
    share = None if clients is None or not limit else clients * 100 / limit
    facts = [load_fact, memory_fact, fact(
        "Connected clients, highest", "no data" if clients is None else f"{clients:g}" + (
            f" of {limit} ({share:.0f}%)" if share is not None else "") + (f" (shard {shard})" if shards > 1 else ""),
        level(share))]
    evicted = total(reads.series("evictedkeys", "Total", "PT1H"))
    facts += [fact("Keys evicted", f"{evicted:,.0f}" + (": removed to make room, the cache is full for its policy"
                                                        if evicted else ""), WARNING if evicted else None),
              fact("Keys expired", f"{total(reads.series('expiredkeys', 'Total', 'PT1H')):,.0f}")]
    for kind, seen in sorted(_errors(reads.series("errors", "Maximum", "PT1H", "ErrorType eq '*'")).items()):
        meaning, status = ERRORS.get(kind, ("", None))
        facts.append(fact(kind, f"seen {seen:g} time{'s' if seen != 1 else ''}" + (f": {meaning}" if meaning else ""),
                          status))
    return {"memory": memory, "section": {"title": "Load, last hour", "facts": facts, "note": (
        f"From Azure Monitor, at its worst in the last hour; on a clustered cache, the busiest shard. Yellow from {BUSY}% "
        "(Microsoft's guidance: expect timeouts), red at 100% (requests or new connections fail). Then any errors Redis "
        "reported.")}}


def _errors(series):
    """{error type: highest count in the last hour} for the types that happened."""
    found = {s["label"]: max((v or 0 for _, v in s["points"]), default=0) for s in series}
    return {kind: seen for kind, seen in found.items() if seen}
