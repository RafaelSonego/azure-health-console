"""A Recovery Services vault's Details: a failed backup is red with Azure's reason, one older than its policy allows is
yellow, a stopped one is plain; failed jobs red; Site Recovery as Azure rates it, with "no test failover" alone kept
plain; firing alerts listed without colour (Overview already counts them); soft delete off yellow as a setting."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import details_tab, facts_of, rid

RSV = rid("backup", "Microsoft.RecoveryServices/vaults", "shop-rsv")
POLICY = {"message": "An invalid policy is configured on the VM which is preventing Snapshot operation.",
          "recommendations": ["Please correct the policy and retry the operation."]}
DRILL = {"errorCategory": "TestFailover", "errorLevel": "Warning", "errorMessage": "No successful test failover"}


def when(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def vault(**props):
    return {"id": RSV, "name": "shop-rsv", "type": "microsoft.recoveryservices/vaults", "location": "canadacentral",
            "properties": {"redundancySettings": {"standardTierStorageRedundancy": "GeoRedundant", "crossRegionRestore": "Disabled"},
                           "securitySettings": {"softDeleteSettings": {"softDeleteState": "Enabled", "softDeleteRetentionPeriodInDays": 14,
                                                                       "enhancedSecurityState": "Enabled"}}, **props}}


def item(name, **props):
    return {"name": name, "properties": {"friendlyName": name, "protectionState": "Protected", "policyName": "daily",
                                         "rpoWarningThresholdInPrimaryRegion": "1.12:00:00", **props}}


def machine(name, health, errors, rpo=600):
    return {"properties": {"friendlyName": name, "replicationHealth": health, "primaryFabricFriendlyName": "Canada Central",
                           "recoveryFabricFriendlyName": "Canada East", "healthErrors": errors,
                           "providerSpecificDetails": {"rpoInSeconds": rpo}}}


def tab(row=None, items=(), jobs=(), machines=(), alerts=(), refuse=False):
    def answer(rows):
        def read(kql):
            if refuse:
                from healthconsole.core.arm import AccessDenied
                raise AccessDenied("needs Reader")
            return list(rows)
        return read
    queries = [("replicationprotecteditems", answer(machines)), ("backupjobs", answer(jobs)),
               ("protecteditems", answer(items)), ("AlertsManagementResources", answer(alerts))]
    return details_tab(row or vault(), {}, queries=queries)[0]


def test_failed_backups_are_red_with_why_old_ones_yellow_stopped_ones_plain():
    items = [item("web-vm", lastBackupStatus="Completed", healthStatus="Passed", lastBackupTime=when(hours=-5)),
             item("sql-vm", lastBackupStatus="Failed", healthStatus="ActionRequired", lastBackupTime=when(days=-20),
                  healthDetails=[POLICY]),
             item("jump", lastBackupStatus="Completed", healthStatus="Passed", lastBackupTime=when(days=-3)),
             item("old-vm", protectionState="ProtectionStopped", lastBackupStatus="Failed", healthStatus="ActionRequired",
                  lastBackupTime=when(days=-400))]
    section = tab(items=items)["Backups (4 protected items)"]
    found = facts_of(section)
    assert found["sql-vm"][1] == CRITICAL and found["sql-vm"][0].startswith("failed, last backup 20 days ago: An invalid policy")
    assert found["sql-vm"][0].endswith("Please correct the policy and retry the operation.")
    assert found["jump"] == ("last backup 3 days ago, older than its policy allows (36 hours)", WARNING)
    assert found["web-vm"] == ("last backup 5 h ago, policy daily", HEALTHY)
    assert found["old-vm"][1] is None and found["old-vm"][0].startswith("backup stopped, its data kept")
    assert [f["label"] for f in section["facts"]] == ["sql-vm", "jump", "old-vm", "web-vm"]
    assert facts_of(tab()["Backups (0 protected items)"]) == {"Protected items": ("none", None)}


def test_failed_jobs_are_red_and_a_quiet_day_is_green():
    jobs = [{"properties": {"operation": "Backup", "status": "Failed", "entityFriendlyName": "sql-vm",
                            "errorDetails": [{"errorString": "Snapshot blocked"}]}},
            {"properties": {"operation": "Restore", "status": "CompletedWithWarnings", "entityFriendlyName": "web-vm"}},
            {"properties": {"operation": "Backup", "status": "Completed", "entityFriendlyName": "web-vm"}}]
    found = facts_of(tab(jobs=jobs)["Backup jobs, last 24 hours"])
    assert found == {"Backup sql-vm": ("Failed: Snapshot blocked", CRITICAL),
                     "Restore web-vm": ("CompletedWithWarnings", WARNING)}
    assert facts_of(tab(jobs=jobs[2:])["Backup jobs, last 24 hours"]) == {"Jobs": ("1 job, none failed", HEALTHY)}


def test_site_recovery_follows_azure_but_no_test_failover_alone_stays_plain():
    machines = [machine("app-vm", "Critical", [DRILL, {"errorCategory": "Replication", "errorLevel": "Error",
                                                       "errorMessage": "Resynchronization required.\nMore text"}], rpo=7200),
                machine("db-vm", "Critical", [DRILL]),
                machine("web-vm", "Warning", [{"errorCategory": "Agent", "errorLevel": "Warning", "errorMessage": "agent old"}])]
    section = tab(machines=machines)["Site Recovery (3 replicated machines)"]
    found = facts_of(section)
    assert found["app-vm"] == ("Critical, Canada Central to Canada East, newest recovery point 2 h ago: "
                               "Resynchronization required.", CRITICAL)
    assert found["db-vm"][1] == HEALTHY  # Azure says Critical only for the missing drill
    assert found["web-vm"] == ("Warning, Canada Central to Canada East, newest recovery point 10 min ago", WARNING)  # its warning-level message stays out
    assert found["Test failover"] == ("none in the last 180 days on 2 machines: nobody has checked they start in the other "
                                      "region", None)
    assert facts_of(tab()["Site Recovery"]) == {"Replicated machines": ("none", None)}


def test_firing_alerts_are_listed_plain_with_what_to_do_and_refusals_say_not_readable():
    alerts = [{"severity": "Sev1", "component": "app-vm", "description": "Replication is not progressing.",
               "info": {"recommendedAction ": "\n  1. Check the disk.\n"}}]
    found = facts_of(tab(alerts=alerts)["Alerts still firing (1)"])
    assert found == {"Sev1 app-vm": ("Replication is not progressing. What to do: 1. Check the disk.", None)}
    assert facts_of(tab()["Alerts still firing (0)"]) == {"Alerts": ("none", HEALTHY)}
    refused = tab(refuse=True)
    assert facts_of(refused["Backups"]) == {"Protected items": ("not readable", None)}
    assert facts_of(refused["Site Recovery"]) == {"Replicated machines": ("not readable", None)}


def test_set_up_with_soft_delete_off_yellow_as_a_setting():
    found = facts_of(tab()["How it's set up"])
    assert found["Storage redundancy"] == ("GeoRedundant", None) and found["Cross-region restore"] == ("off", None)
    assert found["Soft delete"] == ("on, 14 days", None) and found["Immutability"] == ("off", None)
    off = tab(vault(securitySettings={"softDeleteSettings": {"softDeleteState": "Disabled"},
                                      "immutabilitySettings": {"state": "Locked"}}))["How it's set up"]
    soft = next(f for f in off["facts"] if f["label"] == "Soft delete")
    assert soft["status"] == WARNING and soft.get("setting") is True
    assert facts_of(off)["Immutability"] == ("on and locked", None)
