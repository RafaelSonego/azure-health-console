"""An Automation account's Details: what can't run, what failed and is still failing, which schedules and webhooks
stopped or are about to stop starting runbooks, and whether hybrid workers check in."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.arm import ArmError
from healthconsole.core.explore.automation_details import _every
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.test_monitoring_details import rid, tab

ACCOUNT = rid("Microsoft.Automation/automationAccounts", "ops-aa")
NOW = datetime.now(timezone.utc)


def at(**delta):
    return (NOW - timedelta(**delta)).isoformat()


def account():
    return {"id": ACCOUNT, "name": "ops-aa", "type": "microsoft.automation/automationaccounts", "properties": {}}


def item(name, **properties):
    return {"name": name, "properties": properties}


def job(runbook, status, **delta):
    return {"properties": {"runbook": {"name": runbook}, "status": status, "startTime": at(**delta)}}


def read(runbooks=(), schedules=(), links=(), hooks=(), jobs=(), groups=(), workers=()):
    """The account's Details, with the jobs list answering its $filter the way Azure does (newest first)."""
    def jobs_for(params):
        wanted = (params or {}).get("$filter", "")
        ordered = sorted(jobs, key=lambda j: j["properties"]["startTime"], reverse=True)
        value = wanted.rsplit("eq '", 1)[1].rstrip("'")
        key = "runbook" if "runbook/name" in wanted else "status"
        return {"value": [j for j in ordered if (j["properties"]["runbook"]["name"] if key == "runbook"
                                                 else j["properties"]["status"]) == value]}
    return tab(account(), gets={"/hybridRunbookWorkers": {"value": list(workers)},
                                "/hybridRunbookWorkerGroups": {"value": list(groups)},
                                "/runbooks": {"value": list(runbooks)}, "/schedules": {"value": list(schedules)},
                                "/jobSchedules": {"value": list(links)}, "/webhooks": {"value": list(hooks)},
                                "/certificates": {"value": []}, "/jobs": jobs if callable(jobs) else jobs_for})


def test_a_runbook_still_failing_is_yellow_and_one_that_recovered_is_plain():
    found = read(jobs=[job("nightly", "Failed", hours=2), job("nightly", "Completed", hours=1),
                       job("nightly", "Failed", days=3), job("restart", "Suspended", days=9),
                       job("restart", "Completed", days=2), job("report", "Failed", days=5)])
    jobs = found["Jobs that failed, last 30 days (4)"]
    assert jobs["nightly"] == ("2 jobs failed, the latest 2 h ago; it fails on and off: its latest job, 60 min ago, "
                               "completed, but 1 failed in the last 24 h", WARNING)
    assert jobs["restart"] == ("1 job suspended, the latest 9 days ago; its latest job, 2 days ago, completed", None)
    assert jobs["report"] == ("1 job failed, the latest 5 days ago; its latest job failed too", WARNING)
    assert list(jobs) == ["nightly", "report", "restart"]
    assert read()["Jobs that failed, last 30 days"] == {"Failed jobs": ("none in 30 days", HEALTHY)}


def test_jobs_azure_refuses_to_list_say_so_instead_of_none():
    def refused(params):
        raise ArmError("Azure returned 500: busy", 500)
    assert read(jobs=refused)["Jobs that failed, last 30 days"] == {"Jobs": ("not readable", None)}


def test_a_runbook_never_published_is_yellow_only_when_something_starts_it():
    found = read(runbooks=[item("rotate", state="New", runbookType="PowerShell"),
                           item("idea", state="New", runbookType="Python3"),
                           item("live", state="Published", runbookType="PowerShell72"),
                           item("tweak", state="Edit", runbookType="PowerShell")],
                 hooks=[item("rotate-hook", isEnabled=True, runbook={"name": "rotate"}, expiryTime=at(days=-200))])
    runbooks = found["Runbooks (4)"]
    assert runbooks["rotate"] == ("never published, yet webhook rotate-hook starts it: Azure has nothing to run, so "
                                  "each start fails", WARNING)
    assert runbooks["Never published"] == ("1, drafts nothing starts: idea", None)
    assert runbooks["Changes not published"][0] == "1, which still run their published version: tweak"
    assert runbooks["Runtimes"][0].startswith("PowerShell 5.1: 2, Python 3.8: 1, PowerShell 7.2: 1. Check whether any "
                                              "was retired in Microsoft's Azure Automation runtime retirement list")
    assert runbooks["Runtimes"][1] == "info"
    assert runbooks["No schedule or webhook"][0].endswith(": live")


def test_a_webhook_is_coloured_by_its_expiry_only_while_something_calls_it():
    hooks = [item("in-use", isEnabled=True, runbook={"name": "r"}, expiryTime=at(days=-10), lastInvokedTime=at(hours=1)),
             item("forgotten", isEnabled=True, runbook={"name": "r"}, expiryTime=at(days=-10),
                  lastInvokedTime=at(days=300)),
             item("broke", isEnabled=True, runbook={"name": "r"}, expiryTime=at(days=2), lastInvokedTime=at(days=5)),
             item("long-gone", isEnabled=True, runbook={"name": "r"}, expiryTime=at(days=200)),
             item("off", isEnabled=False, runbook={"name": "r"}, expiryTime=at(days=-10), lastInvokedTime=at(hours=1)),
             item("fine", isEnabled=True, runbook={"name": "r"}, expiryTime=at(days=-300), lastInvokedTime=at(hours=1),
                  uri="https://example.invoke/webhooks?token=secret-value")]
    found = read(hooks=hooks)["Webhooks (6)"]
    assert found["in-use"][1] == WARNING and found["in-use"][0].endswith("; last called 60 min ago")
    assert found["forgotten"][1] is None and found["long-gone"] == ("starts r; expired on "
                                                                    f"{at(days=200)[:10]}; never called", None)
    assert found["broke"] == (f"starts r; expired on {at(days=2)[:10]}: calls to it fail; last called 5 days ago",
                              CRITICAL)
    assert found["off"] == ("starts r; off: calls to it are refused; last called 60 min ago", None)
    assert found["fine"][1] == HEALTHY and "secret-value" not in str(found)
    assert list(found)[:2] == ["broke", "in-use"]


def test_a_schedule_that_ended_is_off_or_is_gone_says_the_runbook_no_longer_runs_on_it():
    found = read(schedules=[item("ended", isEnabled=True, frequency="Day", expiryTime=at(days=1)),
                            item("paused", isEnabled=False, frequency="Day", expiryTime=at(days=-900)),
                            item("nightly", isEnabled=True, frequency="Day", interval=1, expiryTime=at(days=-900),
                                 nextRun="2027-01-01T02:00:00-05:00", timeZone="America/Toronto"),
                            item("spare", isEnabled=True, frequency="Hour", expiryTime=at(days=-900))],
                 links=[item(f"l{i}", schedule={"name": s}, runbook={"name": "r"})
                        for i, s in enumerate(("ended", "paused", "nightly", "deleted"))])
    schedules = found["Schedules (4 links to runbooks)"]
    assert schedules["ended → r"] == (f"ended on {at(days=1)[:10]}: r no longer runs on it", WARNING)
    assert schedules["paused → r"] == ("off: r doesn't run on it", WARNING)
    assert schedules["deleted → r"][1] == WARNING
    assert schedules["nightly → r"] == ("every day, next 2027-01-01 02:00 (America/Toronto)", None)
    assert schedules["Schedules that start nothing"] == ("1: spare", None)


def test_schedules_say_how_often_in_words():
    assert _every({"frequency": "Hour", "interval": 2}) == "every 2 hours"
    assert _every({"frequency": "Week", "interval": 1, "advancedSchedule": {"weekDays": ["Monday", "Friday"]}}) == \
        "every week on Mon, Fri"
    assert _every({"frequency": "Month", "interval": 1, "advancedSchedule": {"monthDays": [1, 15]}}) == \
        "every month on day 1, 15"
    assert _every({"frequency": "OneTime"}) == "once"


def test_a_hybrid_worker_group_with_nobody_checking_in_is_red_when_jobs_are_sent_there():
    group = item("onprem")
    group["id"] = f"{ACCOUNT}/hybridRunbookWorkerGroups/onprem"
    sent = [item("l0", schedule={"name": "s"}, runbook={"name": "r"}, runOn="onprem")]
    silent = [item("w1", workerName="w1", lastSeenDateTime=at(days=2))]
    assert read(groups=[group], links=sent, workers=silent)["Hybrid worker groups (1)"]["onprem"] == (
        "1 machine, the latest check-in 2 days ago: none checking in, so jobs sent here don't run", CRITICAL)
    assert read(groups=[group], workers=silent)["Hybrid worker groups (1)"]["onprem"][1] == WARNING
    assert read(groups=[group], links=sent)["Hybrid worker groups (1)"]["onprem"] == (
        "no machines: jobs sent here wait and never run", CRITICAL)
    mixed = silent + [item("w2", workerName="w2", lastSeenDateTime=at(minutes=4))]
    assert read(groups=[group], workers=mixed)["Hybrid worker groups (1)"]["onprem"] == (
        "2 machines, the latest check-in 4 min ago; not checking in: w1", WARNING)
