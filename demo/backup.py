"""The backup story (`demo-shop-rsv`): the SQL VM's backup failing since a policy blocked its snapshot, a jump box
whose last backup is older than its policy allows, the app VM's copy in Canada East Critical (its replica disk is
gone) and an alert still firing about it; and the Logic Apps story: the orders flow failing at its Office 365 step
because that connection's sign-in expired, and a connection nothing uses."""

from .base import RG, SUBSCRIPTION_ID, TENANT_ID, resource, rid, when

VM = "Microsoft.Compute/virtualMachines"

RSV_ID = rid(RG, "Microsoft.RecoveryServices/vaults", "demo-shop-rsv")
FLOW_ID = rid(RG, "Microsoft.Logic/workflows", "demo-shop-orders-flow")
OFFICE_ID = rid(RG, "Microsoft.Web/connections", "office365")
BLOB_ID = rid(RG, "Microsoft.Web/connections", "azureblob")
OLD_ID = rid(RG, "Microsoft.Web/connections", "sharepointonline-old")
EXPIRED = ("Failed to refresh access token for service: aadcertificate. Correlation Id=g-0a1b2c3d, UTC TimeStamp=12/20/2026 "
           "8:00:00 AM, Error: Failed to acquire token from AAD: {\"error\":\"invalid_grant\",\"error_description\":\"AADSTS700082: "
           "The refresh token has expired due to inactivity. Trace ID: 1\"}")


def _row(kind, name, properties, kind_type=None):
    return {"id": f"{RSV_ID}/{kind}/{name}", "name": name, "type": kind_type or f"microsoft.recoveryservices/vaults/{kind.lower()}",
            "subscriptionId": SUBSCRIPTION_ID, "tenantId": TENANT_ID, "resourceGroup": RG, "properties": properties}


def _item(name, **props):
    return _row("backupFabrics/Azure/protectionContainers/IaasVMContainer;iaasvmcontainerv2;demo-shop-rg;" + name
                + "/protectedItems", f"VM;iaasvmcontainerv2;demo-shop-rg;{name}", {
                    "friendlyName": name, "protectionState": "Protected", "policyName": "daily-30d",
                    "sourceResourceId": rid(RG, VM, name),
                    "rpoWarningThresholdInPrimaryRegion": "1.12:00:00", **props},
                "microsoft.recoveryservices/vaults/backupfabrics/protectioncontainers/protecteditems")


def _machine(name, health, errors):
    return _row("replicationFabrics/canadacentral/replicationProtectionContainers/cc-container/replicationProtectedItems",
                name, {"friendlyName": name, "replicationHealth": health, "primaryFabricFriendlyName": "Canada Central",
                       "recoveryFabricFriendlyName": "Canada East", "healthErrors": errors,
                       "providerSpecificDetails": {"rpoInSeconds": 40 * 3600 if health == "Critical" else 300,
                                                   "fabricObjectId": rid(RG, VM, name), "protectedManagedDisks": [
                                                       {"recoveryReplicaDiskId": rid(RG, "Microsoft.Compute/disks",
                                                                                     f"{name}-osdisk-replica")}]}},
                "microsoft.recoveryservices/vaults/replicationfabrics/replicationprotectioncontainers/replicationprotecteditems")


NO_DRILL = {"errorCategory": "TestFailover", "errorLevel": "Warning",
            "errorMessage": "No successful test failover has been done on the virtual machine."}


def records():
    """The vault's rows in Resource Graph's recoveryservicesresources: items, jobs and replicated machines."""
    policy = {"code": 400211, "title": "UserErrorRequestDisallowedByPolicy",
              "message": "An invalid policy is configured on the VM which is preventing Snapshot operation.",
              "recommendations": ["Please correct the policy and retry the operation."]}
    return [
        _item("demo-shop-sql-vm", lastBackupStatus="Failed", healthStatus="ActionRequired", lastBackupTime=when(days=-9),
              healthDetails=[policy]),
        _item("demo-shop-jump", lastBackupStatus="Completed", healthStatus="Passed", lastBackupTime=when(days=-4)),
        _item("demo-shop-app-vm", lastBackupStatus="Completed", healthStatus="Passed", lastBackupTime=when(hours=-6)),
        _row("backupJobs", "job-1", {"operation": "Backup", "status": "Failed", "entityFriendlyName": "demo-shop-sql-vm",
                                     "startTime": when(hours=-5), "errorDetails": [{"errorString": policy["message"]}]}),
        _row("backupJobs", "job-2", {"operation": "Backup", "status": "Completed", "entityFriendlyName": "demo-shop-app-vm",
                                     "startTime": when(hours=-6)}),
        _machine("demo-shop-app-vm", "Critical", [NO_DRILL, {
            "errorCategory": "Replication", "errorLevel": "Error",
            "errorMessage": "Replication for the machine is not progressing because Site Recovery can't reach the target "
                            "replica disk: demo-shop-app-vm-osdisk.\nCheck whether the disk exists."}]),
        _machine("demo-shop-sql-vm", "Normal", [NO_DRILL])]


ALERTS = [{"id": f"{RSV_ID}/providers/Microsoft.AlertsManagement/alerts/5b6c7d8e-9f0a-4b1c-8d2e-3f4a5b6c7d8e",
           "name": "Replication not progressing", "type": "microsoft.alertsmanagement/alerts", "subscriptionId": SUBSCRIPTION_ID,
           "properties": {"essentials": {
               "severity": "Sev1", "monitorCondition": "Fired", "alertState": "New", "isStatefulAlert": False,
               "startDateTime": when(hours=-3), "targetResource": RSV_ID, "targetResourceGroup": RG,
               "targetResourceType": "microsoft.recoveryservices/vaults", "monitorService": "Azure Site Recovery",
               "description": "Replication for demo-shop-app-vm is not progressing."},
               "context": {"linkedResourceName": "demo-shop-app-vm", "extendedInfo": {
                   "recommendedAction ": "\n  1. Check that the replica disk exists in Canada East.\n"}}}}]


API_NAMES = {"office365": "Office 365 Outlook", "azureblob": "Azure Blob Storage", "sharepointonline": "SharePoint"}


def _connection(name, api, status, error=None):
    return resource(RG, "Microsoft.Web/connections", name, properties={
        "displayName": name, "api": {"name": api, "displayName": API_NAMES[api]},
        "overallStatus": status, "statuses": [{"status": status, **({"target": "token", "error": {"message": error}} if error else {})}],
        "changedTime": "2026-11-02T10:00:00Z"})


RESOURCES = [
    resource(RG, "Microsoft.RecoveryServices/vaults", "demo-shop-rsv", sku={"name": "RS0", "tier": "Standard"}, properties={
        "provisioningState": "Succeeded", "publicNetworkAccess": "Enabled",
        "redundancySettings": {"standardTierStorageRedundancy": "GeoRedundant", "crossRegionRestore": "Enabled"},
        "securitySettings": {"softDeleteSettings": {"softDeleteRetentionPeriodInDays": 14, "softDeleteState": "Enabled",
                                                    "enhancedSecurityState": "Enabled"},
                             "immutabilitySettings": {"state": "Unlocked"}, "multiUserAuthorization": "Disabled"}}),
    _connection("office365", "office365", "Error", EXPIRED),
    _connection("azureblob", "azureblob", "Connected"),
    _connection("sharepointonline-old", "sharepointonline", "Error", "This connection is not authenticated."),
]
CONNECTIONS = {"$connections": {"value": {"office365": {"connectionId": OFFICE_ID}, "azureblob": {"connectionId": BLOB_ID}}}}
DEFINITION = {"triggers": {"Recurrence": {"type": "Recurrence", "recurrence": {"frequency": "Hour", "interval": 1}}}}


def _run(name, status, hours):
    return {"id": f"{FLOW_ID}/runs/{name}", "name": name, "properties": {
        "status": status, "startTime": when(hours=-hours),
        **({"error": {"code": "ActionFailed", "message": "An action failed. No dependent actions succeeded."}}
           if status == "Failed" else {})}}


RUNS = [_run("08584", "Failed", 0.2), _run("08583", "Failed", 1.2), _run("08582", "Succeeded", 2.2),
        _run("08581", "Succeeded", 3.2)]


def arm_get(lowered, query):
    if lowered == f"{FLOW_ID.lower()}/runs":
        return {"value": RUNS}
    if lowered.startswith(f"{FLOW_ID.lower()}/runs/") and lowered.endswith("/actions"):
        return {"value": [
            {"name": "For_each_order", "properties": {"status": "Failed", "code": "ActionFailed",
                                                      "error": {"code": "ActionFailed", "message": "An action failed."}}},
            {"name": "Send_confirmation_email", "properties": {"status": "Failed", "code": "Unauthorized", "error": {
                "code": "Unauthorized", "message": "The connection's sign-in expired: sign in again on connection office365."}}}]}
    return None
