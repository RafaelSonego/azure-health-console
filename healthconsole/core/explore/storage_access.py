"""Who a storage account refused, or failed, and why: from the logs it sends to a workspace (StorageBlobLogs and its
file, queue and table siblings), names and addresses only, never what was asked for."""
import re

from .details_parts import ago, directory_objects, fact, log_section, moment, principal, workspace_rows

SHOWN = 30
SERVICES = {"StorageBlobLogs": "Blob", "StorageFileLogs": "File", "StorageQueueLogs": "Queue",
            "StorageTableLogs": "Table"}
# 401 NoAuthenticationInformation is a client asking once without credentials before it signs in: normal.
QUERY = """union isfuzzy=true StorageBlobLogs, StorageFileLogs, StorageQueueLogs, StorageTableLogs
| where (toint(StatusCode) in (401, 403, 429) or toint(StatusCode) >= 500) and StatusText != "NoAuthenticationInformation"
| summarize hits = count(), newest = max(TimeGenerated) by service = Type, status = StatusText, auth = AuthenticationType,
    oid = RequesterObjectId, upn = RequesterUpn, ip = tostring(split(CallerIpAddress, ":")[0]), op = OperationName
| top 30 by hits desc"""
CATEGORIES = {"storageread", "storagewrite", "storagedelete", "audit", "alllogs"}
NOT_SENT = "none of its blob, file, queue or table services sends its read, write and delete logs to a workspace"
CREDENTIALS = {"accountkey": "someone with the account key", "sas": "someone with a SAS link",
               "anonymous": "anonymous (no sign-in)", "oauth": "someone signed in (Azure logged no name)"}
WHY = {
    "AuthorizationPermissionMismatch": "signed in, but no role on the account allows this (a data role such as Storage "
                                       "Blob Data Reader)",
    "AuthorizationError": "signed in, but no role or folder permission (ACL) allows this",
    "IpAuthorizationError": "{ip} isn't allowed: the account's firewall, or the SAS's address range",
    "AuthorizationSourceIPMismatch": "{ip} is outside the SAS's address range",
    "AuthorizationResourceTypeMismatch": "the SAS doesn't cover this kind of item",
    "AuthorizationServiceMismatch": "the SAS doesn't cover this service",
    "AuthorizationProtocolMismatch": "the SAS only allows HTTPS",
    "AuthenticationFailed": "the key, SAS or token was refused: wrong, expired or rotated",
    "InvalidAuthenticationInfo": "the token or signature is malformed, or for another tenant",
    "KeyBasedAuthenticationNotPermitted": "the account key is turned off on this account (shared key access off)",
    "AccountIsDisabled": "the account is disabled",
    "ServerBusy": "Azure asked callers to slow down: the account is at a scale limit",
    "ServerBusyError": "Azure asked callers to slow down: the account is at a scale limit",
    "OperationTimedOut": "Azure took too long and gave up",
    "ServerTimeoutError": "Azure took too long and gave up",
    "InternalError": "Azure failed the request",
    "ServerOtherError": "Azure failed the request",
    "ThrottlingError": "throttled: the account's request or bandwidth limit",
    "ClientThrottlingError": "throttled: the account's request or bandwidth limit",
}


def refused(client, reads):
    """The last 24 hours' refusals and failures, by caller, operation and Azure's reason; most first."""
    services = [f"{reads.id}/{s}Services/default" for s in ("blob", "file", "queue", "table")]
    return log_section("Who was refused or failed", workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT, services),
                       fact("Logs", "no refused or failed requests in them for 24 h (the metrics count every request; "
                            "logs can lag)"), lambda rows: _refused(client, rows, reads.now))


def _refused(client, rows, now):
    names = directory_objects(client, [r.get("oid") for r in rows if r.get("oid") and not r.get("upn")])
    return {"note": (
        "The last 24 hours, from the account's logs in its workspace: who, which service and operation, and Azure's "
        "reason. Not found (404) and already exists (409) are left out: they're normal for many apps."), "table": {
        "columns": ["Who", "Service", "Asked to", "Why", "Times", "Last"],
        "rows": [[_who(r, names), SERVICES.get(r.get("service"), r.get("service")), _operation(r.get("op")), _why(r),
                  f"{r.get('hits') or 0:,.0f}", ago(moment(r.get("newest")), now)] for r in rows[:SHOWN]]}}


def _who(r, names):
    if r.get("upn"):
        return r["upn"]
    if r.get("oid"):
        return principal(r["oid"], names.get(r["oid"]))
    who = CREDENTIALS.get(str(r.get("auth") or "").lower(), r.get("auth") or "unknown caller")
    return f"{who} from {r['ip']}" if r.get("ip") else who


def _operation(name):
    """"GetBlobProperties" → "get blob properties"."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(name or "")).lower() or None


def _why(r):
    status, ip = str(r.get("status") or ""), r.get("ip") or "its address"
    if status == "AuthorizationFailure":
        if str(r.get("auth") or "").lower() == "sas":
            return "the account's firewall, or the SAS doesn't allow this"
        return f"blocked by the account's firewall or private-only access: {ip} isn't allowed"
    return WHY.get(status, status or "refused").format(ip=ip)
