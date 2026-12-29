"""The demo's made-up costs: one table of what each resource costs a day, so a subscription, a group and a resource always
add up to the same figures. Node pools cost their list price. A monthly budget is on course to be passed."""
import calendar
import zlib
from datetime import date, datetime, timedelta, timezone

from .base import SUB
from .capacity import SIZES

BUDGET = "demo-shop-monthly"
CURRENCY = "USD"
FILLING = {0: 0.1, 1: 0.6}  # the share of today and yesterday Azure has billed so far
# resource: [(service, meter, a normal day's cost, whether weekends are quieter)]
DAILY = {
    "demo-shop-aks": [("Azure Kubernetes Service", "Standard Uptime SLA", 2.4, False)],
    "demo-shop-dbw": [("Azure Databricks", "Premium Jobs Compute DBU", 58, True)],
    "demo-shop-openai": [("Cognitive Services", "gpt-4o Input Tokens", 41, True), ("Cognitive Services", "gpt-4o Output Tokens", 33, True)],
    "demo-shop-logs": [("Log Analytics", "Pay-as-you-go Data Ingestion", 46, True), ("Log Analytics", "Data Retention", 3.1, False)],
    "demo-shop-cosmos": [("Azure Cosmos DB", "Autoscale 100 RU/s", 38, True), ("Azure Cosmos DB", "Data Stored", 4.2, False)],
    "demo-shop-apim": [("API Management", "Standard Unit", 22.6, False)],
    "demo-shop-fd": [("Azure Front Door Service", "Premium Base Fees", 11, False), ("Azure Front Door Service", "Data Transfer Out", 6.5, True)],
    "demo-shop-sql-vm": [("Virtual Machines", "D8ds v5", 21, False)],
    "demo-shop-sessions": [("Redis Cache", "Balanced B5", 9.8, False)],
    "demo-shop-cache": [("Redis Cache", "P1 Cache", 13.3, False)],
    "demo-shop-plan": [("Azure App Service", "P1 v3 App", 8.2, False)],
    "demo-shop-search": [("Azure Cognitive Search", "Standard S1 Unit", 8.1, False)],
    "demoshopst": [("Storage", "Hot GZRS Data Stored", 7.4, False), ("Storage", "Write Operations", 2.2, True)],
    "demo-shop-agw": [("Application Gateway", "Standard Capacity Units", 9.1, True)],
    "demo-shop-pool": [("SQL Database", "Standard Pool eDTUs", 3.7, False)],
    "demoshopacr": [("Container Registry", "Premium Registry Unit", 1.7, False)],
    "demo-shop-old-data": [("Storage", "P30 LRS Disk", 4.5, False)],
}


def items(resources):
    """[(resource, service, meter, a day's cost, quieter weekends)] for the table and for each node pool's machines."""
    out = [(r, *line) for r in resources for line in DAILY.get(r["name"], [])]
    for r in resources:
        size = (r.get("sku") or {}).get("name")
        if r["type"].endswith("/virtualmachinescalesets") and size in SIZES:
            meter = size.replace("Standard_", "").replace("_", " ")
            out.append((r, "Virtual Machines", meter, SIZES[size][3] * 24 * r["sku"]["capacity"], False))
    return out


def day_cost(item, day, today):
    """One item's cost on a day: up a little every week, a few percent of noise, less on a quiet weekend."""
    resource, _service, meter, normal, quieter = item
    back = (today - day).days
    noise = zlib.crc32(f"{resource['name']}{meter}{day}".encode()) % 100 / 1000 - 0.05
    weekend = 0.6 if quieter and day.weekday() >= 5 else 1
    return normal * (1 - 0.002 * back) * (1 + noise) * weekend * FILLING.get(back, 1)


def _dimensions(item):
    resource, service, meter, *_ = item
    return {"ResourceGroupName": resource["resourceGroup"], "ResourceId": resource["id"].lower(), "ServiceName": service,
            "Meter": meter, "ChargeType": "Usage"}


def query(scope, body, resources, today=None):
    """Cost Management's answer: the scope's cost by day (when asked) and by the dimensions grouped on."""
    today = today or datetime.now(timezone.utc).date()
    data, period = body["dataset"], body["timePeriod"]
    start, end = (date.fromisoformat(period[k][:10]) for k in ("from", "to"))
    names = [g["name"] for g in data.get("grouping") or []]
    daily = data.get("granularity") == "Daily"
    wanted = ((data.get("filter") or {}).get("dimensions") or {}).get("values")
    totals = {}
    for item in items(resources):
        about = _dimensions(item)
        if not f"{about['ResourceId']}/".startswith(f"{scope.lower()}/") or (wanted and about["ResourceId"] not in wanted):
            continue
        for n in range((min(end, today) - start).days + 1):
            day = start + timedelta(days=n)
            key = ((int(day.strftime("%Y%m%d")),) if daily else ()) + tuple(about[name] for name in names)
            totals[key] = totals.get(key, 0) + day_cost(item, day, today)
    columns = ["Cost", *(["UsageDate"] if daily else []), *names, "Currency"]
    return {"properties": {"columns": [{"name": c} for c in columns],
                           "rows": [[round(cost, 4), *key, CURRENCY] for key, cost in totals.items()], "nextLink": None}}


def budgets(scope, resources, today=None):
    """The subscription's one budget, a little under what the month is heading for; none on the groups."""
    if scope.lower() != SUB.lower():
        return {"value": []}
    today = today or datetime.now(timezone.utc).date()
    all_items = items(resources)
    spent = sum(day_cost(i, today.replace(day=d), today) for i in all_items for d in range(1, today.day + 1))
    normal = sum(i[3] for i in all_items)
    days = calendar.monthrange(today.year, today.month)[1]
    return {"value": [{"name": BUDGET, "properties": {
        "amount": round(normal * days * 0.92, -3), "timeGrain": "Monthly", "currentSpend": {"amount": round(spent, 2), "unit": CURRENCY},
        "forecastSpend": {"amount": round(spent + normal * (days - today.day + 1), 2), "unit": CURRENCY}}}]}
