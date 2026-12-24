"""Who an Azure OpenAI or AI Services account throttled, refused or failed, from its request logs in a workspace
(RequestResponse in AzureDiagnostics): caller, deployment, operation and status. Never prompts, answers or paths:
the logs hold none of the first two, and the query reads only the fields below."""
from .details_parts import ago, directory_objects, fact, log_section, moment, principal, workspace_rows

SHOWN = 30
CATEGORIES = {"requestresponse", "alllogs"}
NOT_SENT = "the account's diagnostic settings don't send its request logs (RequestResponse) to a workspace"
QUERY = f"""let hour = ago(1h);
AzureDiagnostics
| where Category == 'RequestResponse' and (ResultSignature in ('401', '403', '408', '429') or ResultSignature startswith '5')
| extend p = parse_json(properties_s)
| summarize hits = count(), recent = countif(TimeGenerated > hour), newest = max(TimeGenerated)
    by code = toint(ResultSignature), op = OperationName, deployment = tostring(p.modelDeploymentName),
    oid = tostring(coalesce(p.objectId, p.callerObjectId)), ip = CallerIPAddress
| top {SHOWN} by hits"""
WHY = {429: "throttled: the deployment's tokens or requests a minute were used up",
       408: "timed out", 401: "not signed in: a wrong or rotated key, or an expired token",
       403: "refused: the network rules, or no role allowing it to call the account"}


def refused(client, reads):
    """The last 24 hours' throttled, refused and failed requests by caller and deployment, most first."""
    return log_section("Who was throttled or failed", workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT),
                       fact("Logs", "no throttled, refused or failed requests in them for 24 h (the metrics count every "
                            "request; logs can lag)"), lambda rows: _refused(client, rows, reads.now))


def _refused(client, rows, now):
    names = directory_objects(client, [r.get("oid") for r in rows if r.get("oid")])
    return {"note": (
        "The last 24 hours, from the account's request logs in its workspace: who called, which deployment and what "
        "for, and why it didn't work. A caller without a name used one of the account's keys."), "table": {
        "columns": ["Who", "Deployment", "Asked to", "Why", "Times (24 h)", "Last hour", "Last"],
        "rows": [[_who(r, names), r.get("deployment") or None, r.get("op") or None, why_words(r.get("code")),
                  f"{r.get('hits') or 0:,}", f"{r.get('recent') or 0:,}", ago(moment(r.get("newest")), now)]
                 for r in rows]}}


def why_words(code):
    return WHY.get(code) or ("Azure failed the request" if (code or 0) >= 500 else f"error {code}")


def _who(r, names):
    who = principal(r["oid"], names.get(r["oid"])) if r.get("oid") else "someone with a key"
    return f"{who} from {r['ip']}" if r.get("ip") else who
