"""A container registry's Details: failed pulls and pushes (a refused count is never read as none working), storage
and limits, replications, task runs, what pulls from it and how, and its set-up. Tasks' steps never reach the page."""
import json
from datetime import datetime, timedelta, timezone

from healthconsole.core import user_access
from healthconsole.core.arm import AccessDenied
from healthconsole.core.explore import registry_details
from healthconsole.core.explore.details_parts import Reads
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import SUB, FakeClient, details_tab, facts_of, timed_metrics

REG = f"/subscriptions/{SUB}/resourceGroups/rg-apps/providers/Microsoft.ContainerRegistry/registries/shopacr"
GIB = 1024 ** 3
ACRPULL, CONTRIB = "7f951dda-4ed3-4680-a7ca-43fe172d538d", "b24988ac-6180-42a0-ab88-20f7382dd24c"


def registry(**props):
    return {"id": REG, "name": "shopacr", "type": "microsoft.containerregistry/registries", "location": "canadacentral",
            "sku": {"name": "Premium"}, "properties": {"loginServer": "shopacr.azurecr.io", "adminUserEnabled": False, **props}}


def when(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def tab(row, gets=None, metrics=None, queries=()):
    """({title: section}, errors); `metrics` {(metric, grain): {(): [values]}}, the last value the newest."""
    user_access._built_in.clear()
    answers = {"/providers/Microsoft.Insights/metrics": timed_metrics(metrics or {}),
               "roleDefinitions": {"value": [{"name": ACRPULL, "properties": {"roleName": "AcrPull"}},
                                             {"name": CONTRIB, "properties": {"roleName": "Contributor"}}]}}
    answers.update(gets or {})
    return details_tab(row, answers, queries=queries)


def test_failed_pulls_are_counted_and_a_refused_count_is_not_read_as_none_working():
    pulls = {("TotalPullCount", "PT1H"): {(): [10, 10, 4]}, ("SuccessfulPullCount", "PT1H"): {(): [10, 0, 4]},
             ("TotalPushCount", "PT1H"): {(): [3]}, ("SuccessfulPushCount", "PT1H"): {(): [3]}}
    traffic = facts_of(tab(registry(), metrics=pulls)[0]["Pulls and pushes, last 24 hours"])
    assert traffic == {"Pulls": ("10 of 24 failed", WARNING), "Pushes": ("3, every one worked", HEALTHY)}
    broken = {**pulls, ("SuccessfulPullCount", "PT1H"): {(): [10, 0, 0]}}
    now = facts_of(tab(registry(), metrics=broken)[0]["Pulls and pushes, last 24 hours"])
    assert now["Pulls"] == ("14 of 24 failed, none worked in the last hour", CRITICAL)

    def refusing(params):
        if params["metricnames"] == "SuccessfulPullCount":
            raise AccessDenied("refused")
        return timed_metrics(pulls)(params)
    refused = facts_of(tab(registry(), gets={"/providers/Microsoft.Insights/metrics": refusing})[0]["Pulls and pushes, last 24 hours"])
    assert refused["Pulls"] == ("not readable", None)
    idle = facts_of(tab(registry())[0]["Pulls and pushes, last 24 hours"])
    assert idle == {"Pulls": ("none", None), "Pushes": ("none", None)}


def test_storage_limit_is_red_near_full_and_a_count_limit_is_yellow_as_set_up():
    usages = {"value": [{"name": "Size", "limit": 500 * GIB, "currentValue": 600 * GIB, "unit": "Bytes"},
                        {"name": "MaximumStorageCapacity", "limit": 1000 * GIB, "currentValue": 960 * GIB, "unit": "Bytes"},
                        {"name": "Webhooks", "limit": 2, "currentValue": 2, "unit": "Count"},
                        {"name": "ScopeMaps", "limit": 100, "currentValue": 90, "unit": "Count"},
                        {"name": "Tokens", "limit": 100, "currentValue": 0, "unit": "Count"},
                        {"name": "Geo-replications", "limit": -1, "currentValue": 2, "unit": "Count"}]}
    section = tab(registry(), gets={"/listUsages": usages})[0]["Storage and limits"]
    found = facts_of(section)
    assert found["Storage used"] == ("600.0 GiB of 500.0 GiB included with Premium, the rest billed per GB", None)
    assert found["Storage (limit)"] == ("960.0 GiB of 1,000.0 GiB (96%)", CRITICAL)
    assert found["Webhooks (limit)"] == ("2 of 2 (100%): none can be added", WARNING)
    assert found["Scope maps (limit)"] == ("90 of 100 (90%)", None) and "Tokens (limit)" not in found
    assert "Replications (limit)" not in found  # Azure's -1: no limit
    webhooks = next(f for f in section["facts"] if f["label"] == "Webhooks (limit)")
    storage = next(f for f in section["facts"] if f["label"] == "Storage (limit)")
    assert webhooks.get("setting") and not storage.get("setting")


def test_replicas_list_every_region_home_first_and_set_up_says_where_it_is_replicated():
    def replica(where, status, message=None, state="Succeeded"):
        return {"name": where, "location": where, "properties": {"provisioningState": state, "status": {
            "displayStatus": status, **({"message": message} if message else {})}}}
    reps = {"value": [replica("canadaeast", "Failed", "quota reached"), replica("eastus", "Syncing"),
                      replica("canadacentral", "Ready")]}
    sections = tab(registry(), gets={"/replications": reps})[0]
    replicas = sections["Replications"]
    assert [f["label"] for f in replicas["facts"]] == ["canadacentral (home)", "canadaeast", "eastus"]
    assert facts_of(replicas) == {"canadacentral (home)": ("Ready", HEALTHY), "canadaeast": ("Failed: quota reached", CRITICAL),
                                  "eastus": ("Syncing", WARNING)}
    assert facts_of(sections["How it's set up"])["Geo-replication"] == (
        "canadacentral (home), canadaeast and eastus, not all ready: see Replications", None)
    away = facts_of(tab({**registry(), "location": "westus"}, gets={"/replications": {"value": [
        replica("canadaeast", "Ready"), replica("westus", "Ready"), replica("canadacentral", "Ready")]}})[0]["Replications"])
    assert list(away) == ["westus (home)", "canadacentral", "canadaeast"]  # home first, not by name
    pair = {"value": [replica("canadaeast", "Ready"), replica("canadacentral", "Ready")]}
    ready = tab(registry(), gets={"/replications": pair})[0]
    assert facts_of(ready["How it's set up"])["Geo-replication"] == ("canadacentral (home) and canadaeast, all ready", None)
    alone = tab(registry(), gets={"/replications": {"value": [replica("canadacentral", "Ready")]}})[0]
    assert facts_of(alone["Replications"]) == {"Replications": ("none: it is in one region only", None)}
    assert facts_of(alone["How it's set up"])["Geo-replication"] == ("none: one region only", None)
    refused = details_tab(registry(), {"/replications": pair}, refuse=("/replications",))[0]
    assert facts_of(refused["Replications"]) == {"Replications": ("not readable", None)}
    assert facts_of(refused["How it's set up"])["Geo-replication"] == ("not readable", None)


def test_a_run_that_failed_today_is_yellow_an_older_one_plain_and_task_steps_never_reach_the_page():
    tasks = {"value": [{"name": "nightly-purge", "properties": {"status": "Enabled", "isSystemTask": False,
                                                                "step": {"values": [{"name": "pw", "value": "s3cret-step"}]},
                                                                "credentials": {"customRegistries": {"x": "s3cret-cred"}}}},
                       {"name": "old-build", "properties": {"status": "Disabled"}}]}
    runs = {"value": [{"properties": {"runId": "ca2", "status": "Failed", "task": "nightly-purge", "finishTime": when(hours=-2),
                                      "runErrorMessage": "manifest unknown"}},
                      {"properties": {"runId": "ca1", "status": "Failed", "task": "nightly-purge", "finishTime": when(days=-3)}},
                      {"properties": {"runId": "ca0", "status": "Succeeded", "finishTime": when(days=-4)}}]}
    sections, errors = tab(registry(), gets={"/tasks": tasks, "/runs": runs})
    found = facts_of(sections["Tasks (2 tasks)"])
    assert found["Run ca2 (nightly-purge)"] == ("Failed 2 h ago: manifest unknown", WARNING)
    assert found["Run ca1 (nightly-purge)"] == ("Failed 3 days ago", None)
    assert found["Tasks turned off"] == ("old-build", None)
    assert "s3cret" not in json.dumps(sections) + json.dumps(errors)
    reads = Reads(FakeClient([], {"/tasks": tasks}), registry(), lambda read, empty: read() or empty)
    assert "s3cret" not in json.dumps(registry_details._tasks(reads, REG))  # dropped as read, not only left unshown
    fine = facts_of(tab(registry(), gets={"/runs": {"value": [runs["value"][2]]}})[0]["Tasks (0 tasks)"])
    assert fine == {"Runs": ("none of the last 1 failed (newest 4 days ago)", HEALTHY)}


def test_what_pulls_from_it_says_how_and_an_admin_password_with_the_admin_user_off_is_red():
    server = "shopacr.azurecr.io"
    apps = [{"id": "/x/web", "name": "shop-web", "type": "Microsoft.Web/sites", "mi": True},
            {"id": "/x/old", "name": "shop-old", "type": "Microsoft.Web/sites", "mi": None},
            {"id": "/x/api", "name": "shop-api", "type": "Microsoft.App/containerApps",
             "registries": [{"server": server, "username": "shopacr", "passwordSecretRef": "acr-pw"}]},
            {"id": "/x/job", "name": "shop-job", "type": "Microsoft.App/jobs", "registries": [{"server": server, "identity": "system"}]}]
    held = [{"principal": "kubelet-1", "role": ACRPULL}, {"principal": "kubelet-1", "role": CONTRIB}, {"principal": "someone", "role": ACRPULL}]
    clusters = [{"id": "/x/aks", "name": "shop-aks", "kubelet": "kubelet-1"}, {"id": "/x/aks2", "name": "other-aks", "kubelet": "kubelet-2"}]
    asked = []

    def apps_answer(kql):
        asked.append(kql)
        return apps
    queries = [("microsoft.app/containerapps", apps_answer), ("roleassignments", lambda kql: held),
               ("kubeletidentity", lambda kql: clusters)]
    section = tab(registry(), queries=queries)[0]["What pulls from it (5)"]
    found = facts_of(section)
    assert found == {"shop-aks": ("its kubelet identity holds AcrPull, Contributor", None),
                     "shop-api": ("with the registry's admin password: the admin user is off, so its pulls are refused", CRITICAL),
                     "shop-job": ("with its managed identity", None),
                     "shop-old": ("with a username and password in its settings (not read)", None),
                     "shop-web": ("with its managed identity", None)}
    assert [f["kind"] for f in section["facts"]] == ["AKS cluster", "Container app", "Container Apps job", "Web app", "Web app"]
    assert f'"{server}"' in asked[0]
    admin_on = facts_of(tab(registry(adminUserEnabled=True), queries=queries)[0]["What pulls from it (5)"])
    assert admin_on["shop-api"] == ("with the registry's admin password", None)
    nobody = facts_of(tab(registry())[0]["What pulls from it (0)"])
    assert nobody == {"Apps and clusters": ("none found", None)}


def test_set_up_marks_the_admin_user_and_anonymous_pull_yellow_as_set_up():
    row = registry(adminUserEnabled=True, anonymousPullEnabled=True, policies={
        "retentionPolicy": {"status": "enabled", "days": 7}, "softDeletePolicy": {"status": "disabled"}, "trustPolicy": {"status": "disabled"}})
    section = tab(row)[0]["How it's set up"]
    found = facts_of(section)
    assert found["Admin user"][1] == WARNING and found["Anonymous pull"][1] == WARNING
    assert found["Untagged images"] == ("deleted after 7 days", None) and found["Soft delete"] == ("off", None)
    assert found["Content trust"] == ("off", None)
    assert all(f.get("setting") for f in section["facts"] if f["status"])
    plain = facts_of(tab(registry())[0]["How it's set up"])
    assert plain["Admin user"] == ("off", None) and plain["Untagged images"] == ("kept until someone deletes them", None)
