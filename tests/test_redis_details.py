"""An Azure Cache for Redis's Details: load, memory and clients at the busiest shard, keys removed, Redis's errors,
the eviction policy, the patch schedule and geo-replication."""
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, metric_answer, rid

CACHE = rid("data", "Microsoft.Cache/redis", "shopcache")
QUIET = {"serverLoad": {"0": [10, 20]}, "usedmemorypercentage": {"0": [30, 35]}, "connectedclients": {"0": [40, 50]},
         "evictedkeys": {"": [0]}, "expiredkeys": {"": [1200, 34]}, "errors": {}}


def tab(metrics=None, config=None, patch=None, linked=None, shards=None, refuse=()):
    """The Details of one cache; `metrics` replaces the quiet hour's series by name."""
    config = {"maxclients": "1000", "maxmemory-policy": "volatile-lru"} if config is None else config
    row = {"id": CACHE, "name": "shopcache", "type": "microsoft.cache/redis",
           "properties": {"redisVersion": "6.0", "shardCount": shards, "replicasPerPrimary": 1,
                          "hostName": "shopcache.redis.cache.windows.net", "enableNonSslPort": False,
                          "redisConfiguration": config, "accessKeys": {"primaryKey": "SECRET"}}}
    return details_tab(row, {
        "/providers/Microsoft.Insights/metrics": metric_answer({**QUIET, **(metrics or {})}, "maximum"),
        "/patchSchedules/default": {"properties": {"scheduleEntries": patch}} if patch else None,
        "/linkedServers": {"value": linked or []}}, refuse)


def test_a_quiet_hour_is_green_and_reads_against_the_caches_own_limits():
    sections, errors = tab()
    load = facts_of(sections["Load, last hour"])
    assert load["Server load, highest"] == ("20%", HEALTHY)
    assert load["Memory used, highest"] == ("35%", HEALTHY)
    assert load["Connected clients, highest"] == ("50 of 1000 (5%)", HEALTHY)
    assert load["Keys evicted"] == ("0", None)
    assert load["Keys expired"] == ("1,234", None)
    assert not [label for label in load if label[0].isupper() and label in ("Dataloss", "Failover")]
    cache = facts_of(sections["Cache"])
    assert cache["Eviction policy"] == ("volatile-lru: when full, removes the least recently used keys that have an "
                                        "expiry", None)
    assert cache["Client limit"] == ("1000 per shard", None)
    assert errors == []


def test_load_turns_yellow_at_80_and_red_at_100():
    load = facts_of(tab({"serverLoad": {"0": [79.9]}, "usedmemorypercentage": {"0": [80]},
                         "connectedclients": {"0": [1000]}})[0]["Load, last hour"])
    assert load["Server load, highest"] == ("79.9%", HEALTHY)
    assert load["Memory used, highest"] == ("80%", WARNING)
    assert load["Connected clients, highest"] == ("1000 of 1000 (100%)", CRITICAL)
    assert facts_of(tab({"serverLoad": {"0": [100]}})[0]["Load, last hour"])["Server load, highest"][1] == CRITICAL


def test_a_clustered_cache_shows_its_busiest_shard():
    load = facts_of(tab({"serverLoad": {"0": [20], "1": [91], "2": [None]}, "connectedclients": {"0": [3], "1": [900]}},
                        shards=3)[0]["Load, last hour"])
    assert load["Server load, highest"] == ("91% (shard 1)", WARNING)
    assert load["Connected clients, highest"] == ("900 of 1000 (90%) (shard 1)", WARNING)
    assert load["Memory used, highest"] == ("35%", HEALTHY)  # one shard reporting: no shard named
    assert facts_of(tab(shards=3)[0]["Cache"])["Shards"] == (3, None)


def test_no_limit_or_no_data_still_says_what_it_knows():
    sections, _ = tab({"serverLoad": {}, "connectedclients": {"0": [7]}}, config={})
    load = facts_of(sections["Load, last hour"])
    assert load["Server load, highest"] == ("no data", None)
    assert load["Connected clients, highest"] == ("7", None)
    cache = facts_of(sections["Cache"])
    assert cache["Shards"] == (1, None) and cache["Client limit"] == cache["Eviction policy"] == ("–", None)


def test_refusing_writes_when_full_is_yellow_only_once_memory_is_high():
    policy = {"maxclients": "1000", "maxmemory-policy": "noeviction"}
    assert facts_of(tab(config=policy)[0]["Cache"])["Eviction policy"] == (
        "noeviction: when full, writes fail: nothing is removed", None)
    high = tab({"usedmemorypercentage": {"0": [80]}}, config=policy)[0]
    assert facts_of(high["Cache"])["Eviction policy"][1] == WARNING
    unknown = facts_of(tab(config={"maxmemory-policy": "something-new"})[0]["Cache"])
    assert unknown["Eviction policy"] == ("something-new", None)


def test_evicted_keys_and_redis_errors_are_named_and_coloured():
    load = facts_of(tab({"evictedkeys": {"": [1500, 2]},
                         "errors": {"SomethingNew": [3], "AOF": [0], "Failover": [2, 1], "Dataloss": [0, 1]}}
                        )[0]["Load, last hour"])
    assert load["Keys evicted"] == ("1,502: removed to make room, the cache is full for its policy", WARNING)
    assert load["Dataloss"] == ("seen 1 time: data was lost: both copies restarted, or a failover lost recent writes",
                                CRITICAL)
    assert load["Failover"] == ("seen 2 times: the cache failed over to its replica: clients had to reconnect", WARNING)
    assert load["SomethingNew"] == ("seen 3 times", None)
    assert "AOF" not in load
    assert list(load)[-3:] == ["Dataloss", "Failover", "SomethingNew"]


def test_patch_schedule_and_geo_replication():
    sections, _ = tab(patch=[{"dayOfWeek": "Sunday", "startHourUtc": 3, "maintenanceWindow": "PT6H"},
                             {"dayOfWeek": "Wednesday", "startHourUtc": 22}],
                      linked=[{"properties": {"linkedRedisCacheId": rid("dr", "Microsoft.Cache/redis", "shopcache-ce"),
                                              "serverRole": "Secondary"}}])
    assert facts_of(sections["Patch schedule"]) == {"Sunday": ("3:00 UTC for PT6H", None),
                                                    "Wednesday": ("22:00 UTC for PT5H", None)}
    assert facts_of(sections["Geo-replication"]) == {"shopcache-ce": ("Secondary", None)}
    none, _ = tab()
    assert facts_of(none["Patch schedule"]) == {"Schedule": ("none set: Azure patches at any time", WARNING)}
    assert none["Patch schedule"]["facts"][0]["setting"]  # how it's set up: yellow here, not in Needs attention
    assert "Geo-replication" not in none


def test_a_refused_read_is_named_and_the_keys_never_shown():
    sections, errors = tab(refuse=("/patchSchedules/default",))
    assert len(errors) == 1 and "Required: Reader" in errors[0]
    assert facts_of(sections["Patch schedule"]) == {"Schedule": ("not readable", None)}  # not "none set"
    assert "Load, last hour" in sections
    assert "SECRET" not in repr(sections)
