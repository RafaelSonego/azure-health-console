"""A storage account's Details: requests per service, who was refused and why, the secondary region, what it holds,
what could be recovered, lifecycle rules."""
from datetime import datetime, timedelta, timezone

import pytest

from healthconsole.core import graph
from healthconsole.core.arm import AccessDenied
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import FakeClient, details_tab, facts_of, metric_answer, rid, timed_metrics

ACCOUNT = rid("data", "Microsoft.Storage/storageAccounts", "shopst")
BLOB = {"deleteRetentionPolicy": {"enabled": True, "days": 14}, "containerDeleteRetentionPolicy": {"enabled": False},
        "isVersioningEnabled": True, "restorePolicy": {"enabled": True, "days": 7}}
TIDY = {"baseBlob": {"tierToCool": {"daysAfterModificationGreaterThan": 7.0},
                     "delete": {"daysAfterModificationGreaterThan": 30.0},
                     "enableAutoTierToHotFromCool": True},  # a flag, not a step: left out
        "snapshot": {"delete": {"daysAfterCreationGreaterThan": 90}}}
RULES = [{"name": "tidy", "enabled": True, "definition": {"filters": {"prefixMatch": ["logs/", "temp/"]}, "actions": TIDY}},
         {"name": "old", "enabled": False,
          "definition": {"actions": {"version": {"delete": {"daysAfterCreationGreaterThan": 365}}}}}]


OID = "5b1e0c2d-3f4a-4b5c-8d6e-7f8a9b0c1d2e"
GIB = 1024 ** 3
SPLIT = {("Transactions", "PT5M"): ("ApiName", "ResponseType"), ("Transactions", "PT1H"): ("ResponseType",)}
BUSY_QUEUE = {("Transactions", "PT5M"): {("GetQueueMetadata", "AuthorizationError"): [3] * 268 + [0] * 12 + [5]},
              ("Transactions", "PT1H"): {("Success",): [100] * 24, ("success",): [10]}}
QUIET_BLOB = {("Transactions", "PT5M"): {("GetBlobProperties", "ClientOtherError"): [400, 600],
                                         ("PutBlob", "ServerOtherError"): [2] + [0] * 20},
              ("Transactions", "PT1H"): {("Success",): [1000] * 24}}


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def logs(rows):
    columns = ["service", "status", "auth", "oid", "upn", "ip", "op", "hits", "newest"]
    return {"tables": [{"columns": [{"name": c} for c in columns], "rows": [[r.get(c) for c in columns] for r in rows]}]}


def tab(sku="Standard_GRS", availability=(100, 99.2, 100), services=None, geo=None, blob=BLOB, file=None, rules=RULES,
        refuse=(), log_rows=(), containers=(), shares=(), usage=None, queues=(), waiting=(), public=True, clients=None,
        logs_sent=("blob",)):
    """The Details of one account; `services` {service: timed_metrics' by_key}, `usage` {share: bytes used},
    `refuse`: path markers whose read answers 403, `logs_sent`: the services whose settings send StorageRead."""
    row = {"id": ACCOUNT, "name": "shopst", "type": "microsoft.storage/storageaccounts", "kind": "StorageV2",
           "sku": {"name": sku}, "properties": {"statusOfPrimary": "available", "secondaryLocation": "canadaeast",
                                                "allowBlobPublicAccess": public}}
    services = {"blob": QUIET_BLOB} if services is None else services
    sent = {"value": [{"properties": {"workspaceId": "/w", "logs": [{"category": "StorageRead", "enabled": True}]}}]}
    gets = {f"/{s}Services/default/providers/microsoft.insights/diagnosticSettings": sent if s in logs_sent else {"value": []}
            for s in ("blob", "file", "queue", "table")}
    gets |= {f"/{s}Services/default/providers/": timed_metrics({**by_key, ("QueueMessageCount", "PT1H"): {
        "": list(waiting)}} if s == "queue" else by_key, SPLIT) for s, by_key in services.items()}
    if "queue" not in services and waiting:
        gets["/queueServices/default/providers/"] = timed_metrics({("QueueMessageCount", "PT1H"): {"": list(waiting)}})
    gets.update({f"/shares/{name}": {"properties": {"shareUsageBytes": used}} for name, used in (usage or {}).items()})
    gets.update({
        "/providers/Microsoft.Insights/metrics": metric_answer({"Availability": {"": list(availability)}}
                                                               if availability else {}),
        "/blobServices/default/containers": {"value": list(containers)},
        "/fileServices/default/shares": {"value": list(shares)},
        "/queueServices/default/queues": {"value": [{"name": q} for q in queues]},
        "/blobServices/default": {"properties": blob} if blob else None,
        "/fileServices/default": {"properties": file} if file else None,
        "/managementPolicies/default": {"properties": {"policy": {"rules": rules}}} if rules else None,
        ACCOUNT: {"properties": {"geoReplicationStats": geo}} if geo else {"properties": {}}})
    answer = log_rows if callable(log_rows) else logs(log_rows)
    return details_tab(row, gets, refuse, posts={"/providers/microsoft.insights/logs": answer},
                       client_out=clients)


def test_requests_are_split_by_service_and_coloured_only_while_still_happening():
    clients = []
    sections, errors = tab(services={"blob": QUIET_BLOB, "queue": BUSY_QUEUE}, clients=clients)
    requests = sections["Requests"]
    assert [f["label"] for f in requests["facts"]] == [  # coloured first, then by count
        "Availability, lowest in the last hour", "Queue: AuthorizationError", "Blob: ClientOtherError",
        "Blob: ServerOtherError", "Answered in 24 h"]
    shown = facts_of(requests)
    assert shown["Availability, lowest in the last hour"] == ("99.2%", WARNING)
    queue = shown["Queue: AuthorizationError"]
    assert queue[1] == WARNING and queue[0].startswith("809 in 24 h, 5 in the last hour: callers were signed in")
    assert queue[0].endswith(". GetQueueMetadata 809")
    assert shown["Blob: ServerOtherError"] == ("2 in 24 h, 0 in the last hour: Azure failed the request. PutBlob 2", None)
    assert shown["Blob: ClientOtherError"][1] is None
    assert shown["Answered in 24 h"] == ("Blob 24,000, Queue 2,410", None)  # Azure's "success" counted with "Success"
    asked = [p for p, _, _ in clients[0].posted]
    assert len(asked) == 1 and asked[0].endswith(f"{ACCOUNT}/providers/microsoft.insights/logs")
    assert errors == []


def test_a_quiet_account_is_green_and_reads_no_logs():
    clients = []
    quiet = {"blob": {("Transactions", "PT5M"): {("GetBlobProperties", "ClientOtherError"): [4]},
                      ("Transactions", "PT1H"): {("Success",): [10]}}}
    sections, _ = tab(services=quiet, clients=clients)
    shown = facts_of(sections["Requests"])
    assert shown["Requests"] == ("nothing refused, throttled or failing in 24 h", HEALTHY)
    assert "Who was refused or failed" not in sections and clients[0].posted == []
    nothing = facts_of(tab(services={}, availability=())[0]["Requests"])
    assert nothing["Availability, lowest in the last hour"] == ("no requests", None)
    assert nothing["Answered in 24 h"] == ("nothing", None)


def test_a_result_azure_adds_later_shows_uncoloured():
    later = {"blob": {("Transactions", "PT5M"): {("PutBlob", "NewAzureResult"): [2]}}}
    shown = facts_of(tab(services=later)[0]["Requests"])
    assert shown["Blob: NewAzureResult"] == ("2 in 24 h, 2 in the last hour. PutBlob 2", None)
    assert "Who was refused or failed" not in tab(services=later)[0]


def test_who_was_refused_names_the_caller_and_says_azures_reason_in_words(monkeypatch):
    monkeypatch.setattr(FakeClient, "token_provider", object(), raising=False)
    monkeypatch.setattr(graph, "directory_object", lambda provider, oid: {"type": "servicePrincipal", "name": "orders-api"})
    rows = [{"service": "StorageQueueLogs", "status": "AuthorizationFailure", "auth": "AccountKey", "ip": "10.1.2.3",
             "op": "GetQueueMetadata", "hits": 5747, "newest": ago(4)},
            {"service": "StorageBlobLogs", "status": "AuthorizationPermissionMismatch", "auth": "OAuth", "oid": OID,
             "ip": "10.9.9.9", "op": "GetBlobProperties", "hits": 12, "newest": ago(90)},
            {"service": "StorageBlobLogs", "status": "AuthorizationError", "auth": "OAuth", "oid": OID,
             "upn": "ana@contoso.example", "op": "CreatePathDir", "hits": 3, "newest": ago(30)},
            {"service": "StorageBlobLogs", "status": "AuthorizationFailure", "auth": "SAS", "ip": "20.1.1.1",
             "op": "PutBlob", "hits": 2, "newest": ago(10)},
            {"service": "StorageTableLogs", "status": "KeyBasedAuthenticationNotPermitted", "auth": "AccountKey",
             "op": "QueryEntities", "hits": 1, "newest": ago(10)},
            {"service": "StorageBlobLogs", "status": "IpAuthorizationError", "auth": "Anonymous", "ip": "8.8.8.8",
             "op": "GetBlob", "hits": 1, "newest": ago(10)},
            {"service": "StorageBlobLogs", "status": "SomethingNew", "auth": "OAuth", "op": "GetBlob", "hits": 1},
            {"service": "StorageBlobLogs", "status": "ServerOtherError", "auth": "OAuth", "op": "PutBlob", "hits": 1}]
    refused = tab(services={"queue": BUSY_QUEUE}, log_rows=rows)[0]["Who was refused or failed"]
    assert refused["table"]["columns"] == ["Who", "Service", "Asked to", "Why", "Times", "Last"]
    got = refused["table"]["rows"]
    assert got[0] == ["someone with the account key from 10.1.2.3", "Queue", "get queue metadata",
                      "blocked by the account's firewall or private-only access: 10.1.2.3 isn't allowed", "5,747",
                      "4 min ago"]
    assert got[1][0] == "orders-api (app)" and got[1][3].startswith("signed in, but no role on the account allows this")
    assert got[2][0] == "ana@contoso.example" and "folder permission (ACL)" in got[2][3]
    assert got[3][0] == "someone with a SAS link from 20.1.1.1" and got[3][3] == "the account's firewall, or the SAS doesn't allow this"
    assert got[4][0] == "someone with the account key" and "shared key access off" in got[4][3]
    assert got[5][0] == "anonymous (no sign-in) from 8.8.8.8" and got[5][3].startswith("8.8.8.8 isn't allowed")
    assert got[6][0] == "someone signed in (Azure logged no name)"
    assert got[6][3] == "SomethingNew" and got[7][3] == "Azure failed the request"  # Azure's result name, in words


def test_who_was_refused_says_when_the_logs_are_missing_or_unreadable():
    unsent = tab(services={"queue": BUSY_QUEUE}, logs_sent=())[0]["Who was refused or failed"]
    assert facts_of(unsent)["Logs"][0].startswith("not sent: none of its blob, file, queue or table services")
    empty = tab(services={"queue": BUSY_QUEUE}, logs_sent=("file",))[0]["Who was refused or failed"]
    assert facts_of(empty)["Logs"][0].startswith("no refused or failed requests in them")  # one service is enough
    def refused(body):
        raise AccessDenied("logs: needs Log Analytics Reader")
    gone = tab(services={"queue": BUSY_QUEUE}, log_rows=refused)
    assert facts_of(gone[0]["Who was refused or failed"])["Logs"][0].startswith("not readable within 10 s")


def test_containers_say_who_can_read_them_without_a_key_only_when_the_account_allows_it():
    containers = [{"name": "web", "properties": {"publicAccess": "Container", "lastModifiedTime": ago(60)}},
                  {"name": "data", "properties": {"publicAccess": "None", "hasLegalHold": True,
                                                  "hasImmutabilityPolicy": True}},
                  {"name": "logos", "properties": {"publicAccess": "Blob"}}]
    section = tab(containers=containers)[0]["Containers (3)"]
    assert section["facts"][0]["label"] == "Anyone on the internet can read"
    assert (section["facts"][0]["value"], section["facts"][0]["status"], section["facts"][0]["setting"]) == (
        "web, logos", WARNING, True)
    rows = section["table"]["rows"]
    assert rows[0][:3] == ["web", "yes: blobs, and the list of them", "no"] and rows[0][3] == ago(60)[:10]
    assert rows[1][1:3] == ["no", "legal hold, immutability policy"] and rows[2][1] == "yes: blobs, by their address"
    closed = tab(containers=containers, public=False)[0]["Containers (3)"]
    assert closed["facts"] == [] and closed["table"]["rows"][0][1] == "no (the account turns anonymous access off)"
    assert not [t for t in tab()[0] if t.startswith(("Containers", "File shares", "Queues"))]  # nothing held, nothing said


@pytest.mark.parametrize("used,status", [(79 * GIB, None), (80 * GIB, WARNING), (100 * GIB, CRITICAL)])
def test_a_share_is_yellow_from_80_percent_of_its_quota_and_red_when_full(used, status):
    shares = [{"id": f"{ACCOUNT}/fileServices/default/shares/docs", "name": "docs",
               "properties": {"shareQuota": 100, "accessTier": "Hot", "enabledProtocols": "SMB"}}]
    section = tab(shares=shares, usage={"docs": used})[0]["File shares (1)"]
    shown = facts_of(section)
    if status:
        assert shown["docs"] == (f"{used / GIB:.1f} GiB of 100 GiB ({used / GIB:.0f}%): writes fail when it's full", status)
    else:
        assert shown == {"Space": ("every share read has room (under 80% of its quota)", HEALTHY)}
    assert section["table"]["rows"][0] == ["docs", f"{used / GIB:,.1f} GiB", "100 GiB", f"{used / GIB:.0f}%", "Hot", "SMB"]


def test_queue_messages_are_yellow_only_when_the_count_grew_all_day():
    growing = facts_of(tab(queues=["orders"], waiting=list(range(10, 34)))[0]["Queues (1)"])
    assert growing["Messages waiting (all queues)"] == (
        "33 now, 10 a day ago, at most 33: the count only grew all day, so nothing seems to read them", WARNING)
    draining = tab(queues=["orders"], waiting=[10] * 12 + [40, 20] + [30] * 10)[0]["Queues (1)"]
    assert facts_of(draining)["Messages waiting (all queues)"] == ("30 now, 10 a day ago, at most 40", None)  # read once
    assert draining["table"]["rows"] == [["orders"]]


def test_the_secondary_is_yellow_when_it_is_further_behind_than_azures_15_minutes_or_not_copying():
    fresh = facts_of(tab(geo={"status": "Live", "lastSyncTime": ago(3), "canFailover": True})[0]["Secondary region"])
    assert fresh["Region"] == ("canadaeast", None) and fresh["Copying"] == ("Live", HEALTHY)
    assert fresh["Up to date as of"] == ("3 min ago", HEALTHY) and fresh["Can fail over"] == ("yes", None)
    behind = facts_of(tab(geo={"status": "Live", "lastSyncTime": ago(40), "canFailover": True})[0]["Secondary region"])
    assert behind["Up to date as of"] == ("40 min ago", WARNING)
    starting = facts_of(tab(geo={"status": "Bootstrap", "canFailover": False})[0]["Secondary region"])
    assert starting["Copying"] == ("Bootstrap", WARNING) and starting["Up to date as of"] == ("unknown", WARNING)
    assert starting["Can fail over"] == ("no", None)
    assert "Secondary region" not in tab(sku="Standard_LRS")[0]  # no geo copy: nothing to say


def test_recovery_says_in_words_what_a_delete_or_overwrite_would_cost():
    shown = facts_of(tab(file={"shareDeleteRetentionPolicy": {"enabled": False}})[0]["Could deleted data be recovered?"])
    assert shown == {"Blob soft delete": ("on: deleted blobs kept 14 days", None),
                     "Container soft delete": ("off: a deleted container is gone for good", None),
                     "Versioning": ("on: an overwritten blob keeps its old version", None),
                     "Point-in-time restore": ("on: up to 7 days back", None),
                     "File share soft delete": ("off: a deleted share is gone for good", None)}
    assert facts_of(tab(blob=None)[0]["Could deleted data be recovered?"]) == {"Recovery settings": ("not readable", None)}


def test_lifecycle_rules_say_what_azure_deletes_or_moves_by_itself():
    rules = facts_of(tab()[0]["Lifecycle rules (2)"])
    assert rules["tidy"][0] == ("logs/, temp/: move to Cool blobs 7 days after their last change; delete blobs 30 days "
                                "after their last change; delete snapshots 90 days after they're made")
    assert rules["old (off)"][0] == "every container: delete old versions 365 days after they're made"
    assert facts_of(tab(rules=[])[0]["Lifecycle rules (0)"])["Rules"][0].startswith("none")


def test_a_refused_read_is_named_and_the_rest_still_shows():
    sections, errors = tab(refuse=("/blobServices/default",))
    assert errors and all("Required: Reader" in e for e in errors)  # each named, with the role it needs
    assert facts_of(sections["Could deleted data be recovered?"]) == {"Recovery settings": ("not readable", None)}
    assert "Requests" in sections and "Lifecycle rules (2)" in sections
