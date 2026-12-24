"""Scaling a resource does itself, from its own record: no autoscale setting is involved. One function per type, each
returning Scaling tab items ({kind, name, current, min, max, status, detail}, and `settings` rows where there are any)."""
from ..model import INFO

GATEWAY = "microsoft.network/applicationgateways"
PLAN = "microsoft.web/serverfarms"
SITE = "microsoft.web/sites"
AKS = "microsoft.containerservice/managedclusters"
AUTOSCALER = {  # the cluster autoscaler's own names for the settings people ask about first
    "scan-interval": "How often it checks for pending pods",
    "scale-down-delay-after-add": "Wait after adding a node before removing any",
    "scale-down-unneeded-time": "How long a node is unneeded before it is removed",
    "scale-down-utilization-threshold": "A node is unneeded below this share of its requests",
    "max-node-provision-time": "How long it waits for a new node",
    "expander": "Which pool it grows first",
    "skip-nodes-with-system-pods": "Never removes nodes running system pods",
    "skip-nodes-with-local-storage": "Never removes nodes with local storage",
    "balance-similar-node-groups": "Keeps similar pools the same size",
}


def item(kind, name, current=None, low=None, high=None, detail="", status=INFO, **extra):
    return {"kind": kind, "name": name, "current": current, "min": low, "max": high, "status": status, "detail": detail,
            **extra}


def _gateway(row, props, name):
    """properties.autoscaleConfiguration, else properties.sku.capacity: a gateway's top-level sku is empty."""
    auto, sku = props.get("autoscaleConfiguration") or {}, props.get("sku") or {}
    if auto:
        low, high = auto.get("minCapacity"), auto.get("maxCapacity")
        return [item("autoscale (built in)", name, None, low, high,
                     f"{sku.get('tier') or 'v2'} autoscales between {low} and {high if high else 'no set maximum'} instances.")]
    if isinstance(sku.get("capacity"), (int, float)):
        return [item("fixed", name, int(sku["capacity"]), detail=f"{sku.get('tier') or ''} runs a fixed {int(sku['capacity'])} "
                     "instance(s); no autoscale.".strip())]
    return []


def elastic(row):
    """A plan that scales by itself (automatic scaling, or an Elastic Premium / Workflow Standard plan)."""
    return bool((row.get("properties") or {}).get("elasticScaleEnabled")) or (row.get("kind") or "").lower() == "elastic"


def _plan(row, props, name):
    if not elastic(row):
        return []
    low = (row.get("sku") or {}).get("capacity")
    high = props.get("maximumElasticWorkerCount")
    return [item("automatic scaling", name, props.get("currentNumberOfWorkers"), low, high,
                 f"Azure adds instances for incoming load, from {low} always ready up to {high}; each app can set its own "
                 "always-ready count and limit (on the app's Scaling tab).")]


def site(row, plan):
    """An app's own limits: only meaningful on a plan that scales by itself, or on Flex Consumption."""
    props = row.get("properties") or {}
    config = props.get("siteConfig") or {}  # named fields only: siteConfig also holds app settings
    flex = ((props.get("functionAppConfig") or {}).get("scaleAndConcurrency") or {})
    name = row.get("name") or ""
    if flex:
        ready = sum(int(r.get("instanceCount") or 0) for r in flex.get("alwaysReady") or [])
        return [item("Flex Consumption", name, None, ready, flex.get("maximumInstanceCount"),
                     f"Up to {flex.get('maximumInstanceCount')} instances of {flex.get('instanceMemoryMB')} MB; {ready} always ready.")]
    if not plan or not elastic(plan):
        return []
    limit = config.get("functionAppScaleLimit") or config.get("elasticWebAppScaleLimit") or None
    ready = config.get("minimumElasticInstanceCount")
    warm = config.get("preWarmedInstanceCount")
    return [item("app's own limits", name, None, ready, limit,
                 f"{ready} always ready{f', {warm} pre-warmed' if warm else ''}; "
                 + (f"at most {limit} instances." if limit else "no limit of its own: up to the plan's maximum."))]


def _event_hubs(row, props, name):
    if not props.get("isAutoInflateEnabled"):
        return []
    return [item("auto-inflate", name, (row.get("sku") or {}).get("capacity"), None, props.get("maximumThroughputUnits"),
                 f"Throughput units grow by themselves up to {props.get('maximumThroughputUnits')}; they don't shrink back.")]


def pause_text(props):
    """A serverless SQL database's pause delay in words."""
    pause = props.get("autoPauseDelay")
    return "never pauses" if pause in (None, -1) else f"pauses after {pause} minutes without use"


def _database(row, props, name):
    sku = row.get("sku") or {}
    if "_S_" not in (sku.get("name") or ""):
        return []
    return [item("serverless", name, None, props.get("minCapacity"), sku.get("capacity"),
                 f"vCores move between {props.get('minCapacity')} and {sku.get('capacity')} with load; {pause_text(props)}.")]


def _container_app(row, props, name):
    scale = (props.get("template") or {}).get("scale") or {}
    if not scale:
        return []
    rules = []
    for rule in scale.get("rules") or []:
        trigger = next((k for k in ("http", "tcp", "azureQueue", "custom") if rule.get(k)), "")
        block = rule.get(trigger) or {}
        meta = ", ".join(f"{k} {v}" for k, v in (block.get("metadata") or {}).items())  # no auth: it names secrets
        rules.append([rule.get("name") or "", " ".join(filter(None, [block.get("type") if trigger == "custom" else trigger, meta]))])
    low, high = scale.get("minReplicas"), scale.get("maxReplicas")
    return [item("replicas", name, None, low, high, f"Between {low} and {high} replicas"
                 + (", by the rules below." if rules else ", by HTTP traffic (no rules of its own)."), settings=rules)]


def _kusto(row, props, name):
    auto = props.get("optimizedAutoscale") or {}
    if not auto.get("isEnabled"):
        return []
    return [item("optimized autoscale", name, (row.get("sku") or {}).get("capacity"), auto.get("minimum"), auto.get("maximum"),
                 f"Azure sizes it between {auto.get('minimum')} and {auto.get('maximum')} instances from its use.")]


def _cluster(row, props, name):
    profile, pools = props.get("autoScalerProfile") or {}, props.get("agentPoolProfiles") or []
    on = sum(1 for p in pools if p.get("enableAutoScaling"))
    if not profile or not on:
        return []
    settings = sorted(([AUTOSCALER.get(k, k), str(v)] for k, v in profile.items() if v not in (None, "")),
                      key=lambda pair: (pair[0] not in AUTOSCALER.values(), pair[0]))
    return [item("cluster autoscaler", name, detail=f"On for {on} of {len(pools)} node pool{'s' if len(pools) != 1 else ''}; "
                 "below, how it adds and removes their nodes.", status=None, settings=settings)]


BY_TYPE = {GATEWAY: _gateway, PLAN: _plan, "microsoft.eventhub/namespaces": _event_hubs, "microsoft.sql/servers/databases": _database,
           "microsoft.app/containerapps": _container_app, "microsoft.kusto/clusters": _kusto, AKS: _cluster}


def items(row, name):
    """What the resource's own record says about its scaling; [] for a type without any."""
    read = BY_TYPE.get((row.get("type") or "").lower())
    return read(row, row.get("properties") or {}, name) if read else []
