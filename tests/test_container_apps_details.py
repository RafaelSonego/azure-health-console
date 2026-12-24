"""Container Apps Details: an app's revisions and replicas, requests and resources, why it restarted (its environment's
system logs) and how it's set up; an environment's state, workload profiles and certificates; a job's runs."""
import json
from datetime import datetime, timedelta, timezone

from healthconsole.core.explore import container_app_details, container_env_details, container_logs
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, rid, timed_metrics

ENV = rid("apps", "Microsoft.App/managedEnvironments", "env")
APP = rid("apps", "Microsoft.App/containerApps", "api")
JOB = rid("apps", "Microsoft.App/jobs", "sync")
CODES = ("Requests", "PT5M", "statusCodeCategory eq '*'")
BY_REVISION = ("Requests", "PT1H", "statusCodeCategory eq '5xx' and revisionName eq '*'")
RESTARTS = ("RestartCount", "PT5M", "revisionName eq '*'")
NODES = ("NodeCount", "PT5M", "workloadProfileName eq '*'")
DIMS = {CODES: ("statusCodeCategory",), BY_REVISION: ("revisionName",), RESTARTS: ("revisionName",),
        NODES: ("workloadProfileName",)}
QUIET = [0] * 276  # 23 hours of 5-minute points before the last hour's 12 (13 points fall in the hour)
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "ContainerAppSystemLogs", "enabled": True}]}}]}
COLUMNS = ["app", "rev", "reason", "code", "n", "recent", "seen"]
SECRET = "never-shown-value"


def when(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def revision(name, weight, replicas=1, **state):
    return {"name": name, "properties": {"active": True, "trafficWeight": weight, "replicas": replicas,
                                         "template": {"containers": [{"env": [{"name": "K", "value": SECRET}]}]},
                                         "healthState": "Healthy", "provisioningState": "Provisioned",
                                         "runningState": "Running", **state}}


def replica(*containers):
    return {"name": "r1", "properties": {"createdTime": when(hours=-1), "containers": list(containers)}}


def container(name="api", ready=True, restarts=0, details=None):
    return {"name": name, "ready": ready, "restartCount": restarts, "runningState": "Running" if ready else "Waiting",
            **({"runningStateDetails": details} if details else {})}


def logs(rows):
    return {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in rows]}]}


def app_tab(by_key=None, revisions=None, replicas=None, destination="azure-monitor", log_rows=(), clients=None,
            props=None, diag=SENDS):
    row = {"id": APP, "name": "api", "type": "microsoft.app/containerapps", "location": "canadacentral", "properties": {
        "provisioningState": "Succeeded", "managedEnvironmentId": ENV, "latestRevisionName": "api--v1",
        "latestReadyRevisionName": "api--v1", "template": {"scale": {"minReplicas": 1}},
        "configuration": {"ingress": {"external": True, "targetPort": 8080}}, **(props or {})}}
    gets = {"/replicas": {"value": replicas if replicas is not None else [replica(container())]},
            "/revisions": {"value": revisions if revisions is not None else [revision("api--v1", 100)]},
            "/diagnosticSettings": diag,
            "/providers/Microsoft.Insights/metrics": timed_metrics({CODES: {("2xx",): [100] * 288}} if by_key is None else by_key, DIMS),
            "managedEnvironments/env": {"properties": {"appLogsConfiguration": {"destination": destination}}}}
    return details_tab(row, gets, posts={"/providers/microsoft.insights/logs": logs(log_rows)}, client_out=clients)


def test_revisions_red_only_when_what_serves_traffic_is_down():
    sections, errors = app_tab()
    assert facts_of(sections["Revisions and replicas"]) == {"Revisions": ("1 active revision, every replica ready", HEALTHY)}
    assert errors == []
    shown = facts_of(app_tab(revisions=[revision("api--v1", 100, runningState="Failed"),
                                        revision("api--v0", 0, runningState="Degraded")])[0]["Revisions and replicas"])
    assert shown["Revision api--v1"] == ("failed; gets 100% of its traffic", CRITICAL)
    assert shown["Revision api--v0"] == ("degraded; gets 0% of its traffic", WARNING)
    degraded = app_tab(revisions=[revision("api--v1", 100, runningState="Degraded")])[0]["Revisions and replicas"]
    assert facts_of(degraded)["Revision api--v1"] == ("degraded; gets 100% of its traffic", WARNING)
    unhealthy = app_tab(revisions=[revision("api--v1", 0, healthState="Unhealthy")])[0]["Revisions and replicas"]
    assert facts_of(unhealthy)["Revision api--v1"][1] == WARNING  # no traffic: yellow, not red
    none = app_tab(replicas=[])[0]["Revisions and replicas"]
    assert facts_of(none)["Revision api--v1 replicas"] == ("none running; gets 100% of its traffic", CRITICAL)
    assert none["table"]["rows"] == [["api--v1", "100%", "none running", None, None, None, None, None]]
    zero = app_tab(replicas=[], props={"template": {"scale": {"minReplicas": 0}}})[0]["Revisions and replicas"]
    assert "Revision api--v1 replicas" not in facts_of(zero)  # scaled to zero by its rules: fine


def test_containers_not_ready_and_a_failed_latest_revision():
    some = [replica(container(), container("otel")), replica(container(ready=False, restarts=9, details="CrashLoopBackOff"))]
    shown = facts_of(app_tab(replicas=some)[0]["Revisions and replicas"])
    assert shown["Container api in api--v1"] == ("not ready in 1 of 2 replicas (CrashLoopBackOff); restarted 9 times", WARNING)
    assert "Container otel in api--v1" not in shown
    every = [replica(container(ready=False, details="ImagePullBackOff"))]
    assert facts_of(app_tab(replicas=every)[0]["Revisions and replicas"])["Container api in api--v1"][1] == CRITICAL
    failed = revision("api--v2", 0, provisioningState="Failed", provisioningError="Port 8080 isn't listening.")
    failed["properties"]["active"] = False
    props = {"latestRevisionName": "api--v2"}
    shown = facts_of(app_tab(revisions=[revision("api--v1", 100), failed], props=props)[0]["Revisions and replicas"])
    assert shown["Latest revision"] == ("api--v2 failed to deploy: Port 8080 isn't listening; api--v1 still serves its "
                                        "traffic", WARNING)
    alone = facts_of(app_tab(revisions=[failed], replicas=[], props={**props, "latestReadyRevisionName": None})[0][
        "Revisions and replicas"])
    assert alone["Latest revision"][1] == CRITICAL and alone["Latest revision"][0].endswith("no revision is ready to serve its traffic")
    deploying = revision("api--v2", 0, provisioningState="Provisioning")
    assert facts_of(app_tab(revisions=[revision("api--v1", 100), deploying], props=props)[0]["Revisions and replicas"])[
        "Latest revision"] == ("api--v2 is still deploying", None)
    assert facts_of(app_tab(props={"provisioningState": "Failed"})[0]["Revisions and replicas"])["App"][1] == CRITICAL


def test_a_revisions_template_is_never_shown():
    sections, _ = app_tab(revisions=[revision("api--v1", 100, runningState="Failed")])
    assert SECRET not in json.dumps(sections)
    bare = container_app_details._bare(revision("api--v1", 100))  # dropped as it's read, not only left unshown
    assert "template" not in bare["properties"] and bare["properties"]["trafficWeight"] == 100


def test_requests_restarts_and_resources():
    busy = {CODES: {("2xx",): [1000] * 288, ("5xx",): QUIET + [30] * 12},
            BY_REVISION: {("api--v1",): [360]}, RESTARTS: {("api--v1",): [1] * 20 + [0] * 256 + [0] * 11 + [2]},
            ("MemoryPercentage", "PT5M"): {(): [99] * 200 + [50] * 76 + [96] * 12},
            ("CpuPercentage", "PT5M"): {(): [99] * 200 + [10] * 88}, ("ResponseTime", "PT1H"): {(): [100, 250]}}
    sections, _ = app_tab(busy, log_rows=[])
    shown = facts_of(sections["Requests and resources"])
    assert shown["Server errors (5xx)"] == ("360 in the last hour, 360 in 24 h", WARNING)
    assert shown["Revisions with the most 5xx"] == ("api--v1 360", None)
    assert shown["Restarts"] == ("2 in the last hour, 22 in 24 h", WARNING)
    assert shown["Memory, busiest replica"] == ("96% of its limit in the last hour, 99% over 24 h", CRITICAL)
    assert shown["CPU, busiest replica"] == ("10% of its limit in the last hour, 99% over 24 h", HEALTHY)
    assert shown["Average time, last hour"] == ("250 ms to answer", None)
    assert "Settings → Thresholds → Server errors (5xx)" in sections["Requests and resources"]["note"]
    earlier = {CODES: {("2xx",): [10] * 288, ("5xx",): [40] + [0] * 287}, RESTARTS: {("api--v1",): [3] + [0] * 287}}
    assert facts_of(app_tab(earlier)[0]["Requests and resources"])["Server errors (5xx)"] == (
        "0 in the last hour, 40 in 24 h", None)  # over by now: not coloured
    assert facts_of(app_tab(earlier)[0]["Requests and resources"])["Restarts"] == ("0 in the last hour, 3 in 24 h", None)
    idle = facts_of(app_tab({})[0]["Requests and resources"])
    assert idle == {"Requests": ("none in 24 h: no ingress, or nothing called it", None)}


def test_the_system_logs_are_read_only_when_something_went_wrong():
    clients = []
    assert "Why it restarted or failed" not in app_tab(clients=clients)[0]
    assert not clients[0].posted
    rows = [{"app": "api", "rev": "api--v1", "reason": "ContainerTerminated", "code": "OOMKilled", "n": 4, "recent": 1,
             "seen": when(minutes=-5)},
            {"app": "api", "rev": "api--v1", "reason": "SomethingNew", "code": "", "n": 1, "recent": 0, "seen": when(hours=-3)}]
    broken = [replica(container(ready=False))]
    section = app_tab(replicas=broken, log_rows=rows, clients=clients)[0]["Why it restarted or failed"]
    assert section["table"]["rows"][0][:3] == ["api--v1", "a container stopped: killed for using all its memory",
                                               "the app's own code"]
    assert section["table"]["rows"][1][1:3] == ["SomethingNew", None]  # not described here: Azure's name alone
    assert facts_of(section)["Latest"][0].startswith("a container stopped: killed for using all its memory (api--v1)")
    path, body, _ = clients[1].posted[0]
    assert path.startswith(ENV) and 'where app =~ "api"' in body["query"]  # the environment holds its apps' events
    nowhere = app_tab(replicas=broken, destination="none")[0]["Why it restarted or failed"]
    assert facts_of(nowhere)["Logs"][0].startswith("not kept")
    unsent = app_tab(replicas=broken, diag={"value": []})[0]["Why it restarted or failed"]
    assert facts_of(unsent)["Logs"][0] == f"not sent: {container_logs.NOT_SENT}"
    classic = app_tab(replicas=broken, destination="log-analytics")[0]["Why it restarted or failed"]
    assert "may not link its events" in facts_of(classic)["Azure's events"][0]
    assert facts_of(app_tab(replicas=broken)[0]["Why it restarted or failed"])["Azure's events"][0].startswith("none in 24 h")
    only_5xx = {CODES: {("2xx",): [100] * 288, ("5xx",): [1] + [0] * 287}}
    assert "Why it restarted or failed" in app_tab(only_5xx)[0]  # a 5xx alone is reason to look
    direct = app_tab(replicas=broken, destination="log-analytics", diag={"value": []}, log_rows=rows)[0]
    assert direct["Why it restarted or failed"]["table"]["rows"]  # sent straight to a workspace: no diagnostic setting


def test_reason_words_and_the_query():
    assert container_logs.reason_words("BackOff", "137")[0].endswith(": killed: out of memory, or stopped by Azure")
    assert container_logs.reason_words("ImagePullBackOff") == (
        "its image couldn't be pulled: a wrong name or tag, or no access to the registry", "how it's set up")
    assert container_logs.reason_words("Killing", "2")[0].endswith(": exit code 2")
    assert 'app =~ "o\'brien"' in container_logs.query(app="o'brien")
    assert 'app =~ "a\\"b\\\\"' in container_logs.query(app='a"b\\')
    assert 'job =~ "sync" or app =~ "sync"' in container_logs.query(job="sync")
    assert "| where true" in container_logs.query()
    assert "ContainerAppConsoleLogs" not in container_logs.QUERY  # never the app's own output


def test_how_an_app_is_set_up():
    setup = lambda props: facts_of(app_tab(props=props)[0]["How it's set up"])  # noqa: E731
    shown = setup({"configuration": {"ingress": {"external": True, "targetPort": 80, "allowInsecure": True,
                                                 "ipSecurityRestrictions": [{"action": "Allow"}, {"action": "Deny"}]},
                                     "activeRevisionsMode": "Multiple",
                                     "registries": [{"server": "acr.example", "passwordSecretRef": "pw"}]},
                   "template": {"containers": [{"name": "api", "image": "acr.example/api:1", "resources": {"cpu": 0.5, "memory": "1Gi"},
                                                "probes": [{"type": "Readiness"}, {"type": "Liveness"}]},
                                               {"name": "side", "image": "side:2"}]}})
    assert shown["Ingress"] == ("public (from the internet), to port 80; plain HTTP is accepted too", WARNING)
    assert shown["Address rules"][0] == "2: 1 allow, 1 deny; any address not allowed is refused"
    assert shown["Revisions"][0].startswith("side by side")
    assert shown["Container api"][0] == "acr.example/api:1; 0.5 CPU, 1Gi; probes: liveness, readiness"
    assert shown["Container side"][0].endswith("no probes of its own: Azure's default checks see only the port open")
    assert shown["Registry"][0] == "acr.example, with a user name and a password kept as a secret"
    section = app_tab(props={"configuration": {"ingress": {"external": True, "allowInsecure": True}}})[0]["How it's set up"]
    assert section["facts"][0]["setting"] is True  # how it's set up: Overview leaves it out
    tcp = setup({"configuration": {"ingress": {"external": False, "transport": "tcp", "exposedPort": 5432, "targetPort": 1}}})
    assert tcp["Ingress"] == ("only from inside its environment, to port 5432 over TCP", None)
    worker = setup({"configuration": {"registries": [{"server": "acr.example", "identity": "system"}]},
                    "template": {"containers": [{"name": "w", "image": "w:1"}]}})
    assert worker["Ingress"][0].startswith("none") and worker["Container w"][0].endswith("Azure restarts it only when it exits")
    assert worker["Registry"][0] == "acr.example, with a managed identity"
    assert setup({})["Registry"][0].startswith("none set")


def env_tab(props=None, nodes=None, certificates=(), managed=(), log_rows=()):
    row = {"id": ENV, "name": "env", "type": "microsoft.app/managedenvironments", "location": "canadacentral",
           "properties": {"provisioningState": "Succeeded", "appLogsConfiguration": {"destination": "azure-monitor"},
                          **(props or {})}}
    gets = {"/managedCertificates": {"value": list(managed)}, "/certificates": {"value": list(certificates)},
            "/diagnosticSettings": SENDS,
            "/providers/Microsoft.Insights/metrics": timed_metrics({NODES: nodes or {}}, DIMS)}
    return details_tab(row, gets, posts={"/providers/microsoft.insights/logs": logs(log_rows)})


def test_an_environments_state_logs_and_profiles():
    sections, errors = env_tab()
    assert facts_of(sections["Environment"])["Logs"] == ("sent through its diagnostic settings", None) and errors == []
    assert "Workload profiles" not in sections
    failed = facts_of(env_tab({"provisioningState": "UpgradeFailed", "deploymentErrors": "quota"})[0]["Environment"])
    assert failed["State"] == ("its upgrade failed: quota", CRITICAL)
    assert facts_of(env_tab({"provisioningState": "ScheduledForDelete"})[0]["Environment"])["State"][1] == WARNING
    nowhere = env_tab({"appLogsConfiguration": {}})[0]
    assert [f.get("setting") for f in nowhere["Environment"]["facts"] if f["label"] == "Logs"] == [True]
    assert facts_of(nowhere["Which apps restarted or failed, and why"])["Logs"][0].startswith("not kept")
    profiles = {"workloadProfiles": [{"name": "Consumption", "workloadProfileType": "Consumption"},
                                     {"name": "big", "workloadProfileType": "D4", "minimumCount": 1, "maximumCount": 3}]}
    full = env_tab(profiles, {("big",): [3] * 12 + [1] * 264 + [3] * 12})[0]["Workload profiles"]
    assert facts_of(full) == {"Profile big": ("at its maximum of 3 nodes in the last hour: new replicas wait for room", WARNING)}
    assert full["table"]["rows"] == [["Consumption", "Consumption (serverless)", None, "as needed"], ["big", "D4", "3", "1–3"]]
    earlier = env_tab(profiles, {("big",): [3] * 12 + [2] * 276})[0]["Workload profiles"]  # at the top only earlier
    assert facts_of(earlier) == {"Nodes": ("every profile has room to grow", HEALTHY)}


def test_an_environments_certificates():
    own = [{"name": "a", "properties": {"subjectName": "a.example", "expirationDate": when(days=10), "valid": True}},
           {"name": "b", "properties": {"subjectName": "b.example", "expirationDate": when(days=200), "valid": False}},
           {"name": "c", "properties": {"subjectName": "c.example", "expirationDate": when(days=100), "valid": True}}]
    managed = [{"name": "m", "properties": {"subjectName": "m.example", "provisioningState": "Failed", "error": "no TXT."}},
               {"name": "n", "properties": {"subjectName": "n.example", "provisioningState": "Pending"}}]
    section = env_tab(certificates=own, managed=managed)[0]["Certificates"]
    shown = facts_of(section)
    assert shown["Certificate a.example"][1] == WARNING
    assert shown["Certificate b.example"] == ("Azure says it isn't valid: callers using it are refused", CRITICAL)
    assert "Certificate c.example" not in shown and "Certificate n.example" not in shown
    assert shown["Certificate m.example"] == ("Azure couldn't issue it: no TXT; callers to m.example get no valid "
                                              "certificate until it is", WARNING)
    assert [r[0] for r in section["table"]["rows"]] == ["a.example", "c.example", "b.example", "m.example", "n.example"]
    assert section["table"]["rows"][4][2] == "being issued"
    fine = facts_of(env_tab(certificates=own[2:])[0]["Certificates"])
    assert fine == {"Expiry": ("nothing expires within 30 days or failed to be issued (1 certificate)", HEALTHY)}
    assert facts_of(env_tab()[0]["Certificates"]) == {"Certificates": ("none: its apps answer on Azure's own names", None)}


def run(name, status, hours_ago, minutes=3, **more):
    return {"name": name, "properties": {"status": status, "startTime": when(hours=-hours_ago),
                                         "endTime": when(hours=-hours_ago, minutes=minutes) if status != "Running" else None,
                                         **more}}


def job_tab(runs, props=None, clients=None, log_rows=()):
    row = {"id": JOB, "name": "sync", "type": "microsoft.app/jobs", "location": "canadacentral", "properties": {
        "provisioningState": "Succeeded", "environmentId": ENV, "configuration": {
            "triggerType": "Schedule", "scheduleTriggerConfig": {"cronExpression": "0 * * * *"}, "replicaTimeout": 600,
            "replicaRetryLimit": 2}, **(props or {})}}
    gets = {"/executions": {"value": runs}, "/diagnosticSettings": SENDS,
            "managedEnvironments/env": {"properties": {"appLogsConfiguration": {"destination": "azure-monitor"}}}}
    return details_tab(row, gets, posts={"/providers/microsoft.insights/logs": logs(log_rows)}, client_out=clients)


def test_a_jobs_runs():
    clients = []
    exits = {"detailedStatus": {"replicas": [{"containers": [{"code": 137}, {"code": 0}]}]}}
    runs = [run("r3", "Failed", 0.5, reason="BackoffLimitExceeded", **exits), run("r2", "Succeeded", 1.5),
            run("r1", "Failed", 2.5, message="Image not found"), run("old", "Failed", 30)]
    sections, errors = job_tab(runs, clients=clients)
    shown = facts_of(sections["Runs"])
    assert shown["Starts"] == ("on a schedule: every hour at minute 0 (UTC; 0 * * * *)", None)
    words = container_env_details.cron_words
    assert [words(c) for c in ("*/15 * * * *", "30 2 * * *", "0 9 * * 1-5", "nonsense", None)] == [
        "every 15 minutes", "every day at 02:30", "as set", "as set", "as set"]
    assert shown["Limits"] == ("each run may take 600 s; a failed one is retried 2 times", None)
    assert shown["Latest run"][1] == CRITICAL and shown["Latest run"][0].endswith(
        "a run failed after all its retries (killed: out of memory, or stopped by Azure)")
    assert shown["Runs in 24 h"] == ("3, 2 failed", None)  # the one 30 h ago is outside the day
    assert [r[0] for r in sections["Runs"]["table"]["rows"]] == ["r3", "r2", "r1"]
    assert sections["Runs"]["table"]["rows"][2][4] == "Image not found" and errors == []
    assert 'where job =~ "sync" or app =~ "sync"' in clients[0].posted[0][1]["query"]
    assert "Why its runs failed" in sections
    recovered = job_tab([run("r2", "Succeeded", 0.5), run("r1", "Failed", 2)], clients=clients)[0]
    assert facts_of(recovered["Runs"])["Runs in 24 h"] == ("2, 1 failed; the latest succeeded", None)
    assert "Latest run" not in facts_of(recovered["Runs"])
    fine = job_tab([run("r1", "Succeeded", 1)], clients=clients)[0]
    assert "Why its runs failed" not in fine and len(clients[-1].posted) == 0
    stuck = facts_of(job_tab([run("r1", "Running", 1)])[0]["Runs"])
    assert stuck["Latest run"][1] == WARNING and "past its 600 s limit" in stuck["Latest run"][0]
    assert facts_of(job_tab([run("r1", "Running", 0.05)])[0]["Runs"]).get("Latest run") is None
    paused = facts_of(job_tab([], {"runningState": "Suspended"})[0]["Runs"])
    assert paused["Job"][0].startswith("suspended") and paused["Runs in 24 h"] == ("none", None)
    assert facts_of(job_tab([], {"configuration": {"triggerType": "Event"}})[0]["Runs"])["Starts"][0].startswith("on events")
    assert job_tab([])[0]["How it's set up"]["facts"][0]["label"] == "Registry"  # a job has no ingress or revisions
