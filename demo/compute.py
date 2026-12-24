"""The VM and disk story: the SQL VM with a failed SQL extension and a failed script (its message hidden), a data disk
at its IOPS limit, a failed backup, missing security updates and a restart pending; the app VM whose agent stopped
answering; the jump box deallocated (its disk Reserved); an old disk attached to nothing, one with an open export link, and
Site Recovery's replica of the app VM's disk, whose export link Site Recovery holds open."""

from .base import RG, SUBSCRIPTION_ID, metric_payload, resource, rid, when

COMPUTE = "Microsoft.Compute"
SQL_VM_ID = rid(RG, f"{COMPUTE}/virtualMachines", "demo-shop-sql-vm")
APP_VM_ID = rid(RG, f"{COMPUTE}/virtualMachines", "demo-shop-app-vm")
JUMP_ID = rid(RG, f"{COMPUTE}/virtualMachines", "demo-shop-jump")
BUSY_DISK_ID = rid(RG, f"{COMPUTE}/disks", "demo-shop-sql-vm-data-01")
EXPORT_DISK_ID = rid(RG, f"{COMPUTE}/disks", "demo-shop-restore-copy")
REPLICA_DISK_ID = rid(RG, f"{COMPUTE}/disks", "demo-shop-app-vm-osdisk-replica")


def _disk(name, size, sku, state, vm=None, iops=500, mbps=100, os=None, **props):
    row = resource(RG, f"{COMPUTE}/disks", name, sku={"name": sku, "tier": sku.split("_")[0]}, properties={
        "diskSizeGB": size, "diskState": state, "diskIOPSReadWrite": iops, "diskMBpsReadWrite": mbps,
        "encryption": {"type": "EncryptionAtRestWithPlatformKey"}, "networkAccessPolicy": "AllowAll",
        "publicNetworkAccess": "Enabled", "creationData": {"createOption": "Empty"}, "timeCreated": "2025-03-02T10:00:00Z",
        **({"osType": os} if os else {}), **props})
    row["managedBy"] = vm or ""
    row["zones"] = ["1"]
    return row


def _vm(name, size, os_disk, data_disks, **props):
    linux = name != "demo-shop-sql-vm"
    row = resource(RG, f"{COMPUTE}/virtualMachines", name, properties={
        "provisioningState": "Succeeded", "hardwareProfile": {"vmSize": size}, "timeCreated": "2025-03-02T10:00:00Z",
        "storageProfile": {
            "imageReference": {"publisher": "Canonical" if linux else "MicrosoftSQLServer",
                               "offer": "ubuntu-24_04-lts" if linux else "sql2022-ws2022", "sku": "server" if linux else "enterprise"},
            "osDisk": {"name": os_disk, "osType": "Linux" if linux else "Windows", "caching": "ReadWrite", "diskSizeGB": 128,
                       "managedDisk": {"id": rid(RG, f"{COMPUTE}/disks", os_disk), "storageAccountType": "Premium_LRS"}},
            "dataDisks": [{"lun": lun, "name": d, "caching": "ReadOnly" if lun == 0 else "None", "diskSizeGB": 256,
                           "managedDisk": {"id": rid(RG, f"{COMPUTE}/disks", d), "storageAccountType": "Premium_LRS"}}
                          for lun, d in enumerate(data_disks)]},
        "securityProfile": {"securityType": "TrustedLaunch", "uefiSettings": {"secureBootEnabled": True, "vTpmEnabled": True}},
        "diagnosticsProfile": {"bootDiagnostics": {"enabled": True}}, **props})
    row["zones"] = ["1"]
    return row


RESOURCES = [
    _vm("demo-shop-sql-vm", "Standard_E8s_v5", "demo-shop-sql-vm-osdisk", ["demo-shop-sql-vm-data-00", "demo-shop-sql-vm-data-01"],
        licenseType="Windows_Server"),
    _vm("demo-shop-app-vm", "Standard_D4s_v5", "demo-shop-app-vm-osdisk", []),
    _vm("demo-shop-jump", "Standard_B2s", "demo-shop-jump-osdisk", []),
    _disk("demo-shop-sql-vm-osdisk", 128, "Premium_LRS", "Attached", SQL_VM_ID, os="Windows"),
    _disk("demo-shop-sql-vm-data-00", 256, "Premium_LRS", "Attached", SQL_VM_ID, iops=1100, mbps=125, tier="P15"),
    _disk("demo-shop-sql-vm-data-01", 256, "Premium_LRS", "Attached", SQL_VM_ID, iops=1100, mbps=125, tier="P15"),
    _disk("demo-shop-app-vm-osdisk", 128, "Premium_LRS", "Attached", APP_VM_ID, os="Linux"),
    _disk("demo-shop-jump-osdisk", 64, "StandardSSD_LRS", "Reserved", JUMP_ID, os="Linux"),
    _disk("demo-shop-old-data", 512, "Premium_LRS", "Unattached", LastOwnershipUpdateTime=when(days=-74)),
    _disk("demo-shop-restore-copy", 128, "Standard_LRS", "ActiveSAS",
          creationData={"createOption": "Copy", "sourceResourceId": rid(RG, f"{COMPUTE}/snapshots", "demo-shop-sql-vm-data-00-snap")}),
    _disk("demo-shop-app-vm-osdisk-replica", 128, "Premium_LRS", "ActiveSAS"),
    resource(RG, f"{COMPUTE}/snapshots", "demo-shop-sql-vm-data-00-snap", sku={"name": "Standard_LRS"}, properties={
        "diskSizeGB": 256, "incremental": True, "timeCreated": when(days=-3),
        "creationData": {"createOption": "Copy", "sourceResourceId": rid(RG, f"{COMPUTE}/disks", "demo-shop-sql-vm-data-00")}}),
]

PATCHES = [{"id": f"{SQL_VM_ID}/patchAssessmentResults/latest", "name": "latest", "subscriptionId": SUBSCRIPTION_ID,
            "type": "microsoft.compute/virtualmachines/patchassessmentresults", "properties": {
                "status": "Succeeded", "rebootPending": True, "lastModifiedDateTime": when(hours=-9),
                "availablePatchCountByClassification": {"critical": 1, "security": 3, "updateRollup": 2, "other": 0}}},
           {"id": f"{APP_VM_ID}/patchAssessmentResults/latest", "name": "latest", "subscriptionId": SUBSCRIPTION_ID,
            "type": "microsoft.compute/virtualmachines/patchassessmentresults", "properties": {
                "status": "Succeeded", "rebootPending": False, "lastModifiedDateTime": when(hours=-20),
                "availablePatchCountByClassification": {"critical": 0, "security": 0, "other": 4}}}]


def _status(code, display, level="Info", message=None):
    return {"code": code, "level": level, "displayStatus": display, **({"message": message} if message else {})}


def _agent(ready=True):
    return {"vmAgentVersion": "2.11.1.12" if ready else "Unknown", "statuses": [
        _status("ProvisioningState/succeeded", "Ready") if ready else
        _status("ProvisioningState/Unavailable", "Not Ready", "Warning", "VM Agent is unresponsive.")]}


def _extension(name, kind, failed=None):
    return {"name": name, "type": kind, "statuses": [
        _status("ProvisioningState/failed/-1", "Provisioning failed", "Error", failed) if failed
        else _status("ProvisioningState/succeeded", "Provisioning succeeded")]}


VIEWS = {
    SQL_VM_ID.lower(): {"osName": "Windows Server 2022 Datacenter", "osVersion": "10.0.20348", "vmAgent": _agent(), "extensions": [
        _extension("SqlIaasExtension", "Microsoft.SqlServer.Management.SqlIaaSAgent",
                   "SQL Server IaaS Agent: the SQL Server instance couldn't be reached, check that the SQL Server service runs."),
        _extension("nightly-cleanup", "Microsoft.Compute.CustomScriptExtension",
                   "Command execution finished, but failed because it returned a non-zero exit code of: '1'. outContent=secret"),
        _extension("AzureMonitorWindowsAgent", "Microsoft.Azure.Monitor.AzureMonitorWindowsAgent")],
        "statuses": [_status("ProvisioningState/succeeded", "Provisioning succeeded"), _status("PowerState/running", "VM running")]},
    APP_VM_ID.lower(): {"osName": "ubuntu", "osVersion": "24.04", "vmAgent": _agent(ready=False), "extensions": [
        _extension("AzureMonitorLinuxAgent", "Microsoft.Azure.Monitor.AzureMonitorLinuxAgent")],
        "statuses": [_status("ProvisioningState/succeeded", "Provisioning succeeded"), _status("PowerState/running", "VM running")]},
    JUMP_ID.lower(): {"vmAgent": {}, "extensions": [], "statuses": [
        _status("ProvisioningState/succeeded", "Provisioning succeeded"), _status("PowerState/deallocated", "VM deallocated")]}}

QUIET = [4, 5, 3, 6, 4, 5, 4, 3, 5, 4, 6, 5]
VM_METRICS = {"OS Disk IOPS Consumed Percentage": {"": QUIET}, "OS Disk Bandwidth Consumed Percentage": {"": QUIET},
              "Data Disk IOPS Consumed Percentage": {(("LUN", "0"),): [20, 22, 25, 21, 30, 28, 26, 24, 22, 25, 27, 23],
                                                     (("LUN", "1"),): [60, 72, 85, 91, 97, 99, 100, 98, 99, 100, 97, 98]},
              "Data Disk Bandwidth Consumed Percentage": {(("LUN", "0"),): QUIET, (("LUN", "1"),): [30, 35, 41, 44, 48, 50, 52,
                                                                                                    49, 51, 50, 47, 48]}}
# Reads plus writes of the busy disk reach its 1,100 IOPS.
DISK_METRICS = {"Composite Disk Read Operations/sec": [400, 500, 650, 700, 760, 780, 790, 770, 780, 790, 760, 770],
                "Composite Disk Write Operations/sec": [260, 290, 285, 300, 307, 309, 310, 308, 309, 310, 307, 308],
                "Composite Disk Read Bytes/sec": [20e6, 25e6, 30e6, 31e6, 33e6, 35e6, 36e6, 34e6, 35e6, 36e6, 33e6, 34e6],
                "Composite Disk Write Bytes/sec": [8e6, 9e6, 9e6, 10e6, 10e6, 11e6, 11e6, 10e6, 11e6, 11e6, 10e6, 10e6]}


def arm_get(lowered, query):
    name = query.get("metricnames")
    if lowered.endswith("/instanceview") and lowered[:-len("/instanceview")] in VIEWS:
        return VIEWS[lowered[:-len("/instanceview")]]
    if lowered == f"{SQL_VM_ID.lower()}/providers/microsoft.insights/metrics":
        return metric_payload(name, query, VM_METRICS.get(name, {}))
    if lowered == f"{BUSY_DISK_ID.lower()}/providers/microsoft.insights/metrics":
        return metric_payload(name, query, {"": DISK_METRICS.get(name, [])})
    return None
