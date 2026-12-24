"""Capacity planning's Azure side: the region's vCPU quota (the D-series family close to its limit, so new nodes show
it running out), the VM sizes Azure offers there, and their list prices from the public price list. Made-up numbers."""
import re

from .base import SUBSCRIPTION_ID
from healthconsole.core.explore.workload_names import owner_regex
from healthconsole.core.investigate.appinsights import kql_string

from .cluster.fake_cluster import BUSY, WORKLOADS

REGION = "canadacentral"
SIZES = {  # name: (family, vCPUs, memory GiB, hourly USD)
    "Standard_D4ds_v5": ("standardDDSv5Family", 4, 16, 0.25), "Standard_D8ds_v5": ("standardDDSv5Family", 8, 32, 0.50),
    "Standard_D16ds_v5": ("standardDDSv5Family", 16, 64, 1.01), "Standard_D32ds_v5": ("standardDDSv5Family", 32, 128, 2.02),
    "Standard_D48ds_v5": ("standardDDSv5Family", 48, 192, 3.02), "Standard_E16ds_v5": ("standardEDSv5Family", 16, 128, 1.30),
    "Standard_E32ds_v5": ("standardEDSv5Family", 32, 256, 2.60), "Standard_NV6ads_A10_v5": ("StandardNVADSA10v5Family", 6, 55, 0.50),
}
USAGES = [("cores", "Total Regional vCPUs", 640, 520), ("standardDDSv5Family", "Standard DDSv5 Family vCPUs", 600, 520),
          ("standardEDSv5Family", "Standard EDSv5 Family vCPUs", 100, 0), ("StandardNVADSA10v5Family", "Standard NVADSA10v5 Family vCPUs", 24, 6),
          ("lowPriorityCores", "Total Regional Low-priority vCPUs", 100, 0)]
BASE = f"/subscriptions/{SUBSCRIPTION_ID}/providers/microsoft.compute"


def arm_get(lowered, query):
    if lowered == f"{BASE}/locations/{REGION}/usages".lower():
        return {"value": [{"name": {"value": v, "localizedValue": label}, "limit": limit, "currentValue": used, "unit": "Count"}
                          for v, label, limit, used in USAGES]}
    if lowered == f"{BASE}/skus".lower():
        return {"value": [{"resourceType": "virtualMachines", "name": name, "family": family, "locations": [REGION],
                           "capabilities": [{"name": "vCPUs", "value": str(vcpus)}, {"name": "MemoryGB", "value": str(memory)}]}
                          for name, (family, vcpus, memory, _price) in SIZES.items()]}
    return None


def prices(query):
    """The public price list's answer for one size: its Linux meter, its Windows and Spot ones (left out by the console)."""
    wanted = re.search(r"armSkuName eq '([^']+)'", query.get("$filter") or "")
    size = SIZES.get(wanted.group(1) if wanted else "")
    if not size:
        return {"Items": []}
    meter = wanted.group(1).replace("Standard_", "").replace("_", " ")
    item = {"currencyCode": "USD", "type": "Consumption", "unitOfMeasure": "1 Hour", "armSkuName": wanted.group(1), "meterName": meter}
    return {"Items": [{**item, "retailPrice": size[3], "productName": f"Virtual Machines {meter} Series", "skuName": meter},
                      {**item, "retailPrice": round(size[3] * 1.8, 3), "productName": f"Virtual Machines {meter} Series Windows", "skuName": meter},
                      {**item, "retailPrice": round(size[3] * 0.2, 3), "productName": f"Virtual Machines {meter} Series", "skuName": f"{meter} Spot"}]}


def cluster_logs(body):
    """Container Insights' 30-day CPU and memory per container (workload_detail.usage_ci), for workloads with a busy
    hour in fake_cluster.BUSY; None for any other query (logged as unknown)."""
    query = (body or {}).get("query") or ""
    if "cpuUsageNanoCores" not in query or "percentile(CounterValue, 99)" not in query:
        return None
    rows = []
    for ns, app, _pool, _replicas, _cpu, _mem, used_cpu, used_mem in WORKLOADS:
        if app not in BUSY or f"Namespace == {kql_string(ns)}" not in query or kql_string(owner_regex("Deployment", app)) not in query:
            continue
        cpu_busy, mem_busy = BUSY[app]
        cores, busy_cores = _cores(used_cpu), _cores(cpu_busy)
        for recent in (True, False):
            rows.append([app, "cpuUsageNanoCores", recent, cores * 1.4e9, busy_cores * 1e9, busy_cores * 1.2e9])
            rows.append([app, "memoryWorkingSetBytes", recent, used_mem * 2**20, mem_busy * 0.95 * 2**20, mem_busy * 2**20])
    columns = [{"name": n} for n in ("Container", "CounterName", "recent", "p95", "p99", "peak")]
    return {"tables": [{"columns": columns, "rows": rows}]}


def _cores(value):
    return float(value[:-1]) / 1000 if value.endswith("m") else float(value)
