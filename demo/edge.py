"""The demo's edge and monitoring, for the Network tabs of what isn't in a subnet. The Front Door's east origin fails
every probe and its shop domain is due for revalidation; its WAF only detects. The legacy App Insights has public
access off and no private link scope, so it gets nothing; the logs workspace sits in a scope. The web security group
holds no NIC though a rule names it, and the storage account is only learning in its perimeter. The legacy data
collection endpoint has public access off and no scope, so the machine on its rule can't send anything. For the Front
Door's Details: the east origin times out now (its 504s turn the last hour yellow), the shop domain's certificate is
due while its validation waits, www serves a Key Vault certificate pinned to one version, and its WAF logs SQL injection."""

from . import backup
from .base import LOGS_WORKSPACE, RG, SUBSCRIPTION_ID, log_table, metric_payload, resource, rid, sends_logs, when
from .network import STORAGE_ID

FD_ID = rid(RG, "Microsoft.Cdn/profiles", "demo-shop-fd")
ENDPOINT_ID, GROUP_ID = f"{FD_ID}/afdEndpoints/demo-shop", f"{FD_ID}/originGroups/web"
DOMAINS = {"www": ("www.shop.contoso.example", "Approved"), "shop": ("shop.contoso.example", "PendingRevalidation")}
WAF_ID = rid(RG, "Microsoft.Network/frontdoorWebApplicationFirewallPolicies", "demoshopwaf")
LOGS_ID = LOGS_WORKSPACE
AI_ID = rid(RG, "Microsoft.Insights/components", "demo-shop-ai")
SCOPE_ID = rid(RG, "Microsoft.Insights/privateLinkScopes", "demo-shop-ampls")
DCE_ID = rid(RG, "Microsoft.Insights/dataCollectionEndpoints", "demo-shop-dce")
LEGACY_DCE_ID = rid(RG, "Microsoft.Insights/dataCollectionEndpoints", "demo-legacy-dce")
RULES = {"demo-shop-syslog": DCE_ID, "demo-legacy-perf": LEGACY_DCE_ID}
NSP_ID = rid(RG, "Microsoft.Network/networkSecurityPerimeters", "demo-shop-nsp")
ORIGINS = {"central": "demo-shop-web.azurewebsites.net", "east": "demo-shop-east.azurewebsites.net"}
SECRETS = {"www": f"{FD_ID}/secrets/www-cert", "shop": f"{FD_ID}/secrets/shop-managed"}


DAY = 288  # 5-minute points in 24 h, oldest first; the last 11 sit inside the last hour
FD_FIVE = {"RequestCount": {(("HttpStatusGroup", "2XX"),): [3000] * DAY, (("HttpStatusGroup", "4XX"),): [40] * DAY,
                            (("HttpStatusGroup", "5XX"),): [2] * 277 + [45] * 11},
           "OriginRequestCount": {(("Origin", f"{ORIGINS['east']}:443"),): [0] * 277 + [43] * 11,
                                  (("Origin", f"{ORIGINS['central']}:443"),): [2] * 277 + [2] * 11},
           "WebApplicationFirewallRequestCount": {(("Action", "Allow"),): [2900] * DAY, (("Action", "Log"),): [1] * 277 + [40] * 11}}
FD_HOURLY = {"TotalLatency": [180] * 23 + [2400], "OriginLatency": [150] * 23 + [2150], "ByteHitRatio": [62] * 24}
FD_LOGS = [{"route": "all", "domain": "shop.contoso.example", "origin": "east", "host": ORIGINS["east"], "code": 504,
            "err": "OriginTimeout", "n": 470, "recent": 470, "seen": when(minutes=-1)},
           {"route": "all", "domain": "www.shop.contoso.example", "origin": "central", "host": ORIGINS["central"], "code": 500,
            "err": "NoError", "n": 576, "recent": 22, "seen": when(minutes=-4)},
           {"route": "all", "domain": "www.shop.contoso.example", "origin": "east", "host": ORIGINS["east"], "code": 504,
            "err": "ClientDisconnected", "n": 25, "recent": 25, "seen": when(minutes=-2)}]
FD_LOG_COLUMNS = ["route", "domain", "origin", "host", "code", "err", "n", "recent", "seen"]


def in_scope(name):
    return {"privateLinkScopedResources": [{"resourceId": f"{SCOPE_ID}/scopedResources/{name}", "scopeId": "demo"}]}


def _monitoring():
    return [
        resource(RG, "Microsoft.Insights/components", "demo-shop-ai", kind="web", properties={
            "Application_Type": "web", "WorkspaceResourceId": LOGS_ID, "publicNetworkAccessForIngestion": "Enabled",
            "publicNetworkAccessForQuery": "Enabled", **in_scope("ai")}),
        resource(RG, "Microsoft.Insights/components", "demo-legacy-ai", kind="web", properties={
            "Application_Type": "web", "publicNetworkAccessForIngestion": "Disabled", "publicNetworkAccessForQuery": "Disabled"}),
        resource(RG, "microsoft.insights/privateLinkScopes", "demo-shop-ampls", properties={
            "accessModeSettings": {"ingestionAccessMode": "PrivateOnly", "queryAccessMode": "Open", "exclusions": []},
            "privateEndpointConnections": []}),
        resource(RG, "Microsoft.Insights/dataCollectionEndpoints", "demo-shop-dce", properties={
            "networkAcls": {"publicNetworkAccess": "Enabled"},
            "logsIngestion": {"endpoint": "https://demo-shop-dce-a1b2.canadacentral-1.ingest.monitor.azure.com"},
            "configurationAccess": {"endpoint": "https://demo-shop-dce-a1b2.canadacentral-1.handler.control.monitor.azure.com"}}),
        resource(RG, "Microsoft.Insights/dataCollectionEndpoints", "demo-legacy-dce", properties={
            "networkAcls": {"publicNetworkAccess": "Disabled"},
            "logsIngestion": {"endpoint": "https://demo-legacy-dce-c3d4.canadacentral-1.ingest.monitor.azure.com"}}),
        *[resource(RG, "Microsoft.Insights/dataCollectionRules", name, properties={
            "dataCollectionEndpointId": endpoint, "destinations": {"logAnalytics": [{"workspaceResourceId": LOGS_ID, "name": "logs"}]}})
          for name, endpoint in RULES.items()],
    ]


def _associations():
    """Which machines use which rule and endpoint, as Resource Graph's insightsresources keeps them."""
    def link(machine, name, **props):
        return {"id": f"{rid(RG, 'Microsoft.Compute/virtualMachines', machine)}/providers/Microsoft.Insights/"
                      f"dataCollectionRuleAssociations/{name}", "name": name, "subscriptionId": SUBSCRIPTION_ID,
                "type": "microsoft.insights/datacollectionruleassociations", "properties": props}
    rule = lambda name: rid(RG, "Microsoft.Insights/dataCollectionRules", name)  # noqa: E731
    return [link("demo-shop-ops", "syslog", dataCollectionRuleId=rule("demo-shop-syslog")),
            link("demo-shop-ops", "configurationAccessEndpoint", dataCollectionEndpointId=DCE_ID),
            link("demo-shop-batch", "perf", dataCollectionRuleId=rule("demo-legacy-perf")),
            link("demo-shop-batch", "configurationAccessEndpoint", dataCollectionEndpointId=LEGACY_DCE_ID)]


def _edge():
    return [
        resource(RG, "Microsoft.Cdn/profiles", "demo-shop-fd", sku={"name": "Premium_AzureFrontDoor"}, properties={
            "originResponseTimeoutSeconds": 60, "resourceState": "Active"}),
        resource(RG, "Microsoft.Network/frontdoorWebApplicationFirewallPolicies", "demoshopwaf",
                 sku={"name": "Premium_AzureFrontDoor"}, properties={
                     "policySettings": {"enabledState": "Enabled", "mode": "Detection", "requestBodyCheck": "Enabled"},
                     "managedRules": {"managedRuleSets": [{"ruleSetType": "Microsoft_DefaultRuleSet", "ruleSetVersion": "2.1",
                                                           "ruleSetAction": "Block"}]},
                     "customRules": {"rules": [{"name": "blockbadbots", "priority": 10, "ruleType": "MatchRule",
                                                "action": "Block", "enabledState": "Enabled"}]},
                     "securityPolicyLinks": [{"id": f"{FD_ID}/securityPolicies/demo-shop-waf"}]}),
        resource(RG, "Microsoft.Logic/workflows", "demo-shop-orders-flow", properties={
            "state": "Enabled", "accessEndpoint": "https://prod-07.canadacentral.logic.azure.com:443/workflows/0a1b2c3d",
            "parameters": backup.CONNECTIONS, "definition": backup.DEFINITION,
            "accessControl": {"triggers": {"allowedCallerIpAddresses": [{"addressRange": "20.48.2.0/28"}]}},
            "endpointsConfiguration": {"workflow": {"outgoingIpAddresses": [{"address": "20.48.3.10"}, {"address": "20.48.3.11"}]},
                                       "connector": {"outgoingIpAddresses": [{"address": "52.237.32.0/28"}]}}}),
        resource(RG, "Microsoft.Network/applicationSecurityGroups", "demo-shop-web-asg",
                 properties={"provisioningState": "Succeeded"}),
        resource(RG, "Microsoft.Network/networkSecurityPerimeters", "demo-shop-nsp", properties={"provisioningState": "Succeeded"}),
    ]


RESOURCES = _monitoring() + _edge()
INSIGHTS = _associations()


def _front_door(child):
    if child == "/afdendpoints":
        return [{"id": ENDPOINT_ID, "name": "demo-shop",
                 "properties": {"hostName": "demo-shop-h7c2.z01.azurefd.net", "enabledState": "Enabled"}}]
    if child == "/afdendpoints/demo-shop/routes":
        return [{"name": "all", "properties": {
            "linkToDefaultDomain": "Enabled", "customDomains": [{"id": f"{FD_ID}/customDomains/{d}"} for d in DOMAINS],
            "patternsToMatch": ["/*"], "originGroup": {"id": GROUP_ID}, "forwardingProtocol": "HttpsOnly",
            "httpsRedirect": "Enabled", "enabledState": "Enabled"}}]
    if child == "/origingroups":
        return [{"id": GROUP_ID, "name": "web", "properties": {"healthProbeSettings": {
            "probeRequestType": "HEAD", "probeProtocol": "Https", "probePath": "/health", "probeIntervalInSeconds": 30}}}]
    if child == "/origingroups/web/origins":
        return [{"name": name, "properties": {"hostName": host, "httpsPort": 443, "enabledState": "Enabled", "priority": 1,
                                              "weight": 50}} for name, host in ORIGINS.items()]
    if child == "/customdomains":
        return [{"id": f"{FD_ID}/customDomains/{d}", "name": d, "properties": {
            "hostName": host, "domainValidationState": state,
            "tlsSettings": {"certificateType": "CustomerCertificate" if d == "www" else "ManagedCertificate",
                            "minimumTlsVersion": "TLS12", "secret": {"id": SECRETS[d]}}}} for d, (host, state) in DOMAINS.items()]
    if child == "/secrets":
        return [
            {"id": SECRETS["www"], "name": "www-cert", "properties": {"parameters": {
                "type": "CustomerCertificate", "subject": "www.shop.contoso.example", "expirationDate": when(days=75),
                "secretSource": {"id": rid(RG, "Microsoft.KeyVault/vaults", "demo-shop-kv") + "/secrets/www-shop"},
                "useLatestVersion": False, "secretVersion": "3f9c2a"}}},
            {"id": SECRETS["shop"], "name": "shop-managed", "properties": {"parameters": {
                "type": "ManagedCertificate", "subject": "shop.contoso.example", "expirationDate": when(days=12)}}},
            {"id": f"{FD_ID}/secrets/old-promo", "name": "old-promo", "properties": {"parameters": {
                "type": "ManagedCertificate", "subject": "promo.contoso.example", "expirationDate": when(days=-30)}}}]
    if child == "/securitypolicies":
        return [{"name": "demo-shop-waf", "properties": {"parameters": {"type": "WebApplicationFirewall", "wafPolicy": {"id": WAF_ID},
                                                                        "associations": [{"domains": [{"id": ENDPOINT_ID}] + [
                                                                            {"id": f"{FD_ID}/customDomains/{d}"} for d in DOMAINS]}]}}}]
    return None


def _perimeter(child):
    profile = f"{NSP_ID}/profiles/default"
    if child == "/profiles":
        return [{"id": profile, "name": "default", "properties": {}}]
    if child == "/profiles/default/accessrules":
        return [{"name": "from-office", "properties": {"direction": "Inbound", "addressPrefixes": ["203.0.113.0/24"]}},
                {"name": "from-monitor", "properties": {"direction": "Inbound", "serviceTags": ["AzureMonitor"]}}]
    if child == "/resourceassociations":
        return [{"name": "demoshopst", "properties": {"privateLinkResource": {"id": STORAGE_ID}, "profile": {"id": profile},
                                                      "accessMode": "Learning", "hasProvisioningIssues": "no"}}]
    return None


def arm_get(lowered, query):
    """The edge's and monitoring's GET answers, or None."""
    for parent, children in ((FD_ID, _front_door), (NSP_ID, _perimeter)):
        if lowered.startswith(parent.lower() + "/") and "/providers/" not in lowered[len(parent):]:
            found = children(lowered[len(parent):])
            return None if found is None else {"value": found}
    if lowered == f"{SCOPE_ID.lower()}/scopedresources":
        return {"value": [{"properties": {"linkedResourceId": LOGS_ID}}, {"properties": {"linkedResourceId": AI_ID}}]}
    if lowered == f"{FD_ID.lower()}/providers/microsoft.insights/metrics":
        return _front_door_metrics(query)
    if lowered == f"{FD_ID.lower()}/providers/microsoft.insights/diagnosticsettings":
        return sends_logs("FrontDoorAccessLog", "FrontDoorWebApplicationFirewallLog")
    return None


def _front_door_metrics(query):
    name, wanted = query.get("metricnames"), query.get("$filter") or ""
    if name == "OriginHealthPercentage":
        return metric_payload(name, query, {
            f"{ORIGINS['central']}:443": [100] * 6, f"{ORIGINS['east']}:443": [100, 100, 40, 0, 0, 0]})
    if name == "RequestCount" and "Endpoint" in wanted:
        return metric_payload(name, query, {(("Endpoint", "demo-shop-h7c2.z01.azurefd.net"),): [0] * 22 + [12, 495]})
    if name == "WebApplicationFirewallRequestCount" and "RuleName" in wanted:
        return metric_payload(name, query, {(("RuleName", "Microsoft_DefaultRuleSet-2.1-SQLI-942100"),): [0] * 22 + [3, 40]})
    if name in FD_FIVE:
        return metric_payload(name, query, FD_FIVE[name])
    return metric_payload(name, query, {"": FD_HOURLY[name]} if name in FD_HOURLY else {})


def logs():
    return log_table(FD_LOG_COLUMNS, FD_LOGS)
