"""The demo's App Service apps' Details: the checkout app's domain certificate expires in 12 days, its latest
deployment failed 25 minutes ago (the one before is still live) and one of its three instances fails the health
check. The web app runs Node 16, past its end of life in Azure's runtime list. The jobs function app shows Running
while its Functions host is in error (its storage account refuses keys), on an out-of-support extension bundle."""

from .base import RG, SITE_THUMB, metric_payload, resource, rid, when
from .network import JOBS_ID

CHECKOUT_ID = rid(RG, "Microsoft.Web/sites", "demo-shop-checkout")
WEB_ID = rid(RG, "Microsoft.Web/sites", "demo-shop-web")
THUMB = SITE_THUMB


RESOURCES = [resource(RG, "Microsoft.Web/certificates", "shop-contoso-example", properties={
    "thumbprint": THUMB, "subjectName": "shop.contoso.example", "issuer": "Contoso Issuing CA",
    "expirationDate": when(days=12, hours=1)})]


def _deploy(minutes, status, active):
    return {"properties": {"status": status, "active": active, "deployer": "GitHub", "author": "N/A",
                           "start_time": when(minutes=-minutes)}}


def _site(app, kind):
    """One app's child reads; the checkout app has the story."""
    checkout = app == CHECKOUT_ID.lower()
    host = app.rsplit("/", 1)[-1]
    bindings = [{"name": f"{host}/{host}.azurewebsites.net", "properties": {"sslState": "Disabled"}}]
    if checkout:
        bindings.append({"name": f"{host}/shop.contoso.example",
                         "properties": {"sslState": "SniEnabled", "thumbprint": THUMB}})
    runtime = "NODE|16-lts" if app == WEB_ID.lower() else "NODE|22-lts"
    return {"config/web": {"properties": {"linuxFxVersion": runtime, "alwaysOn": True,
                                          "healthCheckPath": "/healthz" if checkout else None}},
            "hostnamebindings": {"value": bindings},
            "deployments": {"value": [_deploy(25, 3, False), _deploy(2 * 1440, 4, True), _deploy(9 * 1440, 4, False)]
                            if checkout else [_deploy(6 * 1440, 4, True)]},
            "slots": {"value": []},
            "instances": {"value": [{"properties": {"state": "READY", "physicalZone": z}} for z in ("1", "2", "3")]
                          if checkout else [{"properties": {"state": "UNKNOWN"}}]},
            "functions": {"value": _functions(host) if kind == "functionapp" else []},
            "host/default/properties/status": {"properties": {
                "state": "Error", "version": "4.1046.100.1",
                "extensionBundle": {"id": "Microsoft.Azure.Functions.ExtensionBundle", "version": "3.3.0"},
                "errors": ["Azure.Storage.Blobs: Key based authentication is not permitted on this storage account."]}}
            if kind == "functionapp" else None}


def _function(host, name, *bindings, disabled=False):
    return {"name": f"{host}/{name}", "properties": {"isDisabled": disabled, "config": {"bindings": list(bindings)}}}


def _functions(host):
    """A queue worker, a nightly report, an HTTP hook, a paused clean-up and a small Durable Functions order flow."""
    trigger = lambda kind, **fields: {"type": kind, "direction": "in", **fields}  # noqa: E731
    durable = lambda kind: {"type": kind, "direction": "IN"}  # noqa: E731
    return [_function(host, "process-orders", trigger("serviceBusTrigger", queueName="%ORDERS_QUEUE%")),
            _function(host, "nightly-report", trigger("timerTrigger", schedule="0 30 2 * * *")),
            _function(host, "payment-webhook", trigger("httpTrigger", methods=["post"], authLevel="function")),
            _function(host, "resize-images", trigger("blobTrigger", path="uploads/{name}")),
            _function(host, "cleanup-carts", trigger("timerTrigger", schedule="0 */15 * * * *"), disabled=True),
            _function(host, "order-flow", durable("orchestrationTrigger")),
            *(_function(host, step, durable("activityTrigger")) for step in ("reserve-stock", "charge-card", "ship"))]


def _stacks(query):
    """Azure's runtime list (webAppStacks, functionAppStacks): Node 22 current, Node 16 past its end of life."""
    if query.get("stackOsType") != "Linux":
        return {"value": []}
    minor = lambda runtime, eol: {"stackSettings": {"linuxRuntimeSettings": {  # noqa: E731
        "runtimeVersion": runtime, "endOfLifeDate": eol}}}
    return {"value": [{"name": "node", "properties": {"majorVersions": [{"minorVersions": [
        minor("NODE|22-lts", "2027-04-30T00:00:00Z"), minor("NODE|16-lts", "2023-09-11T00:00:00Z")]}]}}]}


def arm_get(lowered, query):
    """The apps' Details reads, or None."""
    if lowered in ("/providers/microsoft.web/webappstacks", "/providers/microsoft.web/functionappstacks"):
        return _stacks(query)
    if lowered == f"{CHECKOUT_ID.lower()}/providers/microsoft.insights/metrics" \
            and query.get("metricnames") == "HealthCheckStatus":
        return metric_payload("HealthCheckStatus", query, {"web0": [100] * 12, "web1": [100] * 12,
                                                           "web2": [100] * 7 + [60, 20, 0, 40, 60]})
    for app, kind in ((CHECKOUT_ID, "app"), (WEB_ID, "app"), (JOBS_ID, "functionapp")):
        prefix = f"{app.lower()}/"
        if lowered.startswith(prefix):
            return _site(app.lower(), kind).get(lowered[len(prefix):])
    return None
