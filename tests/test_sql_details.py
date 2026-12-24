"""A SQL database's and a SQL server's Details: each limit against the last hour and 24 h, failed connections,
deadlocks/blocking/timeouts/errors from the logs, tuning suggestions, and the server's databases, pools and groups."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.explore import sql_logs, sql_server
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, rid, timed_metrics

SERVER = rid("data", "Microsoft.Sql/servers", "shop-sql")
DB = f"{SERVER}/databases/orders"
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "Deadlocks", "enabled": True}]}}]}
QUIET = {("cpu_percent", "PT5M"): {(): [10] * 12}}
DEADLOCK = """<deadlock><victim-list><victimProcess id="p1"/></victim-list><process-list>
<process id="p1" clientapp="orders-api" transactionname="UPDATE" lockMode="S" isolationlevel="read committed (2)"/>
<process id="p2" clientapp="nightly-job" transactionname="DELETE" lockMode="X" isolationlevel="serializable (4)"/>
</process-list><resource-list><keylock objectname="dbo.Orders" indexname="filtered"/><keylock objectname="filtered"/>
</resource-list></deadlock>"""
COLUMNS = ["what", "code", "sev", "n", "recent", "seen", "msg", "mode", "longest", "distinct", "xml"]


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def logs(rows):
    return {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in rows]}]}


def database(by_key=QUIET, sku=None, diag=SENDS, log_rows=(), gets=None, clients=None, **props):
    row = {"id": DB, "name": "orders", "type": "microsoft.sql/servers/databases",
           "sku": sku or {"name": "GP_Gen5", "tier": "GeneralPurpose", "capacity": 4, "family": "Gen5"},
           "properties": {"status": "Online", "maxSizeBytes": 32 * 2**30, **props}}
    answers = {"/diagnosticSettings": diag, "/providers/Microsoft.Insights/metrics": timed_metrics(by_key, ())}
    answers.update(gets or {})
    return details_tab(row, answers, posts={"/providers/microsoft.insights/logs": logs(log_rows)}, client_out=clients)


def test_a_limit_is_coloured_by_the_last_hour_and_memory_never():
    busy = {("cpu_percent", "PT5M"): {(): [99] * 100 + [20] * 176 + [96] + [30] * 11},
            ("log_write_percent", "PT5M"): {(): [10] * 280 + [82] * 8},
            ("physical_data_read_percent", "PT5M"): {(): [100] * 200 + [5] * 88},
            ("sql_instance_memory_percent", "PT5M"): {(): [99] * 288}}
    shown = facts_of(database(busy)[0]["Load, against its limits"])
    assert shown["CPU"] == ("96% at most in the last hour, 99% in 24 h; at 100% queries wait for CPU", CRITICAL)
    assert shown["Log writes"][1] == WARNING
    assert shown["Data reads"] == ("5% at most in the last hour, 100% in 24 h", HEALTHY)  # was busy, isn't now
    assert shown["Memory"] == ("99% at most in the last hour, 99% in 24 h", None)
    assert "DTU" not in shown and "Workers" not in shown  # no data: no row


def test_dtu_is_read_only_on_a_dtu_tier_and_memory_not_in_a_pool():
    asked = []

    def metrics(params):
        asked.append(params["metricnames"])
        return {"value": []}
    database({}, sku={"name": "S0", "tier": "Standard", "capacity": 10},
             gets={"/providers/Microsoft.Insights/metrics": metrics})
    assert "dtu_consumption_percent" in asked and "sql_instance_memory_percent" in asked
    asked.clear()
    database({}, sku={"name": "ElasticPool", "tier": "GeneralPurpose"}, elasticPoolId=f"{SERVER}/elasticPools/p1",
             gets={"/providers/Microsoft.Insights/metrics": metrics})
    assert "dtu_consumption_percent" not in asked and "sql_instance_memory_percent" not in asked and "cpu_percent" in asked


def test_tier_and_status_in_words_and_paused_is_not_a_problem():
    sections, _ = database({}, sku={"name": "GP_S_Gen5", "tier": "GeneralPurpose", "capacity": 4}, status="Paused",
                           minCapacity=1.0, autoPauseDelay=60)
    shown = facts_of(sections["Database"])
    assert shown["Tier"] == ("GeneralPurpose serverless: 1 to 4 vCores with load, pauses after 60 minutes without use", None)
    assert shown["Status"][1] is None and shown["Status"][0].startswith("paused: serverless")
    assert facts_of(sections["Load, against its limits"])["Load"] == ("no data in 24 h: it was paused", None)
    assert facts_of(database({}, status="Disabled")[0]["Database"])["Status"] == ("Disabled", WARNING)
    pooled = facts_of(database({}, elasticPoolId=f"{SERVER}/elasticPools/p1")[0]["Database"])
    assert pooled["Tier"][0] == "in elastic pool p1: its limits are the pool's"
    dtu = facts_of(database({}, sku={"name": "S0", "tier": "Standard", "capacity": 10}, currentServiceObjectiveName="S0")[0]["Database"])
    assert dtu["Tier"][0] == "Standard S0 (10 DTUs)"


def test_used_space_is_coloured_and_reserved_space_is_not():
    usages = {"value": [{"name": "database_size", "properties": {"displayName": "Database Size", "currentValue": 97, "limit": 100}},
                        {"name": "database_allocated_size", "properties": {"displayName": "Database Allocated Size",
                                                                           "currentValue": 99, "limit": 100}}]}
    shown = facts_of(database({}, gets={"/usages": usages})[0]["Database"])
    assert shown["Database Size"] == ("97% of limit", CRITICAL)
    assert shown["Database Allocated Size (file space reserved, not all used)"] == ("99% of limit", None)


def test_failed_connections_are_coloured_only_while_they_happen():
    found = {("connection_failed_user_error", "PT5M"): {(): [0] * 280 + [3] * 8},
             ("connection_failed", "PT5M"): {(): [5] + [0] * 287},
             ("connection_successful", "PT1H"): {(): [100] * 24}, ("availability", "PT1H"): {(): [100, 99.9]}}
    shown = facts_of(database(found)[0]["Connections"])
    assert shown["Failed, client's side (sign-in, wrong database)"] == ("24 in 24 h, 24 in the last hour", WARNING)
    assert shown["Failed, Azure's side"] == ("5 in 24 h, 0 in the last hour", None)
    assert shown["Connected in 24 h"] == ("2,400", None) and shown["Availability, lowest hour"] == ("99.9%", WARNING)
    quiet = facts_of(database({("availability", "PT1H"): {(): [100]}})[0]["Connections"])
    assert quiet["Connections"][1] == HEALTHY and quiet["Availability, lowest hour"] == ("100%", HEALTHY)


def test_tuning_lists_waiting_suggestions_and_says_what_azure_applies():
    action = {"properties": {"state": {"currentValue": "Active"}, "validSince": "2026-11-30T16:49:05Z",
                             "estimatedImpact": [{"dimensionName": "SpaceChange", "absoluteValue": 3.5}],
                             "details": {"indexName": "ix_orders", "schema": "[dbo]", "table": "[Orders]",
                                         "indexColumns": "[CustomerId]"}}}
    done = {"properties": {"state": {"currentValue": "Success"}, "details": {"table": "[Old]"}}}
    advisors = [{"name": "CreateIndex", "properties": {"recommendedActions": [action, done]}}]
    off = {"properties": {"options": {"createIndex": {"actualState": "Off"}, "forceLastGoodPlan": {"actualState": "On"}}}}
    clients = []
    section = database({}, gets={"/advisors": advisors, "/automaticTuning/current": off}, clients=clients)[0]["Tuning"]
    assert section["table"]["rows"] == [["Create index", "dbo.Orders", "ix_orders on [CustomerId]", "+3.5 MB space",
                                         "Active", "2026-11-30"]]
    shown = facts_of(section)
    assert shown["Azure applies on its own"] == ("fix plan regressions", None)
    assert shown["Suggestions waiting"] == ("1", None)  # Azure applies some: not left waiting on someone
    none_on = {"properties": {"options": {"createIndex": {"actualState": "Off"}}}}
    tuning = database({}, gets={"/advisors": advisors, "/automaticTuning/current": none_on})[0]["Tuning"]
    assert [f for f in tuning["facts"] if f["label"] == "Suggestions waiting"][0] == {
        "label": "Suggestions waiting", "value": "1", "status": WARNING, "setting": True}
    assert facts_of(database({})[0]["Tuning"])["Suggestions waiting"] == ("none", None)


def test_logs_not_sent_say_so_and_read_nothing():
    clients = []
    sections, _ = database({}, diag={"value": []}, clients=clients)
    assert facts_of(sections["Deadlocks, blocking and timeouts"])["Logs"][0].startswith("not sent:")
    assert "Errors" not in sections and clients[0].posted == []


def test_deadlocks_blocking_and_timeouts_from_the_logs():
    rows = [{"what": "deadlocks", "n": 3, "recent": 1, "seen": ago(5)},
            {"what": "deadlock", "seen": ago(5), "xml": DEADLOCK},
            {"what": "deadlock", "seen": ago(9), "xml": '<!DOCTYPE x [<!ENTITY a "b">]><deadlock/>'},
            {"what": "deadlock", "seen": ago(9), "xml": "<!DOCTYPE deadlock>" + DEADLOCK},
            {"what": "block", "mode": "S", "n": 14, "recent": 0, "longest": 76_183_000, "seen": ago(300)},
            {"what": "block", "mode": "X", "n": 1, "recent": 1, "longest": 38_000_000, "seen": ago(30)},
            {"what": "timeout", "n": 50, "recent": 0, "distinct": 2, "seen": ago(400)}]
    section = database({}, log_rows=rows)[0]["Deadlocks, blocking and timeouts"]
    shown = facts_of(section)
    assert shown["Deadlocks"] == ("3 in 24 h, 1 in the last hour", None)  # the Connections metric colours it
    assert shown["Blocking"] == ("15 reports in 24 h, 1 in the last hour; longest 76 s (shared lock)", WARNING)
    assert shown["Timeouts"] == ("50 in 24 h across 2 queries, 0 in the last hour", None)
    one = [{"what": "timeout", "n": 1, "recent": 1, "distinct": 1, "seen": ago(4)}]
    assert facts_of(database({}, log_rows=one)[0]["Deadlocks, blocking and timeouts"])["Timeouts"] == (
        "1 in 24 h across 1 query, 1 in the last hour", WARNING)
    assert section["table"]["rows"] == [["5 min ago", "orders-api, UPDATE, shared lock", "nightly-job, DELETE, exclusive lock",
                                         "read committed, serializable", "dbo.Orders"]]  # the DOCTYPE ones are skipped


def test_errors_colour_only_trouble_now_and_hide_values():
    rows = [{"what": "error", "code": 2627, "sev": 14, "n": 40, "recent": 2, "seen": ago(3),
             "msg": "Violation of PRIMARY KEY constraint 'PK_Users'. The duplicate key value is (ana@example.com)."},
            {"what": "error", "code": 245, "sev": 16, "n": 3, "recent": 0, "seen": ago(90),
             "msg": "Conversion failed when converting the varchar value 'abc123' to data type int."},
            {"what": "error", "code": 9002, "sev": 17, "n": 5, "recent": 5, "seen": ago(1), "msg": "log full"},
            {"what": "error", "code": 1205, "sev": 13, "n": 2, "recent": 0, "seen": ago(200), "msg": "deadlock"}]
    section = database({}, log_rows=rows)[0]["Errors"]
    shown = facts_of(section)
    assert shown == {"Error 9002": ("transaction log full: writes fail: 5 in the last hour, 5 in 24 h", CRITICAL)}
    table = {r[0]: r for r in section["table"]["rows"]}
    assert table["2627"][1] == "Violation of PRIMARY KEY constraint 'PK_Users'. The duplicate key value is (hidden)."
    assert table["245"][1] == "Conversion failed when converting the varchar value (hidden) to data type int."
    assert table["1205"][1] == "chosen to fail in a deadlock" and list(table) == ["2627", "9002", "245", "1205"]
    calm = facts_of(database({}, log_rows=rows[:2])[0]["Errors"])
    assert calm["Errors"] == ("43 in 24 h; none that say the database is in trouble in the last hour", None)


def test_the_logs_query_reads_columns_either_way():
    assert "column_ifexists('error_number_d', real(null)), todouble(a.error_number)" in sql_logs.QUERY
    assert "countif(hour)" in sql_logs.QUERY and f"top {sql_logs.DEADLOCKS_SHOWN} by TimeGenerated" in sql_logs.QUERY


def test_geo_replication_says_when_a_copy_falls_behind():
    links = {"value": [{"properties": {"role": "Primary", "partnerServer": "dr-sql", "partnerDatabase": "orders",
                                       "replicationState": "CATCH_UP"}},
                       {"properties": {"role": "Primary", "partnerServer": "dr2-sql", "replicationState": "SUSPENDED"}}]}
    shown = facts_of(database({}, gets={"/replicationLinks": links})[0]["Geo-replication"])
    assert shown["Primary → dr-sql/orders"] == ("CATCH_UP", HEALTHY) and shown["Primary → dr2-sql"] == ("SUSPENDED", WARNING)


def server(databases, pools=(), groups=(), metrics=None, rules=(), clients=None, audit="Enabled", extra=None, **props):
    row = {"id": SERVER, "name": "shop-sql", "type": "microsoft.sql/servers",
           "properties": {"state": "Ready", "minimalTlsVersion": "1.2", "publicNetworkAccess": "Enabled", **props}}
    gets = {f"/{child}/providers/Microsoft.Insights/metrics": timed_metrics(by_key, ())
            for child, by_key in (metrics or {}).items()}
    gets.update(extra or {})
    gets.update({"/providers/Microsoft.Insights/metrics": {"value": []}, "/databases": {"value": databases},
                 "/elasticPools": {"value": list(pools)}, "/failoverGroups": {"value": list(groups)},
                 "/firewallRules": {"value": list(rules)},
                 "/auditingSettings/default": {"properties": {"state": audit}}})
    return details_tab(row, gets, client_out=clients)


def db(name, tier="GeneralPurpose", status="Online", pool=None):
    return {"id": f"{SERVER}/databases/{name}", "name": name, "sku": {"name": "GP_Gen5", "tier": tier, "capacity": 2},
            "properties": {"status": status, **({"elasticPoolId": f"{SERVER}/elasticPools/{pool}"} if pool else {})}}


def test_server_lists_databases_with_their_busiest_hour_and_names_the_busy_ones():
    metrics = {"databases/orders": {("cpu_percent", "PT1H"): {(): [20, 97]}},
               "databases/legacy": {("dtu_consumption_percent", "PT1H"): {(): [99, 10, 10]}}}
    sections, errors = server([db("master"), db("orders"), db("legacy", tier="Standard"), db("old", status="Disabled")],
                              metrics=metrics)
    shown = facts_of(sections["Databases"])
    assert shown["Databases"] == ("3", None) and shown["Not online"] == ("old (Disabled)", WARNING)
    assert shown["Busy: orders"] == ("CPU 97% at most in the last hour", CRITICAL) and "Busy: legacy" not in shown
    assert [r[0] for r in sections["Databases"]["table"]["rows"]] == ["orders", "legacy", "old"]
    assert sections["Databases"]["table"]["rows"][1][3] == "DTU 99%" and errors == []
    assert "Elastic pools" not in sections and "Failover groups" not in sections


def test_server_reads_the_busiest_hour_for_the_first_databases_only(monkeypatch):
    monkeypatch.setattr(sql_server, "LOAD_READS", 2)

    def past_the_cap(params):
        raise AssertionError("read past LOAD_READS")
    sections, _ = server([db(f"d{i}") for i in range(4)],
                         extra={f"/databases/d{i}/providers/Microsoft.Insights/metrics": past_the_cap for i in (2, 3)})
    assert "Read for the first 2; 2 more aren't." in sections["Databases"]["note"]
    assert len(sections["Databases"]["table"]["rows"]) == 4


def test_server_pools_count_members_and_colour_a_busy_pool():
    pool = {"id": f"{SERVER}/elasticPools/shared", "name": "shared", "sku": {"tier": "Standard", "capacity": 100},
            "properties": {"perDatabaseSettings": {"minCapacity": 0, "maxCapacity": 50}}}
    metrics = {"elasticPools/shared": {("dtu_consumption_percent", "PT1H"): {(): [40, 85]},
                                       ("storage_percent", "PT1H"): {(): [61]}}}
    sections, _ = server([db("a", pool="shared"), db("b", pool="SHARED"), db("c")], pools=[pool], metrics=metrics)
    section = sections["Elastic pools (1)"]
    assert section["table"]["rows"] == [["shared", "Standard, 100 DTUs", "2", "DTU 85%", "61%", "0 to 50 DTUs"]]
    assert facts_of(section)["Pool shared"][1] == WARNING


def test_server_sign_in_tls_firewall_and_failover_groups_in_words():
    group = {"name": "fog", "properties": {"replicationRole": "Primary", "replicationState": "CATCH_UP",
                                           "partnerServers": [{"id": f"{SERVER}-dr", "replicationRole": "Secondary"}],
                                           "readWriteEndpoint": {"failoverPolicy": "Automatic",
                                                                 "failoverWithDataLossGracePeriodMinutes": 60},
                                           "databases": ["a", "b"]}}
    rules = [{"properties": {"startIpAddress": "0.0.0.0", "endIpAddress": "0.0.0.0"}}]
    sections, _ = server([], groups=[group], rules=rules, minimalTlsVersion="1.0",
                         administrators={"login": "dba-team", "principalType": "Group", "azureADOnlyAuthentication": True})
    shown = facts_of(sections["Server"])
    assert shown["Entra admin"] == ("dba-team (group)", None)
    assert shown["Sign-in"][0].startswith("only Entra ID") and shown["Minimum TLS"] == ("1.0", WARNING)
    assert shown["Firewall rules"] == ("1; one lets any Azure service in, any customer's included", None)
    assert shown["Auditing"] == ("on", None)
    assert facts_of(sections["Failover groups"])["fog"] == (
        "this server is primary; partner shop-sql-dr (secondary); failover automatic after 60 min; 2 databases; CATCH_UP", None)
    plain = facts_of(server([], minimalTlsVersion=None, audit="Disabled")[0]["Server"])
    assert plain["Auditing"] == ("off", None)
    assert plain["Entra admin"][0].startswith("none") and plain["Minimum TLS"][1] == WARNING
