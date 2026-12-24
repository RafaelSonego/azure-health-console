"""The demo's made-up Azure, the parts every file of it shares: the tenant, subscription and resource group, and how a
resource ID, a Resource Graph row and a metrics answer are made."""
from datetime import datetime, timedelta, timezone

TENANT_ID = "7d0c3e10-5a1b-4c2d-9e8f-0a1b2c3d4e5f"
TENANT_NAME = "Contoso Demo"
SUBSCRIPTION_ID = "3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c"
SUBSCRIPTION_NAME = "demo-prod-001"
USER_OID = "0a9b8c7d-6e5f-4a3b-2c1d-0e9f8a7b6c5d"
USER_NAME = "demo.user@contoso.example"
# Principals holding roles in the demo: the jobs app's identity, two pipelines' apps, a person and a group.
JOBS_MI, TERRAFORM_SP, PIPELINE_SP = ("5b1e0c2d-3f4a-4b5c-8d6e-7f8a9b0c1d2e", "6c2f1d3e-4a5b-4c6d-9e7f-8a9b0c1d2e3f",
                                      "7d3a2e4f-5b6c-4d7e-af8a-9b0c1d2e3f4a")
DANA, STORAGE_ADMINS = "8b7a6c5d-4e3f-4a2b-9c1d-0e2f3a4b5c6d", "9c8b7d6e-5f4a-4b3c-8d2e-1f3a4b5c6d7e"
LOCATION = "canadacentral"
RG = "demo-shop-rg"
SITE_THUMB = "5E1F0C2A9B7D4E8F6A3C1B0D9E8F7A6B5C4D3E2F"  # the checkout site's own domain certificate
CLUSTER = "demo-shop-aks"
NODE_RG = f"MC_{RG}_{CLUSTER}_{LOCATION}"
# The node Azure flags as on a degraded host, with a redeploy date ahead (Nodes → Azure host events).
DEGRADED_NODE_INDEX = 4

SUB = f"/subscriptions/{SUBSCRIPTION_ID}"
TAGS = {"workload": "shop", "env": "prod", "costcenter": "1234567"}
AUTOSCALE = {"system": (3, 5), "web": (5, 22), "orders": (8, 14), "catalog": (7, 17), "reports": (3, 5),
             "search": (3, 6), "gpu": (1, 5)}


def metric_payload(name, query, series):
    """Azure Monitor's answer for {series label: [values, oldest first]}, 5-minute points ending now. A label may be
    ((dimension, value), ...) for a split by named dimensions, as Azure names them."""
    key = (query.get("aggregation") or "Average").lower()
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    return {"value": [{"name": {"value": name}, "unit": "Percent", "timeseries": [
        {"metadatavalues": [{"name": {"value": d}, "value": v} for d, v in label] if isinstance(label, tuple)
         else [{"value": label}] if label else [],
         "data": [{"timeStamp": (end - timedelta(minutes=5 * (len(values) - i))).strftime("%Y-%m-%dT%H:%M:%SZ"), key: v}
                  for i, v in enumerate(values)]} for label, values in series.items() if values]}]}


def when(**delta):
    """An Azure timestamp `delta` from now (a negative delta is before)."""
    return (datetime.now(timezone.utc) + timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**delta):
    """An Azure timestamp `delta` before now (a negative delta is ahead)."""
    return when(**{k: -v for k, v in delta.items()})


def log_table(columns, rows, missing=None):
    """A Log Analytics answer: rows as dicts (an absent column is `missing`) or as lists in column order."""
    return {"tables": [{"name": "PrimaryResult", "columns": [{"name": c} for c in columns],
                        "rows": [[r.get(c, missing) for c in columns] if isinstance(r, dict) else list(r) for r in rows]}]}


def rid(group, provider, name):
    return f"{SUB}/resourceGroups/{group}/providers/{provider}/{name}"


LOGS_WORKSPACE = rid(RG, "Microsoft.OperationalInsights/workspaces", "demo-shop-logs")


def sends_logs(*categories):
    """A diagnostic settings answer: `categories` go to the demo's workspace."""
    return {"value": [{"name": "to-logs", "properties": {
        "workspaceId": LOGS_WORKSPACE, "logs": [{"category": c, "enabled": True} for c in categories]}}]}


def resource(group, provider, name, kind=None, properties=None, sku=None, tags=None):
    return {"id": rid(group, provider, name), "name": name, "type": provider.lower(), "location": LOCATION,
            "resourceGroup": group.lower(), "subscriptionId": SUBSCRIPTION_ID, "tenantId": TENANT_ID,
            "kind": kind or "", "tags": TAGS if tags is None else tags, "sku": sku, "properties": properties or {},
            "identity": None, "zones": None, "managedBy": ""}
