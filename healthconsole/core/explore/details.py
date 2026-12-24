"""Type-specific facts worth seeing in an incident. Generic rules run for every type;
a handler per type adds what only that type has. Unknown types still get the generic part."""
import contextvars
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .. import config, ids
from ..alert_detail import duration
from ..arm import AccessDenied, ArmError, unreadable
from ..model import CRITICAL, HEALTHY, WARNING
from . import (alert_rule_details, apim_details, appconfig_details, automation_details, app_gateway, backup_vault_details,
               container_app_details, container_env_details, cosmos_details, data_factory_details, databricks_details, disk_details, elastic_pool_details,
               endpoint_details, event_hubs, identity_details, front_door_details, keyvault, logic_app_details,
               redis_enterprise_details, monitoring_details as monitoring, openai_details, redis_cache,
               search_details, service_details as services, registry_details, sql_details, sql_server, storage,
               stream_analytics_details, vault_details,
               vm_details, webapp)
from .details_parts import CERT_WARN_DAYS, ENTITY_STATUS_MEANS, Reads, age as _age, ago as _ago, expiry_fact, fact, moment as _moment

SERVICE_BUS_PARALLEL = 8


_errors = contextvars.ContextVar("details_errors", default=None)


def _tolerant(read, empty):
    """Missing child data shouldn't sink the tab; a 403 is reported with the role it needs."""
    try:
        return read() or empty
    except AccessDenied as error:
        errors = _errors.get()
        if errors is not None and str(error) not in errors:
            errors.append(str(error))
        return empty
    except ArmError:
        return empty


def _get(client, path, version, **kwargs):
    return _tolerant(lambda: client.get(path, version, tolerate=(400, 404, 409), **kwargs), {})


def _list(client, path, version):
    """Every page of a child list (`value`), with `_get`'s tolerance."""
    return _tolerant(lambda: client.get_paged(path, version), [])


def _row(client, resource_id):
    rows = client.query(f"Resources | where tolower(id) == {json.dumps(resource_id.lower())}"
                        " | project id, name, type=tolower(type), kind, location, sku, zones,"
                        " properties, identity, tags, managedBy")
    return rows[0] if rows else None


# ------------------------------------------------------------------ generic


def _generic(row):
    props = row.get("properties") or {}
    sku = row.get("sku") or {}
    facts = []
    if sku:
        facts.append(fact("SKU", " / ".join(str(sku[k]) for k in ("name", "tier", "capacity") if sku.get(k) is not None)))
    if row.get("kind"):
        facts.append(fact("Kind", row["kind"]))
    facts.append(fact("Location", row.get("location")))
    if row.get("zones"):
        facts.append(fact("Zones", ", ".join(row["zones"])))
    for key, label in (("zoneRedundant", "Zone redundant"), ("publicNetworkAccess", "Public network access"),
                       ("minimumTlsVersion", "Minimum TLS"), ("minTlsVersion", "Minimum TLS")):
        if key in props:
            facts.append(fact(label, props[key]))
    sections = [{"title": "Overview", "facts": facts}]

    connections = []
    for connection in props.get("privateEndpointConnections") or []:
        cprops = connection.get("properties") or {}
        state = (cprops.get("privateLinkServiceConnectionState") or {}).get("status")
        endpoint = (cprops.get("privateEndpoint") or {}).get("id")
        status = HEALTHY if state == "Approved" else WARNING if state == "Pending" else CRITICAL
        connections.append(fact(ids.name_of(endpoint) or connection.get("name"), state, status))
    if connections:
        sections.append({"title": "Private endpoint connections", "facts": connections})
    return sections


# ------------------------------------------------------------- per type


def _sites(client, row, eol_days=None):
    return webapp.sections(client, row, _tolerant, *(() if eol_days is None else (eol_days,)))


def _plan(client, row):
    props = row.get("properties") or {}
    return [{"title": "App Service plan", "facts": [
        fact("Status", props.get("status"), HEALTHY if props.get("status") == "Ready" else WARNING),
        fact("Apps on the plan", props.get("numberOfSites")),
        fact("Instances", (row.get("sku") or {}).get("capacity")),
        fact("Maximum instances", props.get("maximumNumberOfWorkers")),
        fact("Elastic scale", props.get("elasticScaleEnabled")),
    ]}]


def _redis(client, row):
    return redis_cache.sections(client, row, _tolerant)


def _storage(client, row):
    return storage.sections(client, row, _tolerant)


def _event_hubs(client, row):
    return event_hubs.sections(client, row, _tolerant)


# ------------------------------------------------------------- Service Bus

def _entity(kind, name, props):
    """A queue, topic or subscription as the page shows it: counts, how full, when it was last used."""
    counts = props.get("countDetails") or {}
    size, max_mb = props.get("sizeInBytes"), props.get("maxSizeInMegabytes")
    return {"kind": kind, "name": name, "props": props, "status": props.get("status"),
            "active": counts.get("activeMessageCount"), "dead": counts.get("deadLetterMessageCount"),
            "transfer_dead": counts.get("transferDeadLetterMessageCount"), "scheduled": counts.get("scheduledMessageCount"),
            "full": size * 100 / (max_mb * 2**20) if size is not None and max_mb else None, "max_mb": max_mb,
            "used": _moment(props.get("accessedAt"))}


def _size(megabytes):
    return f"{megabytes / 1024:g} GB" if megabytes >= 1024 else f"{megabytes:g} MB"


def _full_text(entity):
    return f"{entity['full']:.0f}% of {_size(entity['max_mb'])}" if entity["full"] is not None else None


def _problems(entity, options, now):
    """(status, urgency, what's wrong) for one entity, most urgent first (0): not Active, nearly full, a reader
    that stopped, messages it couldn't forward, then dead letters (they stay until cleared, so they can be old)."""
    found, status, full, idle = [], entity["status"], entity["full"], options["idle_minutes"]
    if status not in (None, "Active"):
        found.append((WARNING, 0, f"{status}: {ENTITY_STATUS_MEANS.get(status, 'not Active')}"))
    if full is not None and full >= options["full_warning_percent"]:
        found.append((CRITICAL if full >= options["full_critical_percent"] else WARNING, 1,
                      f"{_full_text(entity)} full: senders are refused once it's full"))
    if idle and entity["active"] and entity["used"] and (now - entity["used"]).total_seconds() > idle * 60:
        found.append((WARNING, 2, f"{entity['active']:,} waiting, nothing sent or read for {_age(entity['used'], now)}: "
                                  "is its reader running?"))
    if entity["transfer_dead"]:
        found.append((WARNING, 3, f"{entity['transfer_dead']:,} couldn't be forwarded"))
    if entity["dead"]:
        found.append((WARNING, 4, f"{entity['dead']:,} dead-lettered"))
    return found


ATTENTION_NOTES = {
    3: "Couldn't be forwarded: messages it failed to pass on to the queue in Forwards to.",
    4: "Dead-lettered: messages Service Bus gave up delivering, after the tries in Delivery rules below. They stay "
       "until someone clears them, so a count can be old.",
}


def _attention(entities, options, now):
    """One row per queue, topic or subscription, its problems joined: red first, then the most urgent problem, then
    the most dead-lettered. What a dead letter is, is said once above the rows."""
    rank, rows, kinds = {CRITICAL: 0, WARNING: 1}, [], set()
    for entity in entities:
        found = _problems(entity, options, now)
        if not found:
            continue
        kinds |= {urgency for _, urgency, _ in found}
        worst = min((status for status, _, _ in found), key=rank.get)
        key = (rank[worst], min(urgency for _, urgency, _ in found), -(entity["dead"] or 0))
        rows.append((key, {**fact(entity["name"], " · ".join(text for *_, text in found), worst), "kind": entity["kind"]}))
    if not rows:
        return {"title": "Needs attention", "facts": [
            fact("Queues, topics and subscriptions", "nothing full, waiting unread, failing to forward or dead-lettered", HEALTHY)]}
    note = " ".join(text for urgency, text in sorted(ATTENTION_NOTES.items()) if urgency in kinds)
    return {"title": "Needs attention", "note": note, "facts": [row for _, row in sorted(rows, key=lambda r: r[0])]}


def _lifetime(text):
    """A message time to live: Azure writes "never" as about 29,000 years."""
    match = re.match(r"^P(\d+)D", text or "")
    return "never" if match and int(match.group(1)) > 36500 else duration(text)


RULES_COLUMNS = ["Dead-lettered after", "Lock", "Expired messages", "Forwards to", "Dead letters go to"]


def _rules_row(entity):
    props, ttl = entity["props"], _lifetime(entity["props"].get("defaultMessageTimeToLive"))
    expired = ("never expire" if ttl == "never" else f"dead-lettered after {ttl}"
               if props.get("deadLetteringOnMessageExpiration") else f"dropped after {ttl}")
    tries = props.get("maxDeliveryCount")
    return [entity["name"], f"{tries} tries" if tries else None, duration(props.get("lockDuration")),
            expired, props.get("forwardTo"), props.get("forwardDeadLetteredMessagesTo") or "its own dead-letter queue"]


def _subscriptions(client, namespace_id, topics, version):
    """Each topic's subscriptions, read side by side: that's where a topic's messages wait and dead-letter."""
    def read(topic):
        return [_entity("Subscription", f"{topic} / {s.get('name')}", s.get("properties") or {})
                for s in _list(client, f"{namespace_id}/topics/{topic}/subscriptions", version)]
    with ThreadPoolExecutor(max_workers=SERVICE_BUS_PARALLEL) as pool:
        futures = [pool.submit(contextvars.copy_context().run, read, t["name"]) for t in topics]
        return [entity for future in futures for entity in future.result()]


def _most_dead_lettered(entity):
    return -(entity["dead"] or 0)


def _service_bus(client, row, options, now=None):
    """`options`: the `servicebus` settings (how full is yellow or red, and how long unread counts as stuck)."""
    now, version = now or datetime.now(timezone.utc), client.api_version(row["id"])
    queues = sorted((_entity("Queue", q.get("name"), q.get("properties") or {})
                     for q in _list(client, f"{row['id']}/queues", version)), key=_most_dead_lettered)
    topics = [_entity("Topic", t.get("name"), t.get("properties") or {}) for t in _list(client, f"{row['id']}/topics", version)]
    subs = sorted(_subscriptions(client, row["id"], topics, version), key=_most_dead_lettered)
    if not (queues or topics):
        return []
    sections = [_attention(queues + topics + subs, options, now)]
    if queues:
        sections.append({"title": f"Queues ({len(queues)})", "table": {
            "columns": ["Queue", "Status", "Active", "Dead-lettered", "Couldn't forward", "Scheduled", "Full", "Last used"],
            "rows": [[q["name"], q["status"], q["active"], q["dead"], q["transfer_dead"], q["scheduled"], _full_text(q),
                      _ago(q["used"], now)] for q in queues]}})
    if topics:
        sections.append({"title": f"Topics ({len(topics)})", "table": {
            "columns": ["Topic", "Status", "Subscriptions", "Full", "Last used"],
            "rows": [[t["name"], t["status"], t["props"].get("subscriptionCount"), _full_text(t), _ago(t["used"], now)]
                     for t in topics]}})
    if subs:
        sections.append({"title": f"Topic subscriptions ({len(subs)})", "table": {
            "columns": ["Topic / subscription", "Status", "Active", "Dead-lettered", "Couldn't forward", "Last used"],
            "rows": [[s["name"], s["status"], s["active"], s["dead"], s["transfer_dead"], _ago(s["used"], now)] for s in subs]}})
    for title, first, entities in (("Delivery rules: queues", "Queue", queues),
                                   ("Delivery rules: topic subscriptions", "Topic / subscription", subs)):
        if entities:
            sections.append({"title": f"{title} ({len(entities)})", "table": {
                "columns": [first, *RULES_COLUMNS], "rows": [_rules_row(e) for e in entities]}})
    return sections


def _key_vault(client, row, warn_days=CERT_WARN_DAYS, critical_days=7):
    sections, result = Reads.all(  # side by side: the audit log and the expiry listing can each take seconds
        lambda: vault_details.sections(client, row, _tolerant),
        lambda: keyvault.expiry(client, row["id"], warn_days, critical_days, max_pages=keyvault.PAGE_MAX_PAGES))
    for kind in keyvault.KINDS:
        items = result.get(kind) or []
        sections.append({"title": f"{kind.capitalize()} ({len(items)}): expiry, names only",
                         "note": f"Green: fine. Yellow: expires within {warn_days} days. "
                                 f"Red: expired or within {critical_days} days. "
                                 "Grey: no expiry date, or disabled. Values are never read.",
                         "facts": [
            fact(i["name"], f"{i['note']}" + (f" ({i['expires']})" if i["expires"] else ""), i["status"])
            for i in items] or [fact(f"No {kind}", "this vault has none, or none are visible to you")]})
    errors = _errors.get()
    if errors is not None:
        errors.extend(e for e in result["errors"] if e not in errors)
    return sections


def _flexible_server(client, row):
    props = row.get("properties") or {}
    ha = props.get("highAvailability") or {}
    disk = props.get("storage") or {}
    state = props.get("state")
    return [{"title": "Server", "facts": [
        fact("State", state, HEALTHY if state == "Ready" else WARNING),
        fact("Version", props.get("version")),
        fact("High availability", f"{ha.get('mode')} ({ha.get('state')})" if ha.get("mode") else "disabled"),
        fact("Replication role", props.get("replicationRole")),
        fact("Storage", f"{disk.get('storageSizeGB')} GB, autogrow {disk.get('autoGrow')}"),
    ]}]


def _aks(client, row):
    props = row.get("properties") or {}
    return [{"title": "Cluster", "facts": [
        fact("Kubernetes version", props.get("currentKubernetesVersion")),
        fact("Power state", (props.get("powerState") or {}).get("code"),
             HEALTHY if (props.get("powerState") or {}).get("code") == "Running" else WARNING),
        fact("Tier", (row.get("sku") or {}).get("tier")),
        fact("Private cluster", (props.get("apiServerAccessProfile") or {}).get("enablePrivateCluster")),
        fact("Network plugin", (props.get("networkProfile") or {}).get("networkPlugin")),
        fact("Auto-upgrade", (props.get("autoUpgradeProfile") or {}).get("upgradeChannel")),
        fact("Container Insights", (props.get("addonProfiles") or {}).get("omsagent", {}).get("enabled")
             or (props.get("azureMonitorProfile") or {}).get("containerInsights", {}).get("enabled")),
    ]}]


def _certificate(client, row):
    props = row.get("properties") or {}
    return [{"title": "Certificate", "facts": [
        expiry_fact("Expires", props.get("expirationDate")),
        fact("Subject", props.get("subjectName")),
        fact("Issuer", props.get("issuer")),
    ]}]


# Handlers that take the tab's tolerant reader: one refused read doesn't sink the rest.
TOLERANT_HANDLERS = {
    "microsoft.insights/metricalerts": monitoring.alert_rule,
    "microsoft.insights/activitylogalerts": monitoring.alert_rule,
    "microsoft.insights/scheduledqueryrules": monitoring.alert_rule,
    "microsoft.insights/actiongroups": monitoring.action_group,
    "microsoft.alertsmanagement/smartdetectoralertrules": alert_rule_details.smart_detector,
    "microsoft.alertsmanagement/actionrules": alert_rule_details.processing_rule,
    "microsoft.automation/automationaccounts": automation_details.sections,
    "microsoft.appconfiguration/configurationstores": appconfig_details.sections,
    "microsoft.streamanalytics/streamingjobs": stream_analytics_details.sections,
    "microsoft.search/searchservices": search_details.sections,
    "microsoft.insights/autoscalesettings": monitoring.autoscale_setting,
    "microsoft.insights/components": monitoring.component,
    "microsoft.operationalinsights/workspaces": monitoring.workspace,
    "microsoft.network/loadbalancers": services.load_balancer,
    "microsoft.compute/virtualmachinescalesets": services.scale_set,
    "microsoft.datafactory/factories": data_factory_details.sections,
    "microsoft.containerregistry/registries": registry_details.sections,
    "microsoft.databricks/workspaces": databricks_details.sections,
    "microsoft.recoveryservices/vaults": backup_vault_details.sections,
    "microsoft.compute/virtualmachines": vm_details.sections,
    "microsoft.compute/disks": disk_details.sections,
    "microsoft.logic/workflows": logic_app_details.workflow,
    "microsoft.web/connections": logic_app_details.connection,
    "microsoft.network/privateendpoints": endpoint_details.sections,
    "microsoft.managedidentity/userassignedidentities": identity_details.sections,
    "microsoft.eventgrid/systemtopics": services.system_topic,
    "microsoft.documentdb/databaseaccounts": cosmos_details.sections,
    "microsoft.sql/servers/databases": sql_details.sections,
    "microsoft.sql/servers": sql_server.sections,
    "microsoft.sql/servers/elasticpools": elastic_pool_details.sections,
    "microsoft.cache/redisenterprise": redis_enterprise_details.sections,
    "microsoft.app/managedenvironments": container_env_details.environment,
    "microsoft.app/jobs": container_env_details.job,
}

HANDLERS = {
    "microsoft.web/sites": _sites,
    "microsoft.web/serverfarms": _plan,
    "microsoft.web/certificates": _certificate,
    "microsoft.cache/redis": _redis,
    "microsoft.storage/storageaccounts": _storage,
    "microsoft.eventhub/namespaces": _event_hubs,
    "microsoft.keyvault/vaults": _key_vault,
    "microsoft.dbforpostgresql/flexibleservers": _flexible_server,
    "microsoft.dbformysql/flexibleservers": _flexible_server,
    "microsoft.containerservice/managedclusters": _aks,
}


def details(client, resource_id, expiry_warning_days=CERT_WARN_DAYS, expiry_critical_days=7, service_bus=None,
            eol_days=None, app_gateway_limits=None, vault_entry=None, model_retire_days=None):
    try:
        row = _row(client, resource_id)
    except ArmError as error:
        return {"sections": [], "errors": [str(error)]}
    if not row:
        return {"sections": [], "errors": [unreadable(client, resource_id)]}
    sections = _generic(row)
    handler = HANDLERS.get(row["type"])
    errors = []
    token = _errors.set(errors)
    try:
        if row["type"] == "microsoft.keyvault/vaults":
            sections += _key_vault(client, row, expiry_warning_days, expiry_critical_days)
        elif row["type"] == "microsoft.web/sites":
            sections += _sites(client, row, eol_days)
        elif row["type"] == "microsoft.network/applicationgateways":
            sections += app_gateway.sections(client, row, _tolerant, app_gateway_limits, vault_entry)
        elif row["type"] == "microsoft.apimanagement/service":
            sections += apim_details.sections(client, row, _tolerant, app_gateway_limits or config.DEFAULTS["app_gateway"])
        elif row["type"] == "microsoft.cdn/profiles":
            sections += front_door_details.sections(client, row, _tolerant, app_gateway_limits or config.DEFAULTS["app_gateway"])
        elif row["type"] == "microsoft.cognitiveservices/accounts":
            sections += openai_details.sections(client, row, _tolerant, app_gateway_limits or config.DEFAULTS["app_gateway"],
                                                model_retire_days or config.DEFAULTS["vulnerabilities"]["model_retirement_warning_days"])
        elif row["type"] == "microsoft.app/containerapps":
            sections += container_app_details.sections(client, row, _tolerant, app_gateway_limits or config.DEFAULTS["app_gateway"])
        elif row["type"] in TOLERANT_HANDLERS:
            sections += TOLERANT_HANDLERS[row["type"]](client, row, _tolerant)
        elif row["type"] == "microsoft.servicebus/namespaces":
            sections += _service_bus(client, row, service_bus or config.DEFAULTS["servicebus"])
        elif handler:
            sections += handler(client, row)
    except ArmError as error:
        errors.append(str(error))
    finally:
        _errors.reset(token)
    return {"sections": sections, "errors": errors}
