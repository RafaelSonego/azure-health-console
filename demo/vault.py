"""The Key Vault's Details story (`demo-shop-kv`, defined in scenario.py): the AKS identity refused by the vault's
firewall in the last hour, the deploy pipeline with no role for a secret, a missing secret asked for by a person,
the portal's 404s left out, two access policies left from before RBAC (one for a deleted object) and a secret
due in 20 days."""
from datetime import datetime, timedelta, timezone

from .base import RG, ago, log_table, metric_payload, rid, sends_logs

KV_ID = rid(RG, "Microsoft.KeyVault/vaults", "demo-shop-kv")
AKS_IDENTITY = rid(RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-shop-aks-identity")
PIPELINE_APP = "0a6d5b7c-8e9f-4a0b-b2c1-2e3f4a5b6c7d"  # shop-deploy-pipeline's client ID (scenario.SERVICE_PRINCIPALS)
GONE = "4c3b2a19-0817-4f6e-9d5c-3b2a19081746"  # an access policy's object, deleted from Entra ID
# {(grain, status, operation): [values]}: PT1H the last day, PT5M the last hour.
RESULTS = {("PT1H", "200", "SecretGet"): [400] * 24, ("PT1H", "401", "Authentication"): [60] * 24,
           ("PT1H", "403", "SecretGet"): [0] * 19 + [8, 6, 6, 5, 7], ("PT1H", "404", "SecretGet"): [0] * 13 + [2] + [0] * 10,
           ("PT1H", "404", "CertificateContactsGet"): [0] * 20 + [3, 0, 0, 0],
           ("PT5M", "200", "SecretGet"): [33] * 12, ("PT5M", "401", "Authentication"): [5] * 12,
           ("PT5M", "403", "SecretGet"): [0] * 10 + [3, 4]}


AUDIT = [{"code": 403, "op": "SecretGet", "area": "secrets", "item": "payments-api-key", "upn": "", "mi": AKS_IDENTITY,
          "app": "1f2e3d4c-5b6a-4978-8695-a4b3c2d1e0f9", "hits": 30, "newest": ago(minutes=4), "ip": "20.48.12.7",
          "why": "Client address is not authorized and caller is not a trusted service.\nClient address: 20.48.12.7"},
         {"code": 403, "op": "SecretGet", "area": "secrets", "item": "smtp-password", "upn": "", "mi": "",
          "app": PIPELINE_APP, "hits": 2, "newest": ago(hours=3),
          "why": "Caller is not authorized to perform action on resource.\nIf role assignments, deny assignments or role "
                 "definitions were changed recently, please observe propagation time."},
         {"code": 404, "op": "SecretGet", "area": "secrets", "item": "old-connection-string",
          "upn": "dev@contoso.example", "mi": "", "app": "c44b4083-3bb0-49c1-b47d-974e53cbdf3c", "hits": 2,
          "newest": ago(hours=10), "ip": "198.51.100.20", "why": "Secret not found: old-connection-string"}]
POLICIES = [{"tenantId": "", "objectId": "5b1e0c2d-3f4a-4b5c-8d6e-7f8a9b0c1d2e", "permissions": {"secrets": ["Get", "List"]}},
            {"tenantId": "", "objectId": GONE, "permissions": {"secrets": ["All"], "keys": ["Get"]}}]


def _listed(name, days):
    expires = int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp())
    return {"id": f"{KV_ID}/secrets/{name}", "name": name, "properties": {"attributes": {"enabled": True, "exp": expires}}}


def arm_get(lowered, query):
    """The vault's secret and key listings (names and dates only) and its request metrics, or None."""
    if lowered == f"{KV_ID.lower()}/secrets":
        return {"value": [_listed("payments-api-key", 120), _listed("smtp-password", 20), _listed("api-contoso", 300)]}
    if lowered == f"{KV_ID.lower()}/keys":
        return {"value": []}
    if lowered == f"{KV_ID.lower()}/providers/microsoft.insights/diagnosticsettings":
        return sends_logs("AuditEvent")
    if lowered != f"{KV_ID.lower()}/providers/microsoft.insights/metrics":
        return None
    if query.get("metricnames") == "SaturationShoebox":
        return metric_payload("SaturationShoebox", query, {"": [3.5, 6.2, 4.1]})
    grain = query.get("interval")
    series = {(("StatusCode", code), ("ActivityName", op)): values for (g, code, op), values in RESULTS.items() if g == grain}
    return metric_payload("ServiceApiResult", query, series) if query.get("metricnames") == "ServiceApiResult" else None


def audit_log():
    columns = ["code", "op", "area", "item", "upn", "mi", "app", "hits", "newest", "ip", "why"]
    return log_table(columns, AUDIT, "")
