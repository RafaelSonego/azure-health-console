"""Where a resource sends its logs, from its diagnostic settings (Reader): shared by Investigate and Details."""
API_VERSION = "2021-05-01-preview"


def workspace_logs(client, resource_id, categories):
    """(whether its logs of `categories` (lower case) go to a Log Analytics workspace, whether into their own table)."""
    payload = client.get(f"{resource_id}/providers/microsoft.insights/diagnosticSettings", API_VERSION,
                         tolerate=(400, 403, 404)) or {}
    for setting in payload.get("value") or []:
        props = setting.get("properties") or {}
        enabled = {(log.get("category") or log.get("categoryGroup") or "").lower()
                   for log in props.get("logs") or [] if log.get("enabled")}
        if props.get("workspaceId") and enabled & set(categories):
            return True, (props.get("logAnalyticsDestinationType") or "").lower() == "dedicated"
    return False, False
