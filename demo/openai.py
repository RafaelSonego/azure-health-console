"""The Azure OpenAI story (`demo-shop-openai`): a gpt-35-turbo deployment Azure disabled when its model retired, a
gpt-4o version retiring in 20 days that won't move by itself and one that will, the chat deployment throttled in the
last hour (the jobs app, named from the request logs) at 90% of its tokens a minute, a provisioned deployment 92% used,
and key access still on."""

from .base import RG, log_table, metric_payload, resource, rid, sends_logs, when
from .storage import JOBS_MI

OPENAI_ID = rid(RG, "Microsoft.CognitiveServices/accounts", "demo-shop-openai")
RESOURCES = [{**resource(RG, "Microsoft.CognitiveServices/accounts", "demo-shop-openai", kind="OpenAI", sku={"name": "S0"},
                         properties={"provisioningState": "Succeeded", "customSubDomainName": "demo-shop-openai",
                                     "publicNetworkAccess": "Enabled", "disableLocalAuth": False}), "kind": "OpenAI"}]
# A Language account whose name says "openai": Details says what it really is.
LANGUAGE_ID = rid(RG, "Microsoft.CognitiveServices/accounts", "demo-shop-reviews-openai")
RESOURCES.append({**resource(RG, "Microsoft.CognitiveServices/accounts", "demo-shop-reviews-openai", kind="TextAnalytics",
                             sku={"name": "S"}, properties={"provisioningState": "Succeeded"}), "kind": "TextAnalytics"})


def _deployment(name, model, version, sku, capacity, upgrade, tokens=None, state="Succeeded", rai=None):
    limits = [{"key": "request", "renewalPeriod": 10, "count": capacity}] + (
        [{"key": "token", "renewalPeriod": 60, "count": tokens}] if tokens else [])
    return {"name": name, "sku": {"name": sku, "capacity": capacity}, "properties": {
        "model": {"format": "OpenAI", "name": model, "version": version}, "provisioningState": state,
        "versionUpgradeOption": upgrade, "rateLimits": limits, **({"raiPolicyName": rai} if rai else {})}}


DEPLOYMENTS = [_deployment("chat", "gpt-4o", "2024-05-13", "Standard", 30, "NoAutoUpgrade", 30000, rai="shop-strict"),
               _deployment("chat-next", "gpt-4o", "2024-05-13", "GlobalStandard", 50, "OnceNewDefaultVersionAvailable", 50000),
               _deployment("search-embed", "text-embedding-3-small", "1", "Standard", 120, "OnceNewDefaultVersionAvailable", 120000),
               _deployment("legacy-chat", "gpt-35-turbo", "1106", "Standard", 20, "NoAutoUpgrade", 20000, state="Disabled"),
               _deployment("ptu", "gpt-4o", "2024-05-13", "ProvisionedManaged", 50, "OnceNewDefaultVersionAvailable")]
MODELS = [{"name": "gpt-4o", "version": "2024-05-13", "deprecation": {"inference": when(days=60)},
           "skus": [{"name": "Standard", "deprecationDate": when(days=20)}, {"name": "GlobalStandard", "deprecationDate": when(days=25)},
                    {"name": "ProvisionedManaged", "deprecationDate": when(days=24)}]},
          {"name": "text-embedding-3-small", "version": "1", "deprecation": {"inference": when(days=500)}, "skus": []}]
DAY = 288
REQUESTS = {(("ModelDeploymentName", "chat"), ("StatusCode", "200")): [40] * DAY,
            (("ModelDeploymentName", "chat"), ("StatusCode", "429")): [0] * 276 + [6] * 12,
            (("ModelDeploymentName", "search-embed"), ("StatusCode", "200")): [90] * DAY,
            (("ModelDeploymentName", "search-embed"), ("StatusCode", "403")): [0] * 200 + [1] * 3 + [0] * 85,
            (("ModelDeploymentName", "ptu"), ("StatusCode", "200")): [25] * DAY,
            (("ModelDeploymentName", "ptu"), ("StatusCode", "500")): [0] * 280 + [1] * 8}
TOKENS = {(("ModelDeploymentName", "chat"),): [18000] * 50 + [27000] * 10,
          (("ModelDeploymentName", "search-embed"),): [30000] * 60}
PROVISIONED = {(("ModelDeploymentName", "ptu"),): [55] * 276 + [92] * 12}
LOGS = [{"code": 429, "op": "ChatCompletions_Create", "deployment": "chat", "oid": JOBS_MI, "ip": "10.40.2.0",
         "hits": 66, "recent": 66, "newest": when(minutes=-1)},
        {"code": 429, "op": "ChatCompletions_Create", "deployment": "chat", "oid": "", "ip": "20.48.10.0",
         "hits": 12, "recent": 12, "newest": when(minutes=-4)},
        {"code": 403, "op": "Embeddings_Create", "deployment": "search-embed", "oid": "", "ip": "52.60.1.0",
         "hits": 3, "recent": 0, "newest": when(hours=-7)}]
LOG_COLUMNS = ["code", "op", "deployment", "oid", "ip", "hits", "recent", "newest"]


def _metrics(query):
    name = query.get("metricnames")
    found = {"ModelRequests": REQUESTS, "TotalTokens": TOKENS, "AzureOpenAIProvisionedManagedUtilizationV2": PROVISIONED,
             "AzureOpenAITimeToResponse": {"": [900] * 23 + [2400]}}.get(name, {})
    return metric_payload(name, query, found)


def arm_get(lowered, query):
    """The account's deployments, models, metrics and diagnostic settings, or None."""
    base = OPENAI_ID.lower()
    answers = {f"{base}/deployments": lambda: {"value": DEPLOYMENTS}, f"{base}/models": lambda: {"value": MODELS},
               f"{base}/providers/microsoft.insights/metrics": lambda: _metrics(query),
               f"{base}/providers/microsoft.insights/diagnosticsettings": lambda: sends_logs("RequestResponse")}
    found = answers.get(lowered)
    return found() if found else None


def logs():
    return log_table(LOG_COLUMNS, LOGS)
