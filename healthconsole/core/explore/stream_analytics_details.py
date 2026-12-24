"""A Stream Analytics job's Details: its state, 24 hours of events, errors, backlog, lag and streaming units, its inputs
and outputs by what they read and write, and why it failed (its execution log). Never the query text (it's code and
can hold names or values) and never keys: Azure doesn't return them."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, INFO, WARNING
from .details_parts import ago, fact, limit_colour, log_section, moment, peak, Reads, summed, workspace_rows

BAD = {"Failed": "failed: it processes nothing until it's started again", "Degraded": "degraded: it's running with "
       "errors (an input or output it can't reach, or Azure retrying)"}
KINDS = {"Microsoft.ServiceBus/EventHub": "Event Hub", "Microsoft.EventHub/EventHub": "Event Hub",
         "Microsoft.Devices/IotHubs": "IoT Hub", "Microsoft.Storage/Blob": "Blob storage",
         "Microsoft.Storage/Table": "Table storage", "Microsoft.Sql/Server/Database": "SQL database",
         "Microsoft.Sql/Server/DataWarehouse": "Synapse SQL pool", "Microsoft.ServiceBus/Queue": "Service Bus queue",
         "Microsoft.ServiceBus/Topic": "Service Bus topic", "Microsoft.Storage/DocumentDB": "Cosmos DB",
         "Microsoft.AzureFunction": "Azure Function", "PowerBI": "Power BI", "Microsoft.Kusto/clusters/databases":
         "Data Explorer", "Microsoft.DataLake/Accounts": "Data Lake", "Microsoft.DBForPostgreSQL/servergroupsv2":
         "PostgreSQL", "Raw": "raw (test)"}
# Only these name what an input or output points at; every other datasource field is left out.
TARGET_FIELDS = ("serviceBusNamespace", "eventHubName", "iotHubNamespace", "queueName", "topicName", "container",
                 "server", "database", "table", "accountId", "collectionNamePattern", "functionAppName", "functionName",
                 "cluster", "dataset", "workspaceId")
CATEGORIES = {"execution", "alllogs"}
NOT_SENT = "the job doesn't send its Execution log to a workspace, so why it failed can't be shown"
QUERY = """AzureDiagnostics
| where Category == "Execution"
| extend level = tostring(column_ifexists("Level", "")), p = parse_json(column_ifexists("properties_s", "{}"))
| where level in ("Error", "Warning")
| extend error = tostring(coalesce(p.DataErrorType, p.Type)), source = tostring(p.Source),
    message = tostring(coalesce(p.BriefMessage, p.Message, p.Error))
| summarize n = count(), newest = max(TimeGenerated), message = take_any(message) by level, error, source
| top 20 by n desc"""  # `kind` is a KQL keyword


def sections(client, row, tolerant):
    """Job, Last 24 hours (once it has run), Inputs, Outputs, Why it failed."""
    reads = Reads(client, row, tolerant, window=timedelta(days=1))
    job, inputs_, outputs_, errors, conversion, bad_input, backlog, lag, units, logs = Reads.all(
        lambda: reads.get(reads.id, params={"$expand": "inputs,outputs,transformation"}),
        lambda: reads.series("InputEvents", "Total", "PT1H"),
        lambda: reads.series("OutputEvents", "Total", "PT1H"),
        lambda: reads.series("Errors", "Total", "PT1H"),
        lambda: reads.series("ConversionErrors", "Total", "PT1H"),
        lambda: reads.series("DeserializationError", "Total", "PT1H"),
        lambda: reads.series("InputEventsSourcesBacklogged", "Maximum", "PT1H"),
        lambda: reads.series("OutputWatermarkDelaySeconds", "Maximum", "PT1H"),
        lambda: reads.series("ResourceUtilization", "Maximum", "PT1H"),
        lambda: workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT))
    p = {**(row.get("properties") or {}), **((job or {}).get("properties") or {})}
    hour = reads.now - timedelta(hours=1)
    out = [_job(p, reads.now)]
    if p.get("jobState") not in (None, "Created") or summed(inputs_):
        out.append(_day(inputs_, outputs_, errors, conversion, bad_input, backlog, lag, units, hour))
    out += [_points("Inputs", p.get("inputs")), _points("Outputs", p.get("outputs")), _why(logs, reads.now)]
    return out


def _job(p, now):
    """State in words (failed or degraded red; stopped with somewhere to read and write yellow, as a setting)."""
    state = p.get("jobState") or p.get("provisioningState")
    wired = bool(p.get("inputs")) and bool(p.get("outputs"))
    if state in BAD:
        status = fact("State", BAD[state], CRITICAL)
    elif state == "Running":
        status = fact("State", "running", HEALTHY)
    elif state == "Stopped":
        status = fact("State", "stopped: it processes nothing" + ("" if wired else " (it has nowhere to read or write)"),
                      WARNING if wired else None, setting=wired)
    elif state == "Created":
        status = fact("State", "created, never started", INFO)
    else:
        status = fact("State", (state or "–").lower())
    units = ((p.get("transformation") or {}).get("properties") or {}).get("streamingUnits")
    last = moment(p.get("lastOutputEventTime"))
    return {"title": "Job", "facts": [
        status,
        fact("Streaming units", f"{units} ({(p.get('sku') or {}).get('name') or '–'})" if units else
             (p.get("sku") or {}).get("name")),
        fact("Last output", ago(last, now) if last else "never"),
        fact("When an output fails", "the job stops" if p.get("outputErrorPolicy") == "Stop"
             else "the events it couldn't write are dropped" if p.get("outputErrorPolicy") == "Drop" else None),
        fact("Events out of order", "adjusted to fit" if p.get("eventsOutOfOrderPolicy") == "Adjust"
             else "dropped" if p.get("eventsOutOfOrderPolicy") == "Drop" else None),
        fact("Compatibility level", p.get("compatibilityLevel"))]}


def _day(inputs_, outputs_, errors, conversion, bad_input, backlog, lag, units, hour):
    """24 hours of events; errors and a backlog yellow in the last hour; streaming units against their limit."""
    facts = [fact("Events in", f"{summed(inputs_):,.0f} in 24 h, {summed(inputs_, hour):,.0f} in the last hour"),
             fact("Events out", f"{summed(outputs_):,.0f} in 24 h, {summed(outputs_, hour):,.0f} in the last hour")]
    for label, series, means in (("Runtime errors", errors, "events it failed to process"),
                                 ("Events it couldn't convert", conversion, "a value didn't fit the output's column"),
                                 ("Input it couldn't read", bad_input, "events in a format it couldn't parse")):
        day, recent = summed(series), summed(series, hour)
        facts.append(fact(label, f"{day:,.0f} in 24 h, {recent:,.0f} in the last hour: {means}" if day else "none",
                          WARNING if recent else HEALTHY if not day else None))
    behind = peak(backlog, hour)
    facts.append(fact("Inputs falling behind", f"yes: {behind:,.0f} input(s) had events waiting in the last hour"
                      if behind else "no", WARNING if behind else HEALTHY))
    delay = peak(lag)
    if delay is not None:
        facts.append(fact("Output lag, highest", f"{delay:,.0f} s in 24 h, {peak(lag, hour) or 0:,.0f} s in the last hour"))
    used, used_hour = peak(units), peak(units, hour)
    if used is not None:
        facts.append(fact("Streaming units used, highest", f"{used:g}% in 24 h, {used_hour or 0:g}% in the last hour",
                          limit_colour(used_hour)))
    return {"title": "Last 24 hours", "facts": facts, "note": (
        "From Azure's metrics. Errors and a backlog are yellow in the last hour; streaming units from 80% (red from "
        "95%: past it events wait and the output falls behind).")}


def _points(title, items):
    """Each input or output: its kind and what it points at, by name only."""
    facts = []
    for item in items or []:
        p = item.get("properties") or {}
        source = p.get("datasource") or {}
        kind = KINDS.get(source.get("type"), source.get("type") or "–")
        fields = source.get("properties") or {}
        names = [str(fields[k]) for k in TARGET_FIELDS if fields.get(k)]
        accounts = [a.get("accountName") for a in fields.get("storageAccounts") or [] if a.get("accountName")]
        where = ", ".join(accounts + names)
        role = {"Stream": "stream", "Reference": "reference data"}.get(p.get("type"), "")
        facts.append(fact(item.get("name"), f"{kind}{': ' + where if where else ''}{f' ({role})' if role else ''}"))
    return {"title": f"{title} ({len(facts)})" if facts else title,
            "facts": facts or [fact(title, "none: the job has nothing to " + ("read" if title == "Inputs" else "write to"),
                                    INFO)]}


def _why(logs, now):
    """Execution log errors and warnings by kind and input or output, most first."""
    return log_section("Why it failed, last 24 hours", logs, fact("Errors", "none logged in 24 h", HEALTHY),
                       lambda rows: _errors(rows, now))


def _errors(rows, now):
    table = [[r.get("level"), r.get("error") or "–", r.get("source") or "–", str(r.get("message") or "")[:200],
              f"{r.get('n') or 0:,.0f}", ago(moment(r.get("newest")), now)] for r in rows]
    return {"facts": [], "note": "From the job's Execution log in its workspace: errors and warnings by "
            "kind and the input or output they concern.", "table": {
                "columns": ["Level", "Kind", "Input or output", "Message", "Times", "Last"], "rows": table}}
