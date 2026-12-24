"""A Cosmos DB account's Details: throttled and failing requests by container, who that was from its request logs,
each container's throughput against its busiest partition, how far behind the other regions are, its set-up."""
from datetime import datetime, timedelta, timezone

from healthconsole.core import graph
from healthconsole.core.arm import AccessDenied
from healthconsole.core.explore import cosmos_details
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import FakeClient, details_tab, facts_of, rid, timed_metrics

ACCOUNT = rid("data", "Microsoft.DocumentDB/databaseAccounts", "shop-cosmos")
OID = "5b1e0c2d-3f4a-4b5c-8d6e-7f8a9b0c1d2e"
DIMS = {("TotalRequests", "PT5M"): ("StatusCode", "DatabaseName", "CollectionName"),
        ("NormalizedRUConsumption", "PT1H"): ("DatabaseName", "CollectionName"),
        ("ReplicationLatency", "PT1H"): ("SourceRegion", "TargetRegion")}
BUSY = {("TotalRequests", "PT5M"): {("429", "shop", "orders"): [0] * 258 + [9] * 6 + [0] * 17 + [4],
                                    ("503", "shop", "carts"): [2] + [0] * 287, ("404", "shop", "orders"): [7] * 10},
        ("TotalRequests", "PT1H"): {(): [1000] * 24},
        ("ServiceAvailability", "PT1H"): {(): [100] * 24},
        ("NormalizedRUConsumption", "PT1H"): {("shop", "orders"): [40, 100, 70], ("shop", "carts"): [12]},
        ("ReplicationLatency", "PT1H"): {("Canada Central", "Canada East"): [20, 518, 30]}}
QUIET = {("TotalRequests", "PT5M"): {("404", "shop", "orders"): [3]}, ("TotalRequests", "PT1H"): {(): [50]}}
ORDERS = {"name": "orders", "properties": {"resource": {"partitionKey": {"paths": ["/customerId"]}, "defaultTtl": 432000}}}
CARTS = {"name": "carts", "properties": {"resource": {"partitionKey": {"paths": ["/cartId"]}, "defaultTtl": -1}}}
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "DataPlaneRequests", "enabled": True}]}}]}


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def logs(rows):
    columns = ["code", "mongo", "op", "db", "coll", "ip", "agent", "oid", "key", "hits", "newest", "charge"]
    return {"tables": [{"columns": [{"name": c} for c in columns], "rows": [[r.get(c) for c in columns] for r in rows]}]}


def tab(by_key=BUSY, kind="GlobalDocumentDB", capabilities=(), regions=1, diag=SENDS, log_rows=(), gets=None,
        clients=None, **props):
    row = {"id": ACCOUNT, "name": "shop-cosmos", "type": "microsoft.documentdb/databaseaccounts", "kind": kind,
           "properties": {"locations": [{"locationName": n, "failoverPriority": i, "isZoneRedundant": i == 0}
                                        for i, n in enumerate(["Canada Central", "Canada East"][:regions])],
                          "capabilities": [{"name": c} for c in capabilities],
                          "consistencyPolicy": {"defaultConsistencyLevel": "Session"}, **props}}
    answers = gets if gets is not None else {
        "/containers/orders/throughputSettings": None,
        "/containers/carts/throughputSettings": {"properties": {"resource": {"throughput": 400}}},
        "/sqlDatabases/shop/throughputSettings": {"properties": {"resource": {"throughput": 4000,
                                                                              "autoscaleSettings": {"maxThroughput": 4000}}}},
        "/sqlDatabases/shop/containers": {"value": [ORDERS, CARTS]},
        "/sqlDatabases": {"value": [{"name": "shop"}]}}
    answer = log_rows if callable(log_rows) else logs(log_rows)
    return details_tab(row, {"/diagnosticSettings": diag, **answers,
                             "/providers/Microsoft.Insights/metrics": timed_metrics(by_key, DIMS)},
                       posts={"/providers/microsoft.insights/logs": answer}, client_out=clients)


def test_throttling_is_yellow_while_it_lasts_and_names_the_containers():
    clients = []
    sections, errors = tab(clients=clients)
    shown = facts_of(sections["Requests"])
    assert shown["Throttled (429)"] == ("58 in 24 h, 4 in the last hour: shop/orders 58", WARNING)
    assert shown["Server errors (5xx)"] == ("2 in 24 h, 0 in the last hour: shop/carts 2", None)  # earlier: counted
    assert shown["Other answers (404)"][0].startswith("70 in 24 h: not found")
    assert shown["Requests in 24 h"] == ("24,000", None) and shown["Availability, lowest hour"] == ("100%", HEALTHY)
    assert "Requests" not in shown and errors == []
    assert any(p.endswith(f"{ACCOUNT}/providers/microsoft.insights/logs") for p, _, _ in clients[0].posted)


def test_a_quiet_account_is_green_reads_no_logs_and_a_server_error_now_is_red():
    clients = []
    sections, _ = tab(QUIET, clients=clients)
    assert facts_of(sections["Requests"])["Requests"] == ("nothing throttled, refused or failing in 24 h", HEALTHY)
    assert "Who was throttled or failed" not in sections and clients[0].posted == []
    failing = {("TotalRequests", "PT5M"): {("500", "shop", "carts"): [1]}, ("ServiceAvailability", "PT1H"): {(): [100, 99.5]}}
    shown = facts_of(tab(failing)[0]["Requests"])
    assert shown["Server errors (5xx)"][1] == CRITICAL and shown["Availability, lowest hour"] == ("99.5%", WARNING)


def test_who_was_throttled_names_the_caller_app_container_and_why(monkeypatch):
    monkeypatch.setattr(FakeClient, "token_provider", object(), raising=False)
    monkeypatch.setattr(graph, "directory_object", lambda provider, oid: {"type": "servicePrincipal", "name": "orders-api"})
    rows = [{"code": 429, "op": "Query", "db": "shop", "coll": "orders", "ip": "10.1.2.3", "agent": "azure-cosmos-js/4",
             "oid": OID, "key": "AadToken", "hits": 58, "newest": ago(3), "charge": 5800.4},
            {"code": 401, "op": "ReadFeed", "db": "shop", "coll": "carts", "key": "PrimaryReadonlyMasterKey", "hits": 2,
             "newest": ago(60), "charge": 0},
            {"code": 0, "mongo": "16500", "op": "find", "db": "shop", "coll": "carts", "key": "PrimaryMasterKey",
             "ip": "10.9.9.9", "hits": 1},
            {"code": 503, "op": "Upsert", "key": "ResourceToken", "hits": 1}]
    who = tab(log_rows=rows)[0]["Who was throttled or failed"]["table"]
    assert who["columns"] == ["Who", "App", "Container", "Asked to", "Why", "Times", "RU charged", "Last"]
    assert who["rows"][0] == ["orders-api (app) from 10.1.2.3", "azure-cosmos-js/4", "shop/orders", "Query",
                              "throttled: no RU/s left in that second", "58", "5,800", "3 min ago"]
    assert who["rows"][1][0] == "someone with the read-only key" and who["rows"][1][4].startswith("not signed in")
    assert who["rows"][1][6] is None  # Azure logged no charge
    assert who["rows"][2][0] == "someone with the account key from 10.9.9.9" and who["rows"][2][4].startswith("throttled")
    assert who["rows"][3][2] is None and who["rows"][3][4] == "Azure failed the request"


def test_who_was_throttled_says_when_logs_aren_t_sent_are_empty_or_unreadable():
    clients = []
    unsent = tab(diag={"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "MongoRequests",
                                                                                 "enabled": False}]}}]}, clients=clients)
    assert facts_of(unsent[0]["Who was throttled or failed"])["Logs"][0].startswith("not sent")
    assert clients[0].posted == []  # nothing to query
    assert facts_of(tab()[0]["Who was throttled or failed"])["Logs"][0].startswith("no throttled, refused or failed")

    def refused(body):
        raise AccessDenied("logs: needs Log Analytics Reader")
    gone = tab(log_rows=refused)[0]["Who was throttled or failed"]
    assert facts_of(gone)["Logs"][0].startswith("not readable within 10 s")


def test_throughput_lists_each_container_with_its_ru_busiest_partition_and_429s():
    section = tab()[0]["Throughput (2 containers)"]
    assert facts_of(section) == {"Database shop": ("autoscale up to 4,000 RU/s, shared by its containers without their own",
                                                   None)}
    assert section["table"]["rows"] == [
        ["shop", "orders", "the database's", "100%", "58", "/customerId", "5 days"],
        ["shop", "carts", "400 RU/s", "12%", "0", "/cartId", "on, per item"]]


def test_mongo_and_table_accounts_read_their_own_lists(monkeypatch):
    monkeypatch.setattr(cosmos_details, "THROUGHPUT_READS", 1)
    def past_the_cap(params):
        raise AssertionError("read a container's throughput past THROUGHPUT_READS")
    mongo = {"/collections/events/throughputSettings": None, "/collections/users/throughputSettings": past_the_cap,
             "/mongodbDatabases/app/throughputSettings": None,
             "/mongodbDatabases/app/collections": {"value": [
                 {"name": "events", "properties": {"resource": {"shardKey": {"tenant": "Hash"}, "indexes": [
                     {"key": {"keys": ["_ts"]}, "options": {"expireAfterSeconds": 3600}}]}}},
                 {"name": "users", "properties": {"resource": {}}}]},
             "/mongodbDatabases": {"value": [{"name": "app"}]}}
    section = tab(QUIET, kind="MongoDB", gets=mongo)[0]["Throughput (2 containers)"]
    assert section["table"]["rows"][0] == ["app", "events", None, None, "0", "tenant", "1 hour"]
    assert section["table"]["rows"][1][5:] == [None, "off"]
    assert cosmos_details._ttl({"properties": {"resource": {"defaultTtl": 8000000}}}) == "about 93 days"
    assert cosmos_details._ttl({"properties": {"resource": {"defaultTtl": 90}}}) == "90 s"
    assert section["note"].endswith("Throughput is read for the first 1 containers; 1 more aren't.")
    table = {"/tables/audit/throughputSettings": {"properties": {"resource": {"throughput": 400}}},
             "/tables": {"value": [{"name": "audit", "properties": {"resource": {}}}]}}
    rows = tab(QUIET, capabilities=["EnableTable"], gets=table)[0]["Throughput (1 container)"]["table"]["rows"]
    assert rows == [[None, "audit", "400 RU/s", None, "0", None, "off"]]


def test_regions_say_how_far_behind_only_with_a_second_region():
    two = facts_of(tab(regions=2)[0]["Regions"])
    assert two["Canada Central (priority 0)"] == ("writes here, zone redundant", None)
    assert two["Canada East (priority 1)"] == ("reads only, single zone", None)
    assert two["Canada Central → Canada East"] == ("at most 518 ms behind in 24 h", None)
    clients = []
    one = tab(clients=clients)[0]["Regions"]
    assert list(facts_of(one)) == ["Canada Central (priority 0)"] and one["note"] is None


def test_the_account_is_said_in_words():
    shown = facts_of(tab(QUIET, capabilities=["EnableServerless"], disableLocalAuth=True, enableAutomaticFailover=True,
                         backupPolicy={"type": "Continuous"})[0]["Account"])
    assert shown["Throughput model"][0].startswith("serverless")
    assert shown["Keys"][0].startswith("turned off: only Entra ID")
    assert shown["Automatic failover"][0].startswith("on:") and shown["Backup"][0].startswith("continuous")
    assert shown["Consistency"][0].startswith("session:") and shown["Writes"] == ("in one region", None)
