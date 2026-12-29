"""Where numbers came from: Azure's own logs first, else the monitoring tool, with the source's name and a link to open it.
No tool is named here: the name and the link are the connection's own (`Provider.label`, `Provider.console_url`)."""
from ..integrations.provider import sent as sent_queries

CONTAINER_INSIGHTS = "Container Insights"


def azure_source(name, resource_id):
    """{source, source_link} for logs read from an Azure resource: the link is its Logs page in the portal."""
    return {"source": name, "source_link": {"resource": f"{resource_id.rstrip('/')}/logs", "label": "Open its logs in the Azure portal"}}


def tool_label(source):
    return getattr(source, "label", "") or "The monitoring tool"


def tool_source(source):
    """{source, source_link} for a monitoring tool: its own web console, or no link when it gives none."""
    label, url = tool_label(source), source.console_url()
    return {"source": label, "source_link": {"url": url, "label": f"Open {label}"} if url else None}


def ask_tool(source, ask):
    """(ask()'s answer, "") or (None, why): a tool that fails or can't be reached is said on the page, never fatal."""
    try:
        return ask(), ""
    except Exception as error:
        return None, f"{tool_label(source)}: {(str(error).splitlines() or [''])[0][:300]}"


def else_tool(found, source, able, ask):
    """`found` as Azure's logs gave it, or `ask()`'s answer from the monitoring tool when it has nothing."""
    if found["found"] or source is None or not able:
        return found
    tool, why = ask_tool(source, ask)
    if tool is None:
        return {**found, "reason": f"{found['reason']} {why}"}
    return {**tool, **tool_source(source), "queries": found["queries"] + sent_queries(tool_label(source), tool["queries"]),
            "reason": "" if tool["found"] else f"{found['reason']} {tool_label(source)} has none either."}
