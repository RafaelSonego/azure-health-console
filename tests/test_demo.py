"""The demo's fake Azure answers the console's own reads through the real ArmClient: a console query it can no longer
answer fails here, not first in front of someone opening the demo."""
import json

import pytest

from demo import apps, costs, fake_azure, kql, network, scenario
from healthconsole.core import cost, inventory
from healthconsole.core.arm import ArmClient
from healthconsole.core.explore import aks, details, vmss


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(fake_azure, "STATE", tmp_path)
    monkeypatch.setattr(fake_azure, "UNKNOWN_LOG", tmp_path / "unknown-calls.log")
    return ArmClient(fake_azure.FakeTokenProvider(), session=fake_azure.FakeAzureSession())


def unknown(tmp_path):
    log = tmp_path / "unknown-calls.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_identity_is_the_demo_user(client):
    assert client.identity.name == scenario.USER_NAME
    assert client.identity.tenant_id == scenario.TENANT_ID


def test_browse_lists_the_demo_resource_group(client, tmp_path):
    listed = inventory.list_resources(client, [(scenario.SUBSCRIPTION_ID, scenario.RG)])
    names = {r["name"] for r in listed["resources"]}
    assert {"demo-shop-aks", "demo-shop-logs", "demo-shop-vnet", "demoshopacr", "demo-shop-kv"} <= names
    assert unknown(tmp_path) == []


def test_pools_and_node_vms_match_the_kind_cluster(client, tmp_path):
    pools = aks.pool_profiles(client, scenario.CLUSTER_ID)
    assert set(pools) == set(scenario.POOLS) | {scenario.KIND_POOL}  # the kind worker's pool too
    assert pools["web"] == {"autoscale": True, "min": 5, "max": 22, "count": 10, "vm_size": "Standard_D32ds_v5",
                            "mode": "User", "stopped": False}
    _sets, listed, plain = aks._node_inventory(client, scenario.CLUSTER_ID)
    assert {vmss.computer_name_of(vm) for vm in [*sum(listed.values(), []), *plain]} - {""} == {name for _pool, name in scenario.node_names()} | {scenario.KIND_NODE}
    assert unknown(tmp_path) == []


def test_one_node_is_on_a_degraded_host_with_a_redeploy_date_ahead(client):
    found = aks.host_events(client, scenario.CLUSTER_ID)
    assert found["available"] and found["read"] == 40 and found["failed"] == 0
    here = {n: e for n, e in found["nodes"].items() if not e["gone"]}
    entry, was = sorted(here.values(), key=lambda e: e["recovered"])
    assert was["recovered"] and was["health"] == "Available" and entry["health"] == "Available" and not entry["recovered"]  # its date is ahead
    (event,) = entry["events"]
    assert event["title"] == "Degraded performance detected" and event["count"] == 4
    assert event["deadline"] and not event["deadline_passed"]
    (gone,) = [e for e in found["nodes"].values() if e["gone"]]  # a node its pool already replaced
    assert [e["title"] for e in gone["events"]][0] == "Redeploying due to host failure"


def test_the_degraded_nodes_scale_set_shows_its_health_day_by_day(client):
    node = [v for vs in scenario.NODE_INSTANCES.values() for v in vs][scenario.DEGRADED_NODE_INDEX]
    out = vmss.health(client, node["id"].rsplit("/virtualMachines/", 1)[0])
    assert out["errors"] == [] and all(r["power"] == "running" and r["health"] == "Available" for r in out["instances"])
    assert len(out["gone"]) == 1 and out["gone"][0]["azure"][0]["title"] == "Redeploying due to host failure"
    assert any(d["worst"] == "critical" for d in out["history"])


def test_an_unknown_request_is_logged_and_answered_empty(client, tmp_path):
    assert client.get(f"{scenario.SUB}/providers/Microsoft.Web/sites", "2024-04-01") == {"value": []}
    assert client.query("Resources | join kind=inner (Resources) on id") == []
    logged = unknown(tmp_path)
    assert [entry["method"] for entry in logged] == ["GET", "POST"]
    assert logged[1]["kql"] == "Resources | join kind=inner (Resources) on id"


def test_kql_where_extend_project_and_mv_expand():
    rows = [{"name": "a", "type": "X/Y", "properties": {"subnets": [{"name": "s1"}, {"name": "s2"}], "n": "3"}},
            {"name": "b", "type": "x/z", "properties": {"subnets": [], "n": None}}]
    stages = kql.split_pipes("Resources | where type =~ 'x/y' or tolower(name) in (dynamic(['b']))"
                             " | extend n = toint(properties.n) | mv-expand s = properties.subnets"
                             " | project name, subnet = tostring(s.name), n, label = strcat(name, '/', coalesce(s.name, '-'))")[1:]
    assert kql.run(rows, stages) == [{"name": "a", "subnet": "s1", "n": 3, "label": "a/s1"},
                                     {"name": "a", "subnet": "s2", "n": 3, "label": "a/s2"}]
    assert kql.run(rows[:1], ["project last = split(type, '/')[-1], dash = '-'"]) == [{"last": "Y", "dash": "-"}]
    with pytest.raises(kql.Unsupported):
        kql.run(rows, ["join kind=inner (Resources) on id"])
    assert kql.run(rows, ["mv-expand s = properties.subnets", "summarize subnets = count(), named = make_set_if(s.name, s.name != 's2') by name"]) \
        == [{"name": "a", "subnets": 2, "named": ["s1"]}]  # b has no subnet: mv-expand drops it, as Azure's does


def test_triage_has_a_fired_alert_and_a_failed_deployment_to_show(client, tmp_path):
    from healthconsole.core import triage
    options = {"critical_max_severity": 1, "warning_max_severity": 2, "alert_hours": 24}
    alert, vault = sorted(triage._alerts(client, [scenario.SUBSCRIPTION_ID], "", options), key=lambda a: a["id"] != scenario.CLUSTER_ID)
    assert alert["id"] == scenario.CLUSTER_ID and alert["status"] == "critical" and alert["names"] == ["Pods restarting in shop-demo"]
    assert vault["name"] == "demo-shop-rsv" and vault["status"] == "critical"
    (failed, revision), note = triage._failed(client, [scenario.SUBSCRIPTION_ID], "", options)
    assert failed["name"] == "demo-shop-ingress-ip" and failed["detail"] == "provisioningState Failed" and note is None
    assert revision["name"] == "demo-shop-api" and revision["status"] == "warning"  # an older revision still serves
    assert revision["detail"].startswith("latest revision demo-shop-api--v8 failed to deploy: The TargetPort 8080")
    (site,) = triage._site_certificates(client, [scenario.SUBSCRIPTION_ID], "", options)
    assert site["name"] == "demo-shop-checkout" and site["status"] == "warning"
    assert site["detail"] == "1 domain with a certificate expired or expiring"
    assert site["lines"][0]["text"].startswith("shop.contoso.example: certificate for shop.contoso.example, expires ")
    (logs,) = triage._workspace_cap(client, [scenario.SUBSCRIPTION_ID], "", options)
    assert (logs["name"], logs["status"], logs["detail"]) == ("demo-shop-logs", "warning", "close to its daily cap")
    assert unknown(tmp_path) == []


def test_kql_times_compare_as_text():
    rows = [{"at": "2026-01-01T00:00:00Z"}, {"at": kql._iso(kql.datetime.now(kql.timezone.utc))}]
    assert kql.run(rows, ["where todatetime(at) > ago(1d)", "extend sev = toint(substring('Sev2', 3))"]) == [{**rows[1], "sev": 2}]


def test_the_link_check_crawls_each_demo_resource_once_and_one_node_scale_set():
    from demo import linkcheck, scenario
    pages, ids = linkcheck.browse_routes()
    assert pages == [f"#/resource-group?rg={scenario.SUBSCRIPTION_ID}/{scenario.RG}", f"#/subscription?id={scenario.SUBSCRIPTION_ID}"]
    assert scenario.CLUSTER_ID in ids and len(ids) == len(set(ids))
    assert sum("virtualmachinescalesets" in i.lower() for i in ids) == 1  # every pool's set has the same tabs


def network_of(client, resource_id):
    from healthconsole.core.explore import network_path
    return network_path.network_path(client, resource_id, port_settings={  # as demo/run.py: the kind cluster or nothing
        "risky": [22], "aks": {"kubeconfig_paths": [], "fetch_credentials": False}})


def section(out, kind):
    return next(s for s in out["sections"] if s["kind"] == kind)


def statuses(rows):
    return {r["cells"][0]: r["status"] for r in rows}


def test_the_storage_accounts_network_tab_shows_its_stale_record_unlinked_zone_and_nsg_change(client, tmp_path):
    out = network_of(client, network.STORAGE_ID)
    names = {n["fqdn"]: n for n in out["endpoints"][0]["names"]}
    assert names["demoshopst.blob.core.windows.net"]["status"] == "critical"  # the zone answers the old 10.40.8.9
    assert names["demoshopst.file.core.windows.net"]["status"] == "healthy"
    assert names["demoshopst.queue.core.windows.net"]["status"] == "info"  # no zone: the company's own DNS answers it
    zones = {z["name"]: z for z in out["zones"]}
    assert zones["privatelink.file.core.windows.net"]["status"] == "critical"  # linked to no network
    subnet = out["subnets"][0]
    assert section(subnet, "nsg")["title"] == "Inbound rules · demo-endpoints-nsg"
    assert statuses(section(subnet, "peerings")["rows"]) == {"to-hub": "warning"}
    assert statuses(section(subnet, "routes")["rows"]) == {"default": None, "old-nva": "warning"}  # 10.0.0.4 is the hub firewall
    assert out["changes"][0]["on"] == "demo-endpoints-nsg"
    assert [r["value"] for r in out["firewall"]["rules"]] == ["203.0.113.50"]
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_storage_accounts_details_show_refusals_who_a_full_share_a_lagging_secondary_and_no_blob_soft_delete(
        client, tmp_path, monkeypatch):
    from demo import run
    from healthconsole.core import graph
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    out = details.details(client, network.STORAGE_ID)
    by_title = {s["title"]: s for s in out["sections"]}
    shown = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    requests = shown["Requests"]
    assert requests["Availability, lowest in the last hour"] == ("97.4%", "warning")
    assert requests["Queue: AuthorizationError"][1] == "warning"  # refused in the last hour
    assert requests["Blob: ServerBusyError"][1] is None  # earlier in the day: counted, not coloured
    assert requests["Answered in 24 h"][0] == "Blob 18,240, File 1,008, Queue 7,440, Table 432"
    who = by_title["Who was refused or failed"]["table"]["rows"]
    assert who[0][0] == "demo-shop-jobs (app)" and who[0][3].startswith("blocked by the account's firewall")
    assert shown["File shares (2)"]["exports"] == ("86.0 GiB of 100 GiB (86%): writes fail when it's full", "warning")
    assert shown["Queues (2)"]["Messages waiting (all queues)"][1] == "warning"
    assert by_title["Containers (3)"]["table"]["rows"][1][1] == "no (the account turns anonymous access off)"
    assert shown["Secondary region"]["Up to date as of"] == ("25 min ago", "warning")
    assert shown["Could deleted data be recovered?"]["Blob soft delete"][0].startswith("off")
    assert shown["Lifecycle rules (1)"]["expire-logs"][0].startswith("logs/: move to Cool blobs 7 days")
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_redis_caches_details_show_it_nearly_full_refusing_writes_and_a_failover(client, tmp_path):
    out = details.details(client, network.CACHE_ID)
    shown = {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}
    assert shown["Load, last hour"]["Memory used, highest"] == ("87%", "warning")
    assert shown["Load, last hour"]["Connected clients, highest"] == ("241 of 1000 (24%)", "healthy")
    assert shown["Load, last hour"]["Failover"][1] == "warning"
    assert shown["Cache"]["Eviction policy"] == ("noeviction: when full, writes fail: nothing is removed", "warning")
    assert shown["Patch schedule"]["Schedule"][1] == "warning"
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_checkout_apps_details_show_a_certificate_due_a_failed_deploy_and_an_instance_failing(client, tmp_path):
    out = details.details(client, apps.CHECKOUT_ID)
    shown = {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}
    assert shown["Custom domains (1)"]["shop.contoso.example"][1] == "warning"
    assert "in 12 days" in shown["Custom domains (1)"]["shop.contoso.example"][0]
    assert list(shown["Last deployments"].values())[0] == ("failed, by GitHub", "warning")
    assert shown["App"]["Health check, last hour"] == ("1 of 3 instances failed checks, lowest 0% (web2)", "critical")
    web = details.details(client, apps.WEB_ID)
    runtime = next(f for s in web["sections"] for f in s.get("facts") or [] if f["label"] == "Runtime")
    assert runtime["status"] == "critical" and "end of life on 2023-09-11" in runtime["value"]
    assert shown["App"]["Instances now"] == ("3 (zones 1, 2, 3)", None)
    jobs = details.details(client, network.JOBS_ID)
    seen = {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in jobs["sections"]}
    assert seen["Functions host"]["Host state"][1] == "critical" and "Key based authentication" in seen["Functions host"]["Host state"][0]
    assert seen["Functions host"]["Extension bundle"][1] == "warning"
    assert seen["Functions (9)"]["Durable Functions"] == ("3 activities, 1 orchestrator", None)
    assert seen["Functions (9)"]["cleanup-carts"] == ("disabled (timer: every 15 minutes)", "warning")
    assert out["errors"] == jobs["errors"] == [] and unknown(tmp_path) == []


def test_the_event_hubs_namespace_shows_unread_orders_throttled_telemetry_and_its_failover(client, tmp_path):
    from demo import event_hubs
    out = details.details(client, event_hubs.HUB_ID)
    shown = {s["title"]: s for s in out["sections"]}
    needs = {f["label"]: (f["value"], f["status"]) for f in shown["Needs attention"]["facts"]}
    assert set(needs) == {"order-events", "telemetry"}  # the archive is read by Capture; clicks throttle under 1%
    assert needs["order-events"][0].startswith("11,520 events in the last 24 h, none read")
    assert needs["telemetry"][0].startswith("150 of 4,800 requests throttled")
    load = {f["label"]: (f["value"], f["status"]) for f in shown["Load, last hour"]["facts"]}
    assert load["Throughput units"] == ("2 (auto-inflate up to 10)", None)
    assert load["Data in, busiest minute"] == ("62.0 MB a minute, 52% of what 2 throughput units take", "healthy")
    rows = {r[0]: r for r in shown["Event hubs (4)"]["table"]["rows"]}
    assert rows["clickstream"][9] == "$Default, analytics, search-indexer" and rows["telemetry"][3].startswith("compacted")
    assert shown["Failover"]["facts"][0]["value"] == "primary, paired with demo-shop-hub-dr"
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_key_vault_says_who_was_refused_and_why_and_lists_its_ignored_access_policies(client, tmp_path, monkeypatch):
    from demo import run, vault
    from healthconsole.core import graph
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    graph.forget()
    out = details.details(client, vault.KV_ID)
    shown = {s["title"]: s for s in out["sections"]}
    requests = {f["label"]: (f["value"], f["status"]) for f in shown["Requests"]["facts"]}
    assert requests["Refused (403)"] == ("32 in 24 h, 7 in the last hour: read a secret 32", "warning")
    assert requests["Not found (404)"] == ("2 in 24 h, 0 in the last hour: read a secret 2", None)  # portal's left out
    rows = shown["Who was refused or not found"]["table"]["rows"]
    assert rows[0][:4] == ["demo-shop-aks-identity (managed identity)", "read a secret", "secret payments-api-key",
                           "blocked by the vault's firewall: 20.48.12.7 isn't allowed"]
    assert rows[1][0] == "shop-deploy-pipeline (app)" and rows[1][3] == "no role on the vault allows this"
    assert rows[2][0] == "dev@contoso.example" and rows[2][3] == "doesn't exist"
    vault_facts = {f["label"]: f["value"] for f in shown["Vault"]["facts"]}
    assert vault_facts["Access policies"] == "2 set, ignored: the vault uses Azure RBAC"
    policies = shown["Access policies (2)"]["table"]["rows"]
    assert [r[0] for r in policies] == ["demo-shop-jobs (app)", f"deleted ({vault.GONE})"]  # both read secrets
    assert out["errors"] == [] and unknown(tmp_path) == []
    graph.forget()


def test_every_demo_network_story_shows_and_the_fake_azure_answers_every_read(client, tmp_path):
    facts = lambda out: {f["label"]: f["status"] for f in out["facts"]}  # noqa: E731
    aks_out = network_of(client, scenario.CLUSTER_ID)
    assert facts(aks_out)["Default route · aks-nodes"] == "warning"  # outbound via the LB, 0.0.0.0/0 to the firewall
    nsgs = [(s["title"], [r["cells"][1] for r in s["rows"]]) for s in aks_out["subnets"][0]["sections"] if s["kind"] == "nsg"]
    assert nsgs == [("Inbound rules · demo-aks-nodes-nsg", ["allow-web-in", "allow-mesh-in", "allow-nodeports-in",
                                                            "allow-agents-in", "allow-vendor-ssh-in", "deny-ssh-in"]),
                    ("Outbound rules · demo-aks-nodes-nsg", ["allow-azure-out", "deny-smtp-out"])]
    inbound = statuses([{**r, "cells": r["cells"][1:]} for r in aks_out["subnets"][0]["sections"][0]["rows"]])
    assert inbound["allow-vendor-ssh-in"] == "warning" and inbound["allow-web-in"] is None  # SSH from the internet
    ports = section(aks_out["subnets"][0], "ports")
    assert {r["cells"][0]: r["cells"][1] for r in ports["rows"]}["30000-32767"] == "Kubernetes NodePorts"
    assert statuses(ports["rows"])["10255"] == "warning" and ports["note"].startswith("Couldn't ask demo-shop-aks")
    assert section(network_of(client, scenario.NODE_SETS[0]["id"]), "vmss-ips")["rows"][0]["cells"] == ["0", "10.40.0.4"]
    node_set = network_of(client, scenario._degraded()[1])
    probe = statuses(section(node_set, "lb-health")["rows"])
    assert list(probe.values()).count("critical") == 1 and len(probe) == len(section(node_set, "vmss-ips")["rows"])
    web = network_of(client, scenario.rid(scenario.RG, "Microsoft.Web/sites", "demo-shop-web"))
    assert facts(web)["Outbound internet traffic"] == "warning"
    vnet = network_of(client, network.VNET_ID)
    assert statuses(section(vnet, "vnet-subnets")["rows"])["aks-nodes"] == "healthy"
    assert [r["cells"][0] for r in section(vnet, "vnet-zones")["rows"]] == ["privatelink.blob.core.windows.net"]
    zone = network_of(client, network.ZONES["blob"])
    assert statuses(section(zone, "dns-records")["rows"]) == {"demoshopst.privatelink.blob.core.windows.net": "critical"}
    nat = network_of(client, network.NAT_ID)
    assert facts(nat)["Failed connections, last 30 minutes"] == "critical"
    assert facts(network_of(client, network.FIREWALL_ID))["SNAT ports in use, peak"] == "warning"
    assert statuses(section(network_of(client, network.VPN_ID), "connections")["rows"]) == {"to-office": "critical"}
    tm = network_of(client, scenario.rid(scenario.RG, "Microsoft.Network/trafficManagerProfiles", "demo-shop-tm"))
    assert statuses(section(tm, "tm-endpoints")["rows"]) == {"canada-central": "healthy", "canada-east": "critical"}
    lb = network_of(client, network.LB_ID)
    assert section(lb, "lb-rules")["rows"][0]["cells"][1] == "20.48.1.10:80"
    pip = network_of(client, scenario.rid(scenario.RG, "Microsoft.Network/publicIPAddresses", "demo-shop-ingress-ip"))
    assert facts(pip)["Attached to"] == "warning" and facts(pip)["State"] == "critical"
    plan = network_of(client, network.PLAN_ID)
    apps = {r["cells"][0]: r["status"] for r in section(plan, "plan-apps")["rows"]}
    assert apps == {"demo-shop-checkout": None, "demo-shop-jobs": None, "demo-shop-web": "warning"}  # web skips the firewall
    ways = {r["cells"][0]: r["cells"][1:] for r in section(plan, "plan-egress")["rows"]}
    assert ways == {"App Service's addresses": ["20.48.2.10, 20.48.2.11", "2 of 3"], "demo-hub-fw": ["20.48.1.30", "1 of 3"]}
    assert facts(plan)["Outbound addresses"] is None and [s["name"] for s in plan["subnets"]] == ["apps-integration"]
    database = network_of(client, network.SQL_DB_ID)
    assert database["facts"][0]["value"] == "its SQL Server demo-shop-sql" and database["firewall"]["rules"]
    for out in (aks_out, node_set, web, vnet, zone, nat, tm, lb, pip, plan, database):
        assert out["errors"] == []
    assert unknown(tmp_path) == []


def test_every_demo_edge_and_monitoring_story_shows_and_the_fake_azure_answers_every_read(client, tmp_path):
    from demo import edge
    facts = lambda out: {f["label"]: f["status"] for f in out["facts"]}  # noqa: E731
    named = lambda provider, name: scenario.rid(scenario.RG, provider, name)  # noqa: E731
    fd = network_of(client, edge.FD_ID)
    assert {r["cells"][1]: r["status"] for r in section(fd, "fd-origins")["rows"]} == {"central": "healthy", "east": "critical"}
    assert statuses(section(fd, "fd-domains")["rows"]) == {"www.shop.contoso.example": "healthy", "shop.contoso.example": "warning"}
    assert section(fd, "fd-waf")["rows"][0]["cells"][0] == "demoshopwaf"
    assert facts(network_of(client, edge.WAF_ID))["Mode"] == "warning"
    legacy = network_of(client, named("Microsoft.Insights/components", "demo-legacy-ai"))
    assert facts(legacy)["Sending data from public networks"] == "critical"
    logs = network_of(client, edge.LOGS_ID)
    assert section(logs, "monitor-scopes")["rows"][0]["cells"][:3] == ["demo-shop-ampls", "PrivateOnly", "Open"]
    scope = network_of(client, edge.SCOPE_ID)
    assert [r["cells"][0] for r in section(scope, "scope-covers")["rows"]] == ["demo-shop-logs", "demo-shop-ai"]
    rule = network_of(client, named("Microsoft.Insights/dataCollectionRules", "demo-shop-syslog"))
    assert rule["facts"][0]["value"] == "its Data Collection Endpoint demo-shop-dce" and rule["commands"]
    legacy_dce = network_of(client, edge.LEGACY_DCE_ID)
    assert facts(legacy_dce)["Public network access"] == "critical"
    assert section(legacy_dce, "dce-senders")["rows"][0]["cells"] == ["demo-legacy-perf", "demo-shop-logs", "1"]
    asg = network_of(client, network.WEB_ASG_ID)
    assert facts(asg)["Network interfaces in it"] == "warning" and section(asg, "asg-rules")["rows"][0]["cells"][1] == (
        "allow-web-to-endpoints")
    nsp = network_of(client, edge.NSP_ID)
    assert statuses(section(nsp, "nsp-members")["rows"]) == {"demoshopst": "warning"}
    flow = network_of(client, named("Microsoft.Logic/workflows", "demo-shop-orders-flow"))
    assert {f["label"]: f["value"] for f in flow["facts"]}["Who may call its triggers"] == "20.48.2.0/28"
    for out in (fd, legacy, logs, scope, rule, asg, nsp, flow, legacy_dce):
        assert out["errors"] == []
    assert unknown(tmp_path) == []


def test_every_demo_scaling_story_shows_and_the_fake_azure_answers_every_read(client, tmp_path):
    from demo import scale
    from healthconsole.core.explore import runs_on, scaling

    plan = scaling.scaling(client, network.PLAN_ID)
    [auto] = plan["items"]
    assert [p["name"] for p in auto["profiles"]][1:] == ["Business hours", "Black Friday"] and auto["max"] == 4
    assert auto["profiles"][1]["rules"][2]["of"] == "demo-shop-bus" and auto["profiles"][1]["when"].startswith("Every Mon, Tue")
    events = scaling.scaling(client, scenario.rid(scenario.RG, "Microsoft.Web/sites", "demo-shop-events"))
    assert [(i["kind"], i["max"]) for i in events["items"]] == [("app's own limits", 10), ("automatic scaling", 20)]
    assert events["items"][1]["status"] == "warning"  # 18 of 20 workers: near its maximum
    kinds = {rid.rsplit("/", 1)[-1]: [i["kind"] for i in scaling.scaling(client, rid)["items"]] for rid in [
        scenario.CLUSTER_ID, f"{network.SQL_ID}/databases/reports", scale.APPS_ENV_ID.replace("managedEnvironments/demo-shop-apps-env",
                                                                                        "containerApps/demo-shop-api"),
        scenario.rid(scenario.RG, "Microsoft.EventHub/namespaces", "demo-shop-hub")]}
    assert kinds["demo-shop-aks"][0] == "cluster autoscaler" and kinds["reports"] == ["serverless"]
    assert kinds["demo-shop-api"] == ["replicas"] and kinds["demo-shop-hub"] == ["auto-inflate"]
    apps = runs_on.hosted(client, network.PLAN_ID)
    assert [(r["name"], r["health"]) for r in apps["resources"]] == [
        ("demo-shop-jobs", "Degraded"), ("demo-shop-checkout", ""), ("demo-shop-web", "")]  # unhealthy first
    assert [r["name"] for r in runs_on.hosted(client, scale.APPS_ENV_ID)["resources"]] == ["demo-shop-api", "demo-shop-sync"]
    assert unknown(tmp_path) == []


def test_the_gateways_details_show_a_backend_down_a_server_failing_and_its_waf_at_work(client, tmp_path):
    from demo import gateway
    out = details.details(client, gateway.GW_ID)
    shown = {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}
    assert shown["Backends now"]["checkout (via https)"] == ("1 of 2 unhealthy", "warning")
    assert shown["Backends now"]["10.20.1.5 answered 5xx"] == ("90 of 1,500 (6.0%)", "critical")
    assert shown["Responses, last hour"]["Server errors (5xx)"] == ("90 of 48,990 (0.2%)", "healthy")
    assert shown["Web application firewall, last hour"]["Managed rule 942100: SQL injection"] == ("800 times", None)
    assert shown["Web application firewall, last hour"]["Policy"] == ("demo-shop-agw-waf, Prevention mode", None)
    assert shown["Listener certificates (2)"]["shop-contoso"][1] == "warning"
    assert shown["TLS"]["Lowest TLS it accepts"][1] == "warning"
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_monitoring_set_up_shows_a_rule_on_a_deleted_ip_one_that_sends_nothing_and_a_lost_workspace(client, tmp_path):
    from demo import monitoring
    from demo.base import RG, rid

    def shown(resource_id):
        out = details.details(client, resource_id)
        assert out["errors"] == []
        return {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}
    old = shown(rid(RG, "Microsoft.Insights/metricAlerts", "demo-shop-old-ip-ddos"))
    assert old["Watches"]["demo-shop-old-ip"] == ("no longer exists: this rule can't fire for it", "warning")
    assert old["When it fires"]["Action group demo-shop-oncall"] == ("enabled", "healthy")
    quiet = shown(rid(RG, "Microsoft.Insights/metricAlerts", "demo-shop-storage-availability"))
    assert quiet["When it fires"]["Action groups"][1] == "warning" and quiet["Watches"]["demoshopst"][1] is None
    lost = shown(rid(RG, "Microsoft.Insights/components", "demo-shop-jobs-ai"))
    assert lost["Application Insights"]["Stores its data in"][1] == "warning"
    assert shown(monitoring.GROUP_ID)["Action group"]["Sends to"] == ("2 email, 1 webhook", None)
    logs = shown(rid(RG, "Microsoft.OperationalInsights/workspaces", "demo-shop-logs"))
    assert logs["Log Analytics workspace"]["Data arriving"] == ("close to its daily cap", "warning")
    assert unknown(tmp_path) == []


def test_who_can_act_on_the_storage_account_lists_its_own_roles_and_counts_the_three_above(client, tmp_path, monkeypatch):
    from demo import run
    from healthconsole.core import access_audit, app_identities, graph
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    held = app_identities.holders(client, client.token_provider, network.STORAGE_ID, access_audit.role_levels)
    assert [(i["name"], i["kind"]) for i in held["identities"]] == [
        ("Dana Silva", "person"), ("demo-shop-jobs", "managed_identity_system"), ("shop-storage-admins", "group")]
    assert held["above"] == 3 and held["notes"] == []  # Terraform, the pipeline and the demo user's Reader
    group = app_identities.holders(client, client.token_provider, f"{scenario.SUB}/resourceGroups/{scenario.RG}",
                                   access_audit.role_levels)
    assert {i["name"] for i in group["identities"]} == {"terraform-platform", "shop-deploy-pipeline", "demo-shop-jobs",
                                                      "Dana Silva", "shop-storage-admins", "Demo User"}
    assert unknown(tmp_path) == []


def test_the_cosmos_account_shows_throttling_who_it_was_its_throughput_and_lagging_region(client, tmp_path, monkeypatch):
    from demo import cosmos, run
    from healthconsole.core import graph
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    out = details.details(client, cosmos.COSMOS_ID)
    by_title = {s["title"]: s for s in out["sections"]}
    shown = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    assert shown["Requests"]["Throttled (429)"][1] == "warning" and shown["Requests"]["Server errors (5xx)"][1] is None
    who = by_title["Who was throttled or failed"]["table"]["rows"]
    assert who[0][0] == "demo-shop-jobs (app) from 10.40.2.15" and who[0][4].startswith("throttled")
    rows = by_title["Throughput (3 containers)"]["table"]["rows"]
    assert rows[0][:5] == ["shop", "orders", "the database's", "100%", "60"] and rows[1][2] == "400 RU/s"
    assert shown["Throughput (3 containers)"]["Database shop"][0].startswith("autoscale up to 10,000 RU/s")
    assert shown["Regions"]["Canada Central → Canada East"][0] == "at most 240 ms behind in 24 h"
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_sql_database_and_server_tell_their_story(client, tmp_path):
    from demo import network, sql
    out = details.details(client, network.SQL_DB_ID)
    by_title = {s["title"]: s for s in out["sections"]}
    shown = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    assert shown["Database"]["Tier"][0] == "Standard S1 (20 DTUs)"
    assert shown["Load, against its limits"]["DTU"][1] == "warning"
    assert shown["Connections"]["Failed, client's side (sign-in, wrong database)"][1] == "warning"
    assert shown["Deadlocks, blocking and timeouts"]["Blocking"][1] == "warning"
    assert by_title["Deadlocks, blocking and timeouts"]["table"]["rows"][0][1] == "demo-shop-api, UPDATE, shared lock"
    assert "value is (hidden)" in str(by_title["Errors"]["table"]) and "88412" not in str(by_title["Errors"]["table"])
    assert by_title["Tuning"]["table"]["rows"][0][:3] == ["Create index", "dbo.OrderLines", "nci_OrderLines_OrderId on [OrderId]"]
    quiet = details.details(client, sql.REPORTS_ID)
    titles = {s["title"]: s for s in quiet["sections"]}
    assert titles["Deadlocks, blocking and timeouts"]["facts"][0]["value"].startswith("not sent:")
    server = details.details(client, network.SQL_ID)
    found = {s["title"]: s for s in server["sections"]}
    assert [r[0] for r in found["Databases"]["table"]["rows"]] == ["orders", "reports", "archive", "billing"]
    assert found["Databases"]["table"]["rows"][0][3] == "DTU 92%" and "Busy: orders" in str(found["Databases"]["facts"])
    assert found["Elastic pools (1)"]["table"]["rows"][0][2] == "2"
    assert "demo-shop-sql-dr (secondary)" in found["Failover groups"]["facts"][0]["value"]
    assert out["errors"] == quiet["errors"] == server["errors"] == [] and unknown(tmp_path) == []


def test_a_reviews_copy_of_an_advisor_recommendation_is_one_row(client, tmp_path):
    from demo import cosmos
    from healthconsole.core.explore import advice
    out = advice.recommendations(client, cosmos.COSMOS_ID)
    assert [(r["problem"], r["review"], r["link"].startswith("https://")) for r in out["advisor"]] == [
        ("Enable service managed failover for Cosmos DB account", "Shop reliability review", True)]
    assert out["advisor"][0]["solution"] == "" and out["errors"] == [] and unknown(tmp_path) == []


def test_the_api_management_service_tells_its_story(client, tmp_path):
    from demo import apim
    out = details.details(client, apim.APIM_ID)
    by_title = {s["title"]: s for s in out["sections"]}
    shown = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    assert shown["Service"]["Capacity, Canada Central"] == ("86% at most in the last hour, 86% in 24 h", "warning")
    assert shown["Service"]["Reaches the Azure services it needs to run"] == (
        "yes, all 4 in the last hour: BlobStorage, KeyVault, Metrics, SQL", "healthy")
    requests = shown["Requests"]
    assert requests["Server errors (5xx) from its backends"][0] == "440 in the last hour, 610 in 24 h"
    assert requests["Server errors (5xx) made by the gateway"][0] == "132 in the last hour, 132 in 24 h"
    assert "Failed because the backend couldn't be reached" in requests and requests["APIs with the most 5xx"][0] == "orders 610, catalog 132"
    failed = by_title["Which backend failed and why"]
    assert failed["facts"][0]["value"] == "demo-shop-orders.azurewebsites.net 440, demo-shop-catalog.internal 132"
    assert failed["table"]["rows"][1][5:7] == ["the backend couldn't be reached at forward-request (backend)", "the backend's side"]
    holds = shown["What it holds"]
    assert holds["Backends"][0] == "5 (3 different); 1 with a circuit breaker; 1 load-balanced pool"
    assert holds["APIs"][0] == 4 and "Partner feed" in holds["Subscriptions (keys) suspended"][0]
    assert holds["Subscription Shop mobile expires"][1] == "warning"
    assert by_title["What it holds"]["table"]["rows"][1] == [
        "Catalog API", "https://demo-shop-catalog.internal", "single", "no", "3: catalog, catalog-search, catalog-images"]
    certs = shown["Certificates and domains"]
    assert certs["Certificate orders-client"][1] == "warning" and "refuses the call" in certs["Certificate orders-client"][0]
    assert certs["Expired or expiring, no backend uses them"][1] is None
    assert certs["Domain api.contoso.example (gateway)"][1] == "warning"
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_front_door_profile_tells_its_story(client, tmp_path):
    from demo import edge
    out = details.details(client, edge.FD_ID)
    by_title = {s["title"]: s for s in out["sections"]}
    shown = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    assert shown["Requests"]["Server errors (5xx)"] == ("495 in the last hour, 1,049 in 24 h", "warning")
    assert shown["Requests"]["Origins with the most 5xx, now first"][0].startswith("demo-shop-east.azurewebsites.net:443 473 (473 in")
    assert shown["Which origin failed and why"]["Failing in the last hour"][0] == "east 495, central 22"
    rows = by_title["Which origin failed and why"]["table"]["rows"]
    assert rows[0][2:6] == ["east (demo-shop-east.azurewebsites.net)", "504",
                            "the origin took longer than the 60 s Front Door waits", "the origin's side"]
    assert rows[2][4:6] == ["the caller hung up before the answer", "the caller's side"]
    waf = shown["Web application firewall"]
    assert waf["Requests logged only"][0].startswith("440 in the last hour") and "Blocks rising" not in waf
    assert "SQL injection" in next(k for k in waf if k.startswith("Rule "))
    certs = shown["Certificates and domains"]
    assert certs["Certificate shop.contoso.example"][1] == "warning" and "until shop.contoso.example validates" in certs[
        "Certificate shop.contoso.example"][0]
    assert list(certs) == ["Certificate shop.contoso.example", "Certificate www.shop.contoso.example renewal"]  # set-up last
    assert certs["Certificate www.shop.contoso.example renewal"][1] == "warning"
    assert "Certificate promo.contoso.example" not in certs  # expired, but serves no domain: a leftover
    table = by_title["Certificates and domains"]["table"]["rows"]
    assert [r[0] for r in table] == ["promo.contoso.example", "shop.contoso.example", "www.shop.contoso.example"]
    assert table[0][1] == "no domain" and table[2][2:] == ["your own, from Key Vault", table[2][3], "pinned to version 3f9c2a"]
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_container_apps_tell_their_story(client, tmp_path):
    from demo import containers

    def shown(resource_id):
        out = details.details(client, resource_id)
        assert out["errors"] == []
        by_title = {s["title"]: s for s in out["sections"]}
        return by_title, {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    app, facts = shown(containers.APP_ID)
    revisions = facts["Revisions and replicas"]
    assert revisions["Latest revision"][1] == "warning" and "listening port 3000; demo-shop-api--v7 still serves" in \
        revisions["Latest revision"][0]
    assert revisions["Container api in demo-shop-api--v7"][0].startswith("not ready in 1 of 2 replicas (CrashLoopBackOff)")
    assert facts["Requests and resources"]["Memory, busiest replica"][1] == "critical"
    assert facts["Requests and resources"]["Restarts"] == ("6 in the last hour, 22 in 24 h", "warning")
    assert app["Why it restarted or failed"]["table"]["rows"][0][1] == "a container stopped: killed for using all its memory"
    assert len(app["Why it restarted or failed"]["table"]["rows"]) == 3  # the app's own events, not the job's
    assert facts["How it's set up"]["Ingress"][1] == "warning" and "never-shown" not in json.dumps(app)
    env, facts = shown(containers.APPS_ENV_ID)
    assert facts["Workload profiles"]["Profile dedicated"][1] == "warning"
    assert {k: v[1] for k, v in facts["Certificates"].items()} == {
        "Certificate api.shop.contoso.example": "warning", "Certificate status.shop.contoso.example": "warning"}
    assert [r[0] for r in env["Which apps restarted or failed, and why"]["table"]["rows"]].count("demo-shop-sync") == 1
    job, facts = shown(containers.JOB_ID)
    assert facts["Runs"]["Latest run"][1] == "critical" and facts["Runs"]["Runs in 24 h"][0] == "24, 3 failed"
    assert job["Why its runs failed"]["table"]["rows"][0][0] == "a container stopped: the app exited with an error"
    assert unknown(tmp_path) == []


def test_the_openai_account_tells_its_story(client, tmp_path, monkeypatch):
    from demo import openai, run
    from healthconsole.core import graph
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    graph.forget()
    out = details.details(client, openai.OPENAI_ID)
    by_title = {s["title"]: s for s in out["sections"]}
    shown = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in by_title.items()}
    deployments = shown["Deployments and models"]
    assert deployments["Deployment legacy-chat"][1] == "critical" and "was retired" in deployments["Deployment legacy-chat"][0]
    assert deployments["Deployment chat"][1] == "warning" and deployments["Deployment chat-next"][1] is None
    assert deployments["Deployment ptu"][1] == "warning" and "Azure doesn't upgrade a provisioned deployment; 7,208 calls" \
        in deployments["Deployment ptu"][0]  # set to upgrade, but provisioned
    assert [r[0] for r in by_title["Deployments and models"]["table"]["rows"]][:2] == ["legacy-chat", "chat"]
    requests = shown["Requests and throttling"]
    assert requests["Throttled, chat"][1] == "warning" and requests["Tokens a minute, chat"][1] == "warning"
    assert requests["Provisioned use, ptu"][1] == "warning"
    who = by_title["Who was throttled or failed"]["table"]["rows"]
    assert who[0][0] == "demo-shop-jobs (app) from 10.40.2.0" and who[1][0] == "someone with a key from 20.48.10.0"
    assert shown["How it's set up"]["Key access"][1] == "warning"
    assert out["errors"] == [] and unknown(tmp_path) == []
    from healthconsole.core.explore import model_retirements
    card = model_retirements.retirements(client, [scenario.SUBSCRIPTION_ID], "", 60)
    assert [(i["name"], i["status"]) for i in card["items"]] == [("demo-shop-openai", "critical")] and card["total"] == 1
    ptu = [line for line in card["items"][0]["lines"] if line["text"].startswith("ptu: gpt-4o 2024-05-13 retires")]
    assert card["items"][0]["detail"].startswith("1 deployment failing now, 2 deployments retiring by ")  # chat-next moves by itself
    assert ptu[0]["status"] == "warning" and "7,208 calls" in ptu[0]["text"]
    language = details.details(client, openai.LANGUAGE_ID)
    what = [f["value"] for s in language["sections"] if s["title"] == "What it is" for f in s["facts"]]
    assert what[0].startswith("Language service (TextAnalytics): not an Azure OpenAI account")
    assert language["errors"] == [] and unknown(tmp_path) == []


def test_the_registry_and_the_data_factory_tell_their_stories(client, tmp_path):
    from demo import factory, registry
    from healthconsole.core import user_access
    user_access._built_in.clear()
    out = details.details(client, registry.ACR_ID)
    shown = {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}
    assert shown["Pulls and pushes, last 24 hours"]["Pulls"] == ("144 of 11,520 failed", "warning")
    assert shown["Storage and limits"]["Storage used"][0].endswith("included with Premium, the rest billed per GB")
    assert shown["Replications"] == {"canadacentral (home)": ("Ready", "healthy"), "canadaeast": ("Syncing", "warning")}
    assert shown["How it's set up"]["Geo-replication"] == ("canadacentral (home) and canadaeast, not all ready: see Replications", None)
    assert shown["Tasks (1 task)"]["Run cb7 (nightly-purge)"][1] == "warning"
    pulls = shown["What pulls from it (3)"]
    assert pulls["demo-shop-aks"] == ("its kubelet identity holds AcrPull", None)
    assert pulls["demo-shop-api"] == ("with its managed identity", None)
    assert pulls["demo-shop-sync"][1] == "critical"  # the admin password, with the admin user off
    assert out["errors"] == [] and unknown(tmp_path) == []
    etl = details.details(client, factory.ADF_ID)
    found = {s["title"]: s for s in etl["sections"]}
    facts = {t: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for t, s in found.items()}
    assert facts["Runs, last 24 hours"]["Activity CopyOrders in NightlyLoad"][1] == "warning"
    assert "not authorized" in found["Why it failed"]["table"]["rows"][0][4]
    assert facts["Integration runtimes (2)"]["warehouse-ir"][1] == "critical"
    assert facts["Managed private endpoints (1)"]["shop-storage-blob"][1] == "warning"
    assert facts["Triggers (2)"]["Stopped"] == ("hourly-stock", None)
    assert etl["errors"] == [] and unknown(tmp_path) == []


def test_the_databricks_workspace_tells_its_story(client, tmp_path):
    from demo import databricks
    out = details.details(client, databricks.DBW_ID)
    shown = {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}
    jobs = shown["Job runs, last 24 hours"]
    assert jobs["Job 418203, task load_orders"][1] == "warning" and "started on a schedule" in jobs["Job 418203, task load_orders"][0]
    assert "Job 552901, task export_daily" not in jobs  # it recovered
    assert shown["Clusters, last 24 hours"]["create answered 400"][1] == "warning"
    assert shown["Clusters, last 24 hours"]["start answered 500"][1] is None
    assert shown["Refused access, last 24 hours"]["Unity Catalog: getTable"][1] == "warning"
    assert shown["How it's set up"]["Network"][0].startswith("in your VNet demo-shop-vnet")
    assert out["errors"] == [] and unknown(tmp_path) == []


def _shown(client, resource_id):
    out = details.details(client, resource_id)
    return {s["title"]: {f["label"]: (f["value"], f["status"]) for f in s.get("facts") or []} for s in out["sections"]}, out


def test_the_vault_the_orders_flow_the_endpoint_and_the_identity_tell_their_stories(client, tmp_path):
    from demo import backup
    from demo.base import rid
    vault, out = _shown(client, backup.RSV_ID)
    assert vault["Backups (3 protected items)"]["demo-shop-sql-vm"][1] == "critical"
    assert vault["Backups (3 protected items)"]["demo-shop-jump"][1] == "warning"
    assert vault["Backup jobs, last 24 hours"]["Backup demo-shop-sql-vm"][1] == "critical"
    assert vault["Site Recovery (2 replicated machines)"]["demo-shop-app-vm"][1] == "critical"
    assert vault["Alerts still firing (1)"]["Sev1 demo-shop-app-vm"][0].endswith("What to do: 1. Check that the replica disk exists in Canada East.")
    assert out["errors"] == []
    flow, out = _shown(client, backup.FLOW_ID)
    assert flow["Runs, last 24 hours"]["Failed runs"][1] == "warning"
    assert flow["Its connections (2)"]["office365"][1] == "critical" and flow["Its connections (2)"]["azureblob"][1] == "healthy"
    assert flow["How it starts"]["Recurrence"] == ("Recurrence, every 1 hour", None)
    assert out["errors"] == []
    office, _ = _shown(client, backup.OFFICE_ID)
    assert office["Connection"]["Status"][1] == "critical" and office["Used by (1)"] == {"demo-shop-orders-flow": ("on", None)}
    old, _ = _shown(client, backup.OLD_ID)
    assert old["Connection"]["Status"][1] is None and "Workflows" in old["Used by (0)"]
    endpoint, out = _shown(client, network.PE_ID)
    assert endpoint["Connection"]["Connection"] == ("Approved", "healthy") and endpoint["Connection"]["Reaches"][0] == "demoshopst"
    assert endpoint["Addresses"]["demoshopst.queue.core.windows.net"] == ("10.40.8.7", None)
    assert out["errors"] == []
    identity, out = _shown(client, scenario.AKS_IDENTITY_ID)
    assert identity["Federated credentials (2)"]["orders-api"][0] == "AKS cluster demo-shop-aks: service account orders-api in namespace shop"
    assert identity["What uses it (0)"]["Resources"][0].startswith("none attach it")
    leftover, _ = _shown(client, rid(scenario.RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-old-deploy-id"))
    assert leftover["What uses it (0)"]["Resources"][0].startswith("none: no resource attaches it")
    assert out["errors"] == [] and unknown(tmp_path) == []


def test_the_vms_and_disks_tell_their_stories(client):
    from demo import compute
    from demo.base import rid
    sql, out = _shown(client, compute.SQL_VM_ID)
    assert out["errors"] == []
    assert sql["Virtual machine"]["VM agent"][1] == "healthy"
    extensions = sql["Extensions (3)"]
    assert extensions["SqlIaasExtension"] == ("failed (SqlIaaSAgent): SQL Server IaaS Agent: the SQL Server instance couldn't be "
                                              "reached, check that the SQL Server service runs.", "warning")
    assert "outContent" not in extensions["nightly-cleanup"][0] and extensions["nightly-cleanup"][1] == "warning"
    disks = sql["Disks (3)"]
    assert disks["Data disk (LUN 1)"][1] == "warning" and "IOPS 100%" in disks["Data disk (LUN 1)"][0]
    assert disks["Data disk (LUN 0)"][1] == "healthy"
    protection = sql["Backup and Site Recovery"]
    assert protection["Backup (vault demo-shop-rsv)"][1] == "critical"
    assert protection["Site Recovery (vault demo-shop-rsv)"][1] == "healthy"
    assert sql["Patching"]["Missing updates"] == ("1 critical, 3 security (and 2 others), checked 9 h ago", "warning")
    assert sql["Patching"]["Restart"][1] == "warning"
    assert sql["How it's set up"]["Security type"][0] == "TrustedLaunch (secure boot on, vTPM on)"
    app, _ = _shown(client, compute.APP_VM_ID)
    assert app["Virtual machine"]["VM agent"] == ("Not Ready: VM Agent is unresponsive. Extensions, backups and Run Command need it",
                                                  "warning")
    assert app["Backup and Site Recovery"]["Site Recovery (vault demo-shop-rsv)"][1] == "critical"
    jump, _ = _shown(client, compute.JUMP_ID)
    assert jump["Virtual machine"]["Power"][0] == "stopped and deallocated: compute isn't billed"
    assert "VM agent" not in jump["Virtual machine"]
    busy, _ = _shown(client, compute.BUSY_DISK_ID)
    assert busy["Use, last hour"]["IOPS"] == ("100% of its 1,100 IOPS at most", "warning")
    assert busy["Snapshots (0)"]["Snapshots"][0] == "none"
    source, _ = _shown(client, rid("demo-shop-rg", "Microsoft.Compute/disks", "demo-shop-sql-vm-data-00"))
    assert "demo-shop-sql-vm-data-00-snap" in source["Snapshots (1)"]
    export, _ = _shown(client, compute.EXPORT_DISK_ID)
    assert export["Disk"]["Export link"][1] == "critical"
    assert "Use, last hour" not in export
    replica, _ = _shown(client, compute.REPLICA_DISK_ID)
    assert replica["Disk"]["Export link"] == ("held open by Site Recovery: this disk is its copy of demo-shop-app-vm, and "
                                              "replication writes into it through the link", None)
    assert replica["Disk"]["Site Recovery (vault demo-shop-rsv)"][1] is None
    old, _ = _shown(client, rid("demo-shop-rg", "Microsoft.Compute/disks", "demo-shop-old-data"))
    assert old["Disk"]["Attached to"] == ("nothing for 74 days, still billed: 512 GB Premium_LRS", None)
    reserved, _ = _shown(client, rid("demo-shop-rg", "Microsoft.Compute/disks", "demo-shop-jump-osdisk"))
    assert reserved["Disk"]["Attached to"][0] == "demo-shop-jump, which is deallocated"




def test_failure_anomalies_and_alert_processing_rules_tell_their_stories(client, tmp_path):
    from demo import monitoring
    from demo.base import RG, rid
    live, out = _shown(client, monitoring.ANOMALIES_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    assert live["Watches"]["demo-shop-ai"] == ("Application Insights component", None)
    assert live["When it fires"]["Action group demo-shop-oncall"][1] == "healthy"
    raised = live["Raised, last 30 days (2)"]
    assert raised["2 days ago"][0] == ("resolved, failure rate 6.1% (312/5,104 requests) against a normal 0.4% "
                                       "(over the last 7 days), demo-shop-ai")
    old, _ = _shown(client, monitoring.OLD_ANOMALIES_ID)
    assert old["Watches"]["demo-shop-old-ai"][1] == "warning"
    page, _ = _shown(client, rid(RG, "Microsoft.AlertsManagement/actionRules", "demo-shop-page-critical"))
    assert page["Alert processing rule"]["Alerts it matches"][0] == "severity is Sev0 or Sev1"
    assert page["Adds these action groups"]["Action group demo-shop-oncall"][1] == "healthy"
    quiet, _ = _shown(client, rid(RG, "Microsoft.AlertsManagement/actionRules", "demo-shop-weekend-maintenance"))
    assert quiet["Alert processing rule"]["When"][0].endswith("(Eastern Standard Time); every Sat, Sun 22:00–06:00")
    assert quiet["Alert processing rule"]["Mutes"][1] == "warning"
    assert quiet["Muted, last 30 days"]["Alerts there with notifications removed"][0] == "none"
    assert unknown(tmp_path) == []

def test_the_dependencies_follow_backup_and_site_recovery(client, tmp_path):
    from demo import backup, compute
    from healthconsole.core import ids
    from healthconsole.core.discovery import DiscoveryOptions, discover
    links = lambda root: sorted((ids.name_of(e.source), ids.name_of(e.target), e.label)  # noqa: E731
                                for e in discover(client, root, DiscoveryOptions(depth=1, inbound=False)).edges)
    assert {("demo-shop-app-vm", "demo-shop-app-vm-osdisk-replica", "Site Recovery copy"),
            ("demo-shop-rsv", "demo-shop-app-vm-osdisk-replica", "replica disk")} <= set(links(compute.REPLICA_DISK_ID))
    assert ("demo-shop-rsv", "demo-shop-sql-vm", "backs up and replicates") in links(compute.SQL_VM_ID)
    assert {"demo-shop-sql-vm", "demo-shop-app-vm"} <= {target for source, target, _ in links(backup.RSV_ID)
                                                        if source == "demo-shop-rsv"}
    assert unknown(tmp_path) == []

def test_the_elastic_pool_and_the_managed_redis_tell_their_stories(client, tmp_path):
    from demo import managed_redis, sql
    pool, out = _shown(client, sql.POOL_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    assert pool["Pool"]["Size"][0] == "Standard, 50 eDTUs" and pool["Pool"]["Databases"][0] == "2"
    dtu = pool["Load, against its limits"]["DTU"]
    assert dtu[0].startswith("88% at most in the last hour, 88% in 24 h") and dtu[1] == "warning"
    busiest = pool["Busiest databases"]
    assert busiest["archive"] == ("38% of the pool's DTU at most in the last hour, 38% in 24 h", None)
    assert busiest["billing"][1] == "warning" and "at its own cap (50% of the pool)" in busiest["billing"][0]
    assert list(busiest) == ["billing", "archive"]
    cache, out = _shown(client, managed_redis.AMR_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    load = cache["Load, last hour"]
    assert load["Server load, highest"] == ("86%", "warning") and load["Memory used, highest"] == ("95%", "warning")
    assert load["CPU, busiest node"] == ("86% (node 1)", "warning")
    assert load["Keys evicted"][1] == "warning" and load["Replica links"][1] == "critical"
    assert load["Latency, slowest 5 minutes"][0] == "2.90 ms" and "Geo-replication" not in load
    databases = cache["Databases (1)"]
    assert databases["default: eviction policy"][0] == "AllKeysLRU: when full, removes the least recently used keys"
    assert databases["default: persistence"][0].startswith("none:")
    assert databases["default: access keys"][0] == "on: clients may sign in with a key"


def test_the_automation_account_tells_its_story(client, tmp_path):
    from demo import automation
    account, out = _shown(client, automation.AA_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    runbooks = account["Runbooks (4)"]
    assert runbooks["Rotate-Keys-V2"][1] == "warning" and "webhook key-rotation starts it" in runbooks["Rotate-Keys-V2"][0]
    assert runbooks["Changes not published"][0].endswith(": Monthly-Report")
    assert runbooks["Runtimes"][0].startswith("PowerShell 5.1: 3, PowerShell 7.2: 1. Check whether any was retired")
    jobs = account["Jobs that failed, last 30 days (3)"]
    assert jobs["Nightly-Cleanup"] == ("2 jobs failed, the latest 20 h ago on hybrid worker group demo-shop-onprem; its "
                                       "latest job failed too", "warning")
    assert jobs["Restart-Orders"][1] is None and jobs["Restart-Orders"][0].endswith(", completed")
    schedules = account["Schedules (3 links to runbooks)"]
    assert schedules["weekly-restart → Restart-Orders"][1] == "warning"
    assert schedules["weekend-restart → Restart-Orders"] == ("off: Restart-Orders doesn't run on it", "warning")
    assert schedules["nightly-0200 → Nightly-Cleanup"][0] == "every day, next 2026-12-22 02:00 (America/Toronto)"
    assert schedules["Schedules that start nothing"][0] == "1: spare-hourly"
    hooks = account["Webhooks (3)"]
    assert hooks["legacy-deploy-hook"][1] == "critical" and ": calls to it fail" in hooks["legacy-deploy-hook"][0]
    assert hooks["orders-alert-restart"][1] == "warning" and hooks["key-rotation"][1] is None
    assert list(hooks) == ["legacy-deploy-hook", "orders-alert-restart", "key-rotation"]
    workers = account["Hybrid worker groups (1)"]["demo-shop-onprem"]
    assert workers == ("2 machines, the latest check-in 3 min ago; not checking in: onprem-worker-02", "warning")
    assert "-secret" not in str(out)


def test_the_config_store_says_who_reads_it_and_who_asked(client, tmp_path, monkeypatch):
    from demo import appconfig, run
    from healthconsole.core import graph
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    store, out = _shown(client, appconfig.CONFIG_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    requests = store["Requests, last 24 hours"]
    assert requests["Refused for its request limit"][1] == "warning"
    assert requests["Refused for its request limit"][0].startswith("1,230 in 24 h (at most 300 in an hour), 1,230 in the last hour")
    assert requests["Request quota used, highest hour"] == ("99% in 24 h, 99% in the last hour", "critical")
    assert requests["Azure's errors (5xx), last hour"] == ("3", "warning")
    readers = store["Who can read its settings (2)"]
    assert readers["Requests signed in with"][0].startswith("Entra ID: ") and "an access key: 1,200" in readers["Requests signed in with"][0]
    assert readers["demo-shop-jobs"][0].endswith("App Configuration Data Reader on this store")
    assert readers["shop-deploy-pipeline"][0] == "App registration; App Configuration Data Owner on this store"
    asked = next(s for s in out["sections"] if s["title"] == "Who asked, last 24 hours")["table"]["rows"]
    assert asked[0][0] == "demo-shop-jobs (app)" and asked[0][3] == "1,150"
    assert asked[1][0] == "someone with an access key" and asked[2][4] == "40"
    assert store["How it's set up"]["Soft delete"][0] == "on: a deleted store can be recovered for 7 days"


def test_the_stream_job_and_the_search_service_tell_their_stories(client, tmp_path):
    from demo import streaming
    job, out = _shown(client, streaming.JOB_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    assert job["Job"]["State"][1] == "critical" and job["Job"]["Streaming units"][0] == "3 (StandardV2)"
    day = job["Last 24 hours"]
    assert day["Runtime errors"] == ("60 in 24 h, 60 in the last hour: events it failed to process", "warning")
    assert day["Inputs falling behind"][1] == "warning" and day["Streaming units used, highest"][1] == "warning"
    assert job["Inputs (2)"]["orders-in"][0] == "Event Hub: demo-shop-events, orders (stream)"
    assert job["Inputs (2)"]["stores-ref"][0] == "Blob storage: demoshopst, reference (reference data)"
    assert job["Outputs (1)"]["orders-sql"][0] == "SQL database: demo-shop-sql, orders, OrderTotals"
    why = next(s for s in out["sections"] if s["title"].startswith("Why it failed"))["table"]["rows"]
    assert why[0][1:3] == ["OutputDataConversionError.RequiredColumnMissing", "orders-sql"]
    assert "demo-query-secret" not in str(out) and "listen" not in str(out) and "stream\"" not in str(out)
    search, out = _shown(client, streaming.SEARCH_ID)
    assert out["errors"] == [] and unknown(tmp_path) == []
    assert search["Service"]["Replicas and partitions"][1] == "warning"
    assert search["Service"]["Upgrade"][1] == "info"
    assert search["Queries, last 24 hours"]["Throttled queries"][1] == "critical"
    assert search["Shared private links (1)"]["to-shop-sql"][1] == "critical"
    assert search["How it's set up"]["Public network access"][0] == "Enabled, 1 IP rule(s)"


def test_the_directory_names_owners_permissions_federated_sign_in_and_single_sign_on(client, tmp_path, monkeypatch):
    from demo import run
    from healthconsole.core import access_audit, app_identities, graph
    from healthconsole.core.explore import identity_roles
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    graph.forget()
    roles = identity_roles.identity_roles(client, network.JOBS_ID)
    assert {(p["permission"], p["status"]) for p in roles["permissions"]} == {("Mail.Send", "warning"), ("User.Read.All", None)}
    group = {i["name"]: i for i in app_identities.holders(client, client.token_provider, f"{scenario.SUB}/resourceGroups/{scenario.RG}",
                                                           access_audit.role_levels)["identities"]}
    assert group["shop-storage-admins"]["owners"] == "Dana Silva (dana@contoso.example)"
    assert "shop" in group["shop-deploy-pipeline"]["federated"][0]
    rows, errors = app_identities.tenant_app_expiry(client.token_provider, 30, 7)
    by = {(r["vault"], r["name"]): r for r in rows}
    assert by[("shop-deploy-pipeline", "ci")]["owners"] == "nobody" and errors == []
    assert by[("terraform-platform", "plan")]["owners"] == "Dana Silva (dana@contoso.example)"
    assert by[("Contoso HR", "CN=Contoso HR SSO")]["status"] == "warning" and by[("Contoso HR", "CN=Contoso HR SSO")]["owned"]
    assert by[("Legacy Expenses", "CN=Legacy Expenses SSO")]["status"] == "info"
    assert unknown(tmp_path) == []


def test_capacity_planning_reads_quota_sizes_and_prices_from_the_fake(client, tmp_path, monkeypatch):
    from demo import run
    from healthconsole.core import prices, readiness
    monkeypatch.setattr(prices, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    prices._cache.clear()
    by_name, sizes = readiness.region_quota(client, scenario.SUBSCRIPTION_ID, "canadacentral")
    assert sizes["standard_d32ds_v5"] == readiness.VmSize("standardDDSv5Family", 32, 128.0)
    assert by_name["standardddsv5family"]["limit"] > by_name["standardddsv5family"]["currentValue"]
    assert prices.vm_hourly("canadacentral", "Standard_D32ds_v5") == {"hourly": 2.02, "currency": "USD", "meter": "D32ds v5"}
    assert unknown(tmp_path) == []


def test_cart_service_has_a_busy_hour_for_fix_an_api(client, tmp_path):
    from healthconsole.core.explore import workload_detail
    found = workload_detail.usage_ci(client, scenario.CLUSTER_ID, "web-prod", "Deployment", "cart-service")
    [cart] = found["containers"]
    assert found["found"] and round(cart["cpu"]["p99"], 2) == 1.4 and cart["memory"]["max_30d"] == 900 * 2**20
    assert not workload_detail.usage_ci(client, scenario.CLUSTER_ID, "web-prod", "Deployment", "wishlist-api")["found"]
    assert unknown(tmp_path) == []


def test_the_old_webhook_you_own_has_no_azure_role_but_can_read_every_user(client, tmp_path, monkeypatch):
    from demo import directory, run
    from healthconsole.core import graph
    from healthconsole.core.explore import identity_roles
    monkeypatch.setattr(graph, "requests", run._fake_requests(fake_azure.FakeAzureSession))
    graph.forget()
    sp = next(s for s in graph.search_service_principals(client.token_provider, directory.APPS[2]["appId"]))
    assert sp["id"] == directory.OLD_WEBHOOK_SP and directory.APPS[2] in directory.OWNED_APPS
    rows, notes = identity_roles.api_permissions(client.token_provider, [{"name": sp["name"], "principal": sp["id"]}])
    assert [(r["permission"], r["api"], r["kind"]) for r in rows] == [("User.Read.All", "Microsoft Graph", "application")]
    assert notes == [] and unknown(tmp_path) == []
    graph.forget()


def test_costs_add_up_the_same_for_the_subscription_its_groups_and_a_resource(client, tmp_path):
    store = cost.store_for(client, tmp_path)
    whole = cost.summary(client, scenario.SUB, store)
    groups = [cost.summary(client, f"{scenario.SUB}/resourceGroups/{g}", store) for g in (scenario.RG, scenario.NODE_RG)]
    assert whole["error"] is None and whole["month_to_date"] > 0 and whole["last_month"] > 0
    assert sum(g["month_to_date"] for g in groups) == pytest.approx(whole["month_to_date"], abs=0.1)
    logs = cost.for_resource(client, scenario.WORKSPACE_ID)
    assert logs["month_to_date"] == pytest.approx(next(t["cost"] for t in groups[0]["top"] if t["id"] == scenario.WORKSPACE_ID.lower()), abs=0.1)
    assert {m["name"] for m in logs["meters"]} == {"Pay-as-you-go Data Ingestion", "Data Retention"}
    assert unknown(tmp_path) == []


def test_every_made_up_cost_is_a_resource_of_the_demo_and_every_node_pool_has_one():
    priced = {item[0]["name"] for item in costs.items(scenario.RESOURCES)}
    assert set(costs.DAILY) <= priced
    assert {s["name"] for s in scenario.NODE_SETS} <= priced


@pytest.mark.parametrize("today", ["2026-12-28", "2027-01-01", "2027-02-03", "2028-02-29"])
def test_the_budget_is_on_course_to_be_passed_on_any_day(today):
    from datetime import date
    budget = costs.budgets(scenario.SUB, scenario.RESOURCES, date.fromisoformat(today))["value"][0]["properties"]
    assert budget["forecastSpend"]["amount"] > budget["amount"] > 0
