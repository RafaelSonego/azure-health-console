"""The Container Apps story: `demo-shop-api` runs revision v7 with one replica crash-looping (killed at its memory
limit, the system logs say), its v8 failed to deploy, memory at 97% and plain HTTP accepted; its environment's
dedicated profile is at its maximum, a certificate is due in 20 days and a managed one couldn't be issued; the
hourly `demo-shop-sync` job's latest run failed."""

from .base import RG, log_table, metric_payload, resource, rid, sends_logs, when

APPS_ENV_ID = rid(RG, "Microsoft.App/managedEnvironments", "demo-shop-apps-env")
APP_ID = rid(RG, "Microsoft.App/containerApps", "demo-shop-api")
JOB_ID = rid(RG, "Microsoft.App/jobs", "demo-shop-sync")


IMAGE = "demoshopacr.azurecr.io/shop/api"
RESOURCES = [
    resource(RG, "Microsoft.App/managedEnvironments", "demo-shop-apps-env", properties={
        "provisioningState": "Succeeded", "zoneRedundant": False, "infrastructureResourceGroup": "ME_demo-shop-apps-env",
        "appLogsConfiguration": {"destination": "azure-monitor"},
        "workloadProfiles": [{"name": "Consumption", "workloadProfileType": "Consumption"},
                             {"name": "dedicated", "workloadProfileType": "D4", "minimumCount": 1, "maximumCount": 3}]}),
    resource(RG, "Microsoft.App/containerApps", "demo-shop-api", properties={
        "provisioningState": "Succeeded", "runningStatus": "Running", "managedEnvironmentId": APPS_ENV_ID,
        "workloadProfileName": "dedicated", "latestRevisionName": "demo-shop-api--v8", "latestReadyRevisionName": "demo-shop-api--v7",
        "configuration": {"activeRevisionsMode": "Single", "secrets": [{"name": "bus-connection"}],
                          "ingress": {"external": True, "targetPort": 8080, "transport": "auto", "allowInsecure": True},
                          "registries": [{"server": "demoshopacr.azurecr.io", "identity": "system"}]},
        "template": {"containers": [
            {"name": "api", "image": f"{IMAGE}:1.8.2", "resources": {"cpu": 0.5, "memory": "1Gi"},
             "env": [{"name": "SHOP_MODE", "value": "never-shown"}],
             "probes": [{"type": "Liveness", "httpGet": {"path": "/healthz", "port": 8080}},
                        {"type": "Readiness", "httpGet": {"path": "/ready", "port": 8080}}]},
            {"name": "otel", "image": "otel/opentelemetry-collector:0.120.0", "resources": {"cpu": 0.25, "memory": "0.5Gi"}}],
            "scale": {"minReplicas": 1, "maxReplicas": 10, "rules": [
                {"name": "http-load", "http": {"metadata": {"concurrentRequests": "50"}}},
                {"name": "orders-queue", "custom": {"type": "azure-servicebus", "metadata": {"queueName": "orders", "messageCount": "100"},
                                                    "auth": [{"secretRef": "bus-connection", "triggerParameter": "connection"}]}}]}}}),
    resource(RG, "Microsoft.App/jobs", "demo-shop-sync", properties={
        "provisioningState": "Succeeded", "runningState": "Ready", "environmentId": APPS_ENV_ID,
        "configuration": {"triggerType": "Schedule", "scheduleTriggerConfig": {"cronExpression": "0 * * * *"},
                          "replicaTimeout": 900, "replicaRetryLimit": 1,
                          "registries": [{"server": "demoshopacr.azurecr.io", "username": "demoshopacr",
                                          "passwordSecretRef": "acr-password"}]},
        "template": {"containers": [{"name": "sync", "image": "demoshopacr.azurecr.io/shop/sync:2.3.0",
                                     "resources": {"cpu": 0.25, "memory": "0.5Gi"}}]}}),
]


def _revision(name, created, weight, active, replicas, **state):
    return {"name": f"demo-shop-api--{name}", "properties": {
        "createdTime": created, "active": active, "trafficWeight": weight, "replicas": replicas,
        "template": {"containers": [{"name": "api", "env": [{"name": "SHOP_MODE", "value": "never-shown"}]}]},
        "healthState": "Healthy", "provisioningState": "Provisioned", "runningState": "Running", **state}}


REVISIONS = [_revision("v6", when(days=-9), 0, False, 0, runningState="Stopped"),
             _revision("v7", when(days=-2), 100, True, 2),
             _revision("v8", when(minutes=-40), 0, False, 0, healthState="None", provisioningState="Failed",
                       runningState="Failed", provisioningError="The TargetPort 8080 does not match the listening port 3000.")]


def _container(name, ready, restarts, state="Running", details=None):
    return {"name": name, "ready": ready, "started": ready, "restartCount": restarts, "runningState": state,
            **({"runningStateDetails": details} if details else {})}


REPLICAS = [{"name": "demo-shop-api--v7-5c9f8-abcde", "properties": {"createdTime": when(days=-2), "runningState": "Running",
                                                                     "containers": [_container("api", True, 0), _container("otel", True, 0)]}},
            {"name": "demo-shop-api--v7-5c9f8-fghij", "properties": {"createdTime": when(hours=-5), "runningState": "NotRunning",
                                                                     "containers": [_container("api", False, 14, "Waiting", "CrashLoopBackOff"),
                                                                                    _container("otel", True, 0)]}}]
DAY = 288
APP_FIVE = {"Requests": {(("statusCodeCategory", "2xx"),): [600] * DAY, (("statusCodeCategory", "4xx"),): [8] * DAY,
                         (("statusCodeCategory", "5xx"),): [0] * 230 + [2] * 46 + [30] * 12},
            "RestartCount": {(("revisionName", "demo-shop-api--v7"),): [0] * 260 + [1] * 16 + [0, 1] * 6},
            "CpuPercentage": {"": [30] * 276 + [45] * 12}, "MemoryPercentage": {"": [60] * 270 + [80] * 6 + [97] * 12}}
APP_HOURLY = {"Requests": {(("revisionName", "demo-shop-api--v7"),): [0] * 19 + [23] * 4 + [360]},
              "ResponseTime": {"": [120] * 23 + [480]}}
RUNS = [{"name": f"demo-shop-sync-{i:04d}", "properties": {
    "status": "Failed" if i in (0, 7, 15) else "Succeeded", "startTime": when(hours=-i, minutes=-2),
    "endTime": when(hours=-i, minutes=1 if i in (0, 7, 15) else 4),
    **({"reason": "BackoffLimitExceeded", "detailedStatus": {"replicas": [{"name": "r", "containers": [{"name": "sync", "code": 1}]}]}}
       if i in (0, 7, 15) else {})}} for i in range(24)]
CERTIFICATES = [{"name": "shop-api-cert", "properties": {"subjectName": "api.shop.contoso.example", "expirationDate": when(days=20),
                                                         "valid": True, "provisioningState": "Succeeded"}}]
MANAGED = [{"name": "status-managed", "properties": {"subjectName": "status.shop.contoso.example", "provisioningState": "Failed",
                                                     "error": "The TXT record for status.shop.contoso.example wasn't found."}}]
LOGS = [{"app": "demo-shop-api", "rev": "demo-shop-api--v7", "reason": "ContainerTerminated", "code": "OOMKilled", "n": 14,
         "recent": 6, "seen": when(minutes=-3)},
        {"app": "demo-shop-api", "rev": "demo-shop-api--v7", "reason": "BackOff", "code": "", "n": 31, "recent": 12,
         "seen": when(minutes=-2)},
        {"app": "demo-shop-api", "rev": "demo-shop-api--v8", "reason": "ProbeFailed", "code": "", "n": 9, "recent": 9,
         "seen": when(minutes=-38)},
        {"app": "demo-shop-sync", "rev": "", "reason": "ContainerTerminated", "code": "1", "n": 3, "recent": 1,
         "seen": when(minutes=-1)}]
LOG_COLUMNS = ["app", "rev", "reason", "code", "n", "recent", "seen"]


def _app_metrics(query):
    name = query.get("metricnames")
    found = (APP_HOURLY if query.get("interval") == "PT1H" else APP_FIVE).get(name)
    return metric_payload(name, query, found or {})


def arm_get(lowered, query):
    """The app's, environment's and job's reads, or None."""
    app, env, job = APP_ID.lower(), APPS_ENV_ID.lower(), JOB_ID.lower()
    answers = {f"{app}/providers/microsoft.insights/metrics": lambda: _app_metrics(query),
               f"{app}/revisions": lambda: {"value": REVISIONS},
               f"{app}/revisions/demo-shop-api--v7/replicas": lambda: {"value": REPLICAS},
               env: lambda: next(r for r in RESOURCES if r["id"].lower() == env),
               f"{env}/providers/microsoft.insights/metrics": lambda: metric_payload(
                   "NodeCount", query, {(("workloadProfileName", "dedicated"),): [1] * 276 + [2] * 6 + [3] * 6}),
               f"{env}/certificates": lambda: {"value": CERTIFICATES},
               f"{env}/managedcertificates": lambda: {"value": MANAGED},
               f"{env}/providers/microsoft.insights/diagnosticsettings": lambda: sends_logs("ContainerAppSystemLogs"),
               f"{job}/executions": lambda: {"value": RUNS},
               **{f"{app}/revisions/{r['name'].lower()}": lambda r=r: r for r in REVISIONS}}
    found = answers.get(lowered)
    return found() if found else None


def logs(body):
    """The environment's system events the query asks for: one app's, one job's or all."""
    text = (body or {}).get("query") or ""
    app = "demo-shop-api" if 'app =~ "demo-shop-api"' in text else "demo-shop-sync" if 'job =~ "demo-shop-sync"' in text else None
    rows = [r for r in LOGS if app is None or r["app"] == app]
    return log_table(LOG_COLUMNS, rows)
