"""The API Management service's Details story (`demo-shop-apim`): its unit is 86% busy in the last hour; the orders
backend answers 5xx and the gateway can't reach catalog, its logs say which and why; a client certificate the orders
backend presents expired three days ago, a partner's no backend uses expired long ago; a subscription is suspended."""

from .base import RG, log_table, metric_payload, resource, rid, sends_logs, when

APIM_ID = rid(RG, "Microsoft.ApiManagement/service", "demo-shop-apim")


RESOURCES = [resource(RG, "Microsoft.ApiManagement/service", "demo-shop-apim",
                      sku={"name": "Standard", "capacity": 1}, properties={
                          "provisioningState": "Succeeded", "platformVersion": "stv2", "virtualNetworkType": "External",
                          "gatewayUrl": "https://demo-shop-apim.azure-api.net", "publicIPAddresses": ["20.48.10.7"],
                          "privateIPAddresses": ["10.40.6.4"],
                          "hostnameConfigurations": [
                              {"type": "Proxy", "hostName": "demo-shop-apim.azure-api.net"},
                              {"type": "Proxy", "hostName": "api.contoso.example", "certificate": {"expiry": when(days=20)},
                               "keyVaultId": "https://demo-shop-kv.vault.azure.net/secrets/api-domain"}]})]
DAY = 288  # 5-minute points in 24 h, oldest first; the oldest of the last 12 falls just before the hour
CODES = {(("GatewayResponseCodeCategory", "2xx"), ("BackendResponseCodeCategory", "2xx")): [900] * DAY,
         (("GatewayResponseCodeCategory", "4xx"), ("BackendResponseCodeCategory", "None")): [6] * DAY,
         (("GatewayResponseCodeCategory", "5xx"), ("BackendResponseCodeCategory", "5xx")): [0] * 260 + [10] * 17 + [40] * 11,
         (("GatewayResponseCodeCategory", "5xx"), ("BackendResponseCodeCategory", "None")): [0] * 277 + [12] * 11}
HOURLY = {"LastErrorReason": {(("LastErrorReason", "BackendConnectionFailure"),): [0] * 23 + [132],
                              (("LastErrorReason", "SubscriptionKeyInvalid"),): [72] * 24},
          "ApiId": {(("ApiId", "orders"),): [0] * 22 + [170, 440], (("ApiId", "catalog"),): [0] * 23 + [132]}}
FIVE = {"Capacity": {(("Location", "Canada Central"),): [40] * 276 + [78, 82, 86, 84, 80, 83, 85, 86, 81, 79, 84, 86]},
        "NetworkConnectivity": {(("ResourceType", t),): [1] * 12 for t in ("BlobStorage", "KeyVault", "SQL", "Metrics")}}
LOGS = [{"api": "orders", "op": "PlaceOrder", "code": 502, "backend": 502, "host": "demo-shop-orders.azurewebsites.net",
         "reason": "", "source": "", "section": "", "n": 610, "recent": 440, "seen": when(minutes=-2)},
        {"api": "catalog", "op": "ListProducts", "code": 500, "backend": None, "host": "demo-shop-catalog.internal",
         "reason": "BackendConnectionFailure", "source": "forward-request", "section": "backend", "n": 132, "recent": 132,
         "seen": when(minutes=-1)},
        {"api": "orders", "op": "GetOrder", "code": 500, "backend": None, "host": "", "reason": "ExpressionValueEvaluationFailure",
         "source": "set-variable[1]", "section": "inbound", "n": 9, "recent": 0, "seen": when(hours=-6)}]
LOG_COLUMNS = ["api", "op", "code", "backend", "host", "reason", "source", "section", "n", "recent", "seen"]
CERTS = f"{APIM_ID}/certificates"
BACKENDS = [{"name": "orders", "properties": {"title": "Orders API", "url": "https://demo-shop-orders.azurewebsites.net/api",
                                              "credentials": {"certificateIds": [f"{CERTS}/orders-client"]}}},
            *[{"name": n, "properties": {"title": "Catalog API", "url": "https://demo-shop-catalog.internal?code=hidden"}}
              for n in ("catalog", "catalog-search", "catalog-images")],
            {"name": "payments", "properties": {"type": "Pool", "circuitBreaker": {"rules": [{"name": "trip"}]}}}]
SUBSCRIPTIONS = [{"name": "web", "properties": {"displayName": "Shop web", "state": "active"}},
                 {"name": "mobile", "properties": {"displayName": "Shop mobile", "state": "active",
                                                   "expirationDate": when(days=12)}},
                 {"name": "partner", "properties": {"displayName": "Partner feed", "state": "suspended"}}]
CERTIFICATES = [{"name": "orders-client", "properties": {"subject": "CN=orders-client", "expirationDate": when(days=-3)}},
                {"name": "old-partner", "properties": {"subject": "CN=old-partner", "expirationDate": when(days=-40)}},
                {"name": "signing", "properties": {"subject": "CN=signing", "expirationDate": when(days=200)}}]


def _metrics(query):
    name, wanted = query.get("metricnames"), query.get("$filter") or ""
    if name == "Requests":
        if "LastErrorReason" in wanted or "ApiId" in wanted:
            return metric_payload(name, query, HOURLY["LastErrorReason" if "LastErrorReason" in wanted else "ApiId"])
        return metric_payload(name, query, CODES)
    if name in FIVE:
        return metric_payload(name, query, FIVE[name])
    found = {"Duration": [180] * 23 + [420], "BackendDuration": [150] * 23 + [380]}.get(name)
    return metric_payload(name, query, {"": found} if found else {})


def _listed(items, query):
    """A list read; `$filter` on state and `$top` with Azure's count, as the subscriptions list answers them."""
    state = (query.get("$filter") or "").partition("state eq '")[2].rstrip("'")
    found = [i for i in items if not state or i["properties"].get("state") == state]
    return {"value": found[:int(query["$top"])] if query.get("$top") else found, "count": len(found)}


def arm_get(lowered, query):
    """The service's metrics, child lists and diagnostic settings, or None."""
    base = APIM_ID.lower()
    if not lowered.startswith(base):
        return None
    rest = lowered[len(base):]
    answers = {"/providers/microsoft.insights/metrics": lambda: _metrics(query),
               "/providers/microsoft.insights/diagnosticsettings": lambda: sends_logs("GatewayLogs"),
               "/apis": lambda: _listed([{"name": n} for n in ("orders", "catalog", "payments", "search")], query),
               "/products": lambda: _listed([{"name": n} for n in ("starter", "partners")], query),
               "/backends": lambda: {"value": BACKENDS},
               "/subscriptions": lambda: _listed(SUBSCRIPTIONS, query),
               "/certificates": lambda: {"value": CERTIFICATES},
               "/loggers": lambda: {"value": [{"name": "insights", "properties": {"loggerType": "applicationInsights"}}]}}
    found = answers.get(rest)
    return found() if found else None


def logs():
    return log_table(LOG_COLUMNS, LOGS)
