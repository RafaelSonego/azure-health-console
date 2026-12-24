"""VM and disk Details. A VM: a failed last change and its own unhealthy report red, a silent agent and failed extensions
yellow (a script's message never shown), disks at their limit yellow, a failed update check or missing security
updates yellow, nothing assessed or backed up said plainly. A disk: an open export link red (Site Recovery's replica plain), attached to nothing plain."""
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import details_tab, facts_of, monitor, rid, series

VM = rid("app", "Microsoft.Compute/virtualMachines", "web-01")
DISK = rid("app", "Microsoft.Compute/disks", "web-01-data")


def vm(**props):
    return {"id": VM, "name": "web-01", "type": "microsoft.compute/virtualmachines", "location": "canadacentral",
            "properties": {"hardwareProfile": {"vmSize": "Standard_D2s_v5"}, "storageProfile": {
                "osDisk": {"name": "web-01-os", "caching": "ReadWrite", "managedDisk": {"id": DISK + "-os"}},
                "dataDisks": [{"lun": 0, "name": "web-01-data", "managedDisk": {"id": DISK}}]}, **props}}


def view(agent="Ready", power="running", extensions=(), health=None, failed=None, message="ok"):
    statuses = [{"code": f"PowerState/{power}"}] + ([{"code": "ProvisioningState/failed/AllocationFailed", "message": failed}]
                                                    if failed else [])
    return {"statuses": statuses, "vmAgent": {"vmAgentVersion": "2.11", "statuses": [{"displayStatus": agent, "message": message}]},
            "extensions": list(extensions), **({"vmHealth": {"status": {"code": f"HealthState/{health}",
                                                                          "displayStatus": health}}} if health else {})}


def vm_tab(instance=None, metrics=None, patches=(), protection=(), refuse=()):
    return details_tab(vm(), {"/instanceView": instance or view(), "/metrics": monitor(metrics or {})}, refuse=refuse, queries=[
        ("patchassessmentresources", lambda kql: list(patches)), ("recoveryservicesresources", lambda kql: list(protection)),
        ("tolower(id) in", lambda kql: [])])


def test_a_failed_change_and_its_own_unhealthy_report_are_red_a_silent_agent_yellow():
    sections, _ = vm_tab(view(agent="Not Ready", message="VM Agent is unresponsive.", health="Unhealthy",
                              failed="Allocation failed in zone 1."))
    state = facts_of(sections["Virtual machine"])
    assert state["Last change"] == ("failed: Allocation failed in zone 1.", CRITICAL)
    assert state["VM agent"][1] == WARNING and "unresponsive. Extensions" in state["VM agent"][0]
    assert state["Its own health report"][1] == CRITICAL
    stopped = facts_of(vm_tab(view(power="stopped"))[0]["Virtual machine"])
    assert stopped["Power"] == ("stopped but not deallocated: compute is still billed", None) and "VM agent" not in stopped


def test_a_failed_extension_is_yellow_with_azures_message_but_a_scripts_message_is_never_shown():
    extensions = [{"name": "run", "type": "Microsoft.CPlat.Core.RunCommandLinux", "statuses": [
                       {"level": "Error", "code": "ProvisioningState/failed", "message": "stdout: password=hunter2"}]},
                  {"name": "mde", "type": "Microsoft.Azure.AzureDefenderForServers.MDE.Linux", "statuses": [
                       {"level": "Error", "code": "ProvisioningState/failed", "message": "Onboarding failed."}]},
                  {"name": "ama", "type": "Microsoft.Azure.Monitor.AzureMonitorLinuxAgent", "statuses": [
                       {"level": "Info", "code": "ProvisioningState/succeeded", "displayStatus": "Provisioning succeeded"}]}]
    found = facts_of(vm_tab(view(extensions=extensions))[0]["Extensions (3)"])
    assert found["run"] == ("failed (RunCommandLinux): its message isn't shown, it can carry the script's output", WARNING)
    assert found["mde"] == ("failed (Linux): Onboarding failed.", WARNING)
    assert found["ama"][1] == HEALTHY


def test_a_disk_at_its_limit_is_yellow_by_lun():
    metrics = {("OS Disk IOPS Consumed Percentage", None): series(({}, [10, 20])),
               ("Data Disk IOPS Consumed Percentage", "LUN eq '*'"): series(({"LUN": "0"}, [80, 96]))}
    disks = facts_of(vm_tab(metrics=metrics)[0]["Disks (2)"])
    assert disks["OS disk"][1] == HEALTHY and "IOPS 20%" in disks["OS disk"][0]
    assert disks["Data disk (LUN 0)"] == ("web-01-data; IOPS 96% at most in the last hour", WARNING)


def test_patching_and_backup_say_what_they_know():
    nothing = vm_tab()[0]
    assert facts_of(nothing["Patching"])["Updates"][1] is None
    assert facts_of(nothing["Backup and Site Recovery"])["Backup"][1] is None
    failed = {"properties": {"status": "Failed", "lastModifiedDateTime": "2026-12-20T10:00:00Z",
                             "errorDetails": {"message": "The VM agent didn't answer."}}}
    assert facts_of(vm_tab(patches=[failed])[0]["Patching"])["Last check"][1] == WARNING
    clean = {"properties": {"status": "Succeeded", "lastModifiedDateTime": "2026-12-20T10:00:00Z",
                            "availablePatchCountByClassification": {"critical": 0, "security": 0, "other": 3}}}
    assert facts_of(vm_tab(patches=[clean])[0]["Patching"])["Missing updates"][1] == HEALTHY


def disk(state, managed_by=None, **props):
    return {"id": DISK, "name": "web-01-data", "type": "microsoft.compute/disks", "location": "canadacentral",
            "managedBy": managed_by, "sku": {"name": "Premium_LRS"},
            "properties": {"diskState": state, "diskSizeGB": 256, "diskIOPSReadWrite": 1100, "diskMBpsReadWrite": 125,
                           "networkAccessPolicy": "AllowAll", **props}}


def disk_tab(row, metrics=None, replicas=()):
    return details_tab(row, {"/metrics": monitor(metrics or {})}, queries=[
        ("snapshots", lambda kql: []), ("recoveryReplicaDiskId", lambda kql: list(replicas))])[0]


def test_an_open_export_link_is_red_and_attached_to_nothing_is_plain():
    assert facts_of(disk_tab(disk("ActiveSAS"))["Disk"])["Export link"][1] == CRITICAL
    unattached = disk_tab(disk("Unattached"))
    assert facts_of(unattached["Disk"])["Attached to"] == ("nothing, still billed: 256 GB Premium_LRS", None)
    assert "Use, last hour" not in unattached
    vault = rid("dr", "Microsoft.RecoveryServices/vaults", "dr-rsv")
    replica = {"id": f"{vault}/replicationFabrics/cc/replicationProtectionContainers/c/replicationProtectedItems/web-01",
               "properties": {"friendlyName": "web-01", "replicationHealth": "Critical", "healthErrors": []}}
    held = facts_of(disk_tab(disk("ActiveSAS"), replicas=[replica])["Disk"])
    assert held["Export link"][1] is None and "copy of web-01" in held["Export link"][0]
    assert held["Site Recovery (vault dr-rsv)"][1] is None


def test_an_attached_disks_reads_and_writes_are_added_up_against_its_limit():
    metrics = {("Composite Disk Read Operations/sec", None): series(({}, [500, 700])),
               ("Composite Disk Write Operations/sec", None): series(({}, [100, 360])),
               ("Composite Disk Read Bytes/sec", None): series(({}, [10 * 1024 ** 2]))}
    use = facts_of(disk_tab(disk("Attached", VM), metrics)["Use, last hour"])
    assert use["IOPS"] == ("96% of its 1,100 IOPS at most", WARNING)
    assert use["Bandwidth"] == ("8% of its 125 MB/s at most", HEALTHY)
