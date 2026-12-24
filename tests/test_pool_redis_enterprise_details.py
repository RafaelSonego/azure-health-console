"""Elastic pool and Azure Managed Redis Details. A pool: a vCore pool is read by CPU, a database held at its own cap
is yellow (no cap when a database may use the whole pool), a refused split read says so. A Managed Redis cache: its
state and its databases' in colour, high availability off yellow, geo-replication unhealthy or a partner not linked."""
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from healthconsole.core.explore.redis_enterprise_details import policy_words, state_colour
from tests.conftest import details_tab, facts_of, rid, timed_metrics

POOL = rid("data", "Microsoft.Sql/servers", "shop-sql") + "/elasticPools/shop-pool"
DB = rid("data", "Microsoft.Sql/servers", "shop-sql") + "/databases/"


def pool(tier="GeneralPurpose", capacity=8, most=8):
    return {"id": POOL, "name": "shop-pool", "type": "microsoft.sql/servers/elasticpools", "location": "canadacentral",
            "sku": {"name": "GP_Gen5", "tier": tier, "capacity": capacity},
            "properties": {"state": "Ready", "perDatabaseSettings": {"minCapacity": 0, "maxCapacity": most}}}


def pool_tab(row, split, refuse=(), status="Online"):
    """`split`: {metric: {database name: [5-minute values, the last the newest]}}, read split by database."""
    metrics = {(m, "PT5M", "DatabaseResourceId eq '*'"): {(DB + n,): v for n, v in by_db.items()} for m, by_db in split.items()}
    return details_tab(row, {"/metrics": timed_metrics(metrics, ("DatabaseResourceId",))}, refuse=refuse, queries=[
        ("microsoft.sql/servers/databases", lambda kql: [{"id": DB + n, "name": n, "properties": {"status": status if n == "Stock" else "Online"}}
                                                         for n in ("Orders", "Stock")])])[0]


def test_a_vcore_pool_is_read_by_cpu_and_a_database_may_use_all_of_it():
    busiest = facts_of(pool_tab(pool(), {"cpu_percent": {"Orders": [90, 99]}})["Busiest databases"])
    assert busiest["Orders"] == ("99% of the pool's CPU at most in the last hour, 99% in 24 h", None)
    assert "Orders" not in facts_of(pool_tab(pool(), {"dtu_consumption_percent": {"Orders": [99]}})["Busiest databases"])


def test_a_database_at_its_own_cap_is_yellow():
    split = {"dtu_consumption_percent": {"Orders": [20, 25], "Stock": [10, 20]}}
    busiest = facts_of(pool_tab(pool("Standard", 100, 25), split)["Busiest databases"])
    assert busiest["Orders"][1] == WARNING and "own cap (25% of the pool)" in busiest["Orders"][0]
    assert busiest["Stock"][1] is None


def test_a_database_not_online_is_yellow():
    assert facts_of(pool_tab(pool(), {}, status="Disabled")["Pool"])["Not online"] == ("Stock (Disabled)", WARNING)
    assert "Not online" not in facts_of(pool_tab(pool(), {}, status="Paused")["Pool"])


def test_a_refused_split_read_says_so():
    sections = pool_tab(pool(), {}, refuse=("/metrics",))
    assert facts_of(sections["Busiest databases"]) == {"Databases": ("not readable", None)}


AMR = rid("cache", "Microsoft.Cache/redisEnterprise", "sessions")


def cache(ha="Enabled", state="Running", databases=(), metrics=None):
    row = {"id": AMR, "name": "sessions", "type": "microsoft.cache/redisenterprise", "location": "canadacentral",
           "sku": {"name": "Balanced_B1"}, "properties": {"resourceState": state, "highAvailability": ha}}
    by_key = {(m, "PT5M"): {(): v} for m, v in (metrics or {}).items()}
    return details_tab(row, {"/databases": {"value": list(databases)}, "/metrics": timed_metrics(by_key, ())})[0]


def database(state="Running", link_state=None):
    geo = {"geoReplication": {"linkedDatabases": [
        {"id": AMR + "/databases/default"},
        {"id": rid("cache", "Microsoft.Cache/redisEnterprise", "sessions-ce") + "/databases/default", "state": link_state}]}} \
        if link_state else {}
    return {"name": "default", "properties": {"resourceState": state, "evictionPolicy": "NoEviction",
                                              "persistence": {"aofEnabled": True, "aofFrequency": "1s"}, **geo}}


def test_state_and_high_availability_are_coloured():
    assert [state_colour(s) for s in ("Running", "Updating", "UpdateFailed", None)] == [HEALTHY, WARNING, CRITICAL, None]
    off = facts_of(cache(ha="Disabled", state="Disabled")["Cache"])
    assert off["State"] == ("Disabled", WARNING) and off["High availability"][1] == WARNING


def test_a_geo_replica_not_linked_and_geo_replication_unhealthy_are_said():
    metrics = {"geoReplicationHealthy": [1, 0]}
    sections = cache(databases=[database(link_state="LinkFailed")], metrics=metrics)
    assert facts_of(sections["Load, last hour"])["Geo-replication"][1] == CRITICAL
    found = facts_of(sections["Databases (1)"])
    assert found["default: geo-replica"] == ("sessions-ce: LinkFailed", CRITICAL)
    assert found["default: persistence"][0] == "append-only file every 1s"
    assert found["default: access keys"][0] == "on: clients may sign in with a key"
    entra = {**database(), "properties": {**database()["properties"], "accessKeysAuthentication": "Disabled"}}
    assert facts_of(cache(databases=[entra])["Databases (1)"])["default: access keys"][0] == "off: only Entra ID sign-in"
    assert "Geo-replication" not in facts_of(cache(databases=[database()], metrics=metrics)["Load, last hour"])


def test_eviction_policies_read_the_same_in_either_spelling():
    assert policy_words("VolatileTTL") == "VolatileTTL: when full, removes the keys closest to expiring"
    assert policy_words("NoEviction") == "NoEviction: when full, writes fail: nothing is removed"
    assert policy_words("Future") == "Future"
