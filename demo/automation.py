"""The Automation story (`demo-shop-automation`): a nightly runbook whose latest job failed, a webhook-started runbook
never published, a webhook in use expiring soon and one that expired while still called, a schedule ended and one
turned off, and a hybrid worker that stopped checking in."""
from .base import RG, ago, resource, rid

AA_ID = rid(RG, "Microsoft.Automation/automationAccounts", "demo-shop-automation")
RESOURCES = [resource(RG, "Microsoft.Automation/automationAccounts", "demo-shop-automation",
                      properties={"sku": {"name": "Basic"}, "state": "Ok", "publicNetworkAccess": False})]
GROUP = "demo-shop-onprem"


def _child(kind, name, properties):
    return {"id": f"{AA_ID}/{kind}/{name}", "name": name, "properties": properties}


RUNBOOKS = [_child("runbooks", name, {"runbookType": kind, "state": state, "runtimeEnvironment": None})
            for name, kind, state in (("Nightly-Cleanup", "PowerShell", "Published"),
                                      ("Restart-Orders", "PowerShell72", "Published"),
                                      ("Rotate-Keys-V2", "PowerShell", "New"),
                                      ("Monthly-Report", "PowerShell", "Edit"))]
SCHEDULES = [_child("schedules", "nightly-0200", {"isEnabled": True, "frequency": "Day", "interval": 1,
                                                  "nextRun": "2026-12-22T02:00:00-05:00", "timeZone": "America/Toronto",
                                                  "expiryTime": "9999-12-31T23:59:00+00:00"}),
             _child("schedules", "weekly-restart", {"isEnabled": True, "frequency": "Week", "interval": 1,
                                                    "advancedSchedule": {"weekDays": ["Sunday"]},
                                                    "expiryTime": ago(days=12), "nextRun": None}),
             _child("schedules", "weekend-restart", {"isEnabled": False, "frequency": "Day", "interval": 1,
                                                     "expiryTime": "9999-12-31T23:59:00+00:00"}),
             _child("schedules", "spare-hourly", {"isEnabled": True, "frequency": "Hour", "interval": 2,
                                                  "expiryTime": "9999-12-31T23:59:00+00:00"})]
LINKS = [_child("jobSchedules", f"link-{i}", {"schedule": {"name": schedule}, "runbook": {"name": runbook},
                                              "runOn": run_on})
         for i, (schedule, runbook, run_on) in enumerate((("nightly-0200", "Nightly-Cleanup", GROUP),
                                                          ("weekly-restart", "Restart-Orders", None),
                                                          ("weekend-restart", "Restart-Orders", None)))]
WEBHOOKS = [_child("webhooks", name, {"isEnabled": True, "runbook": {"name": runbook}, "expiryTime": expires,
                                      "lastInvokedTime": called,
                                      "uri": f"https://demo.invalid/webhooks?token={name}-secret"})
            for name, runbook, expires, called in (
                ("orders-alert-restart", "Restart-Orders", ago(days=-20), ago(hours=3)),
                ("key-rotation", "Rotate-Keys-V2", ago(days=-300), None),
                ("legacy-deploy-hook", "Restart-Orders", ago(days=4), ago(days=6)))]
JOBS = [{"properties": {"runbook": {"name": runbook}, "status": status, "startTime": started, "runOn": run_on}}
        for runbook, status, started, run_on in (("Nightly-Cleanup", "Failed", ago(hours=20), GROUP),
                                                 ("Nightly-Cleanup", "Failed", ago(days=1, hours=20), GROUP),
                                                 ("Nightly-Cleanup", "Completed", ago(days=2, hours=20), GROUP),
                                                 ("Restart-Orders", "Suspended", ago(days=9), None),
                                                 ("Restart-Orders", "Completed", ago(days=2), None))]
WORKERS = [_child(f"hybridRunbookWorkerGroups/{GROUP}/hybridRunbookWorkers", name,
                  {"workerName": name, "lastSeenDateTime": seen})
           for name, seen in (("onprem-worker-01", ago(minutes=3)), ("onprem-worker-02", ago(days=3)))]


def _jobs(query):
    """The jobs list's $filter, as Azure takes it: a status since a time, or one runbook's jobs (newest first)."""
    wanted = query.get("$filter") or ""
    jobs = sorted(JOBS, key=lambda j: j["properties"]["startTime"], reverse=True)
    if "properties/runbook/name eq" in wanted:
        name = wanted.split("eq '", 1)[1].rstrip("'")
        return [j for j in jobs if j["properties"]["runbook"]["name"] == name]
    if "properties/status eq" in wanted:
        status = wanted.rsplit("eq '", 1)[1].rstrip("'")
        return [j for j in jobs if j["properties"]["status"] == status]
    return jobs


def arm_get(lowered, query):
    base = AA_ID.lower()
    lists = {"runbooks": RUNBOOKS, "schedules": SCHEDULES, "jobschedules": LINKS, "webhooks": WEBHOOKS,
             "certificates": [], "hybridrunbookworkergroups": [_child("hybridRunbookWorkerGroups", GROUP, {})],
             f"hybridrunbookworkergroups/{GROUP}/hybridrunbookworkers": WORKERS}
    if lowered == f"{base}/jobs":
        return {"value": _jobs(query)}
    if lowered.startswith(base + "/") and lowered[len(base) + 1:] in lists:
        return {"value": lists[lowered[len(base) + 1:]]}
    return None
