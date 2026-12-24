"""Azure's public Retail Prices API: the pay-as-you-go hourly price of a VM size in a region, for Capacity planning's
cost of extra nodes. One GET of a public list, no token and nothing about the viewer sent; the public cloud only.
Kept a day (prices change monthly), and a failure is kept briefly so a slow answer isn't waited on again."""
import json
from urllib.parse import urlsplit

import requests

from .cache import TtlCache
from .clouds import ACTIVE, DEFAULT as DEFAULT_CLOUD
from .guarded import GuardedClient, ServiceError, WriteBlocked

HOST = "prices.azure.com"
URL = f"https://{HOST}/api/retail/prices"
TIMEOUT = 10
MAX_BYTES = 2_000_000
CACHE_SECONDS = 24 * 3600
FAILURE_SECONDS = 600
HOURS_A_MONTH = 730
_cache = TtlCache("vm-retail-prices", CACHE_SECONDS, access_bound=False)
_NOT_LINUX_ON_DEMAND = ("windows", "spot", "low priority")


class _Prices(GuardedClient):
    label = "PRICES"

    def check(self, method, url, **request):
        parts = urlsplit(url)
        if method != "GET" or parts.scheme != "https" or parts.netloc != HOST or parts.path != urlsplit(URL).path:
            raise WriteBlocked(f"Only reading Azure's public price list is allowed, not {method} {parts.netloc}{parts.path}.")

    def unreachable(self, method, url, error):
        return ServiceError(f"{HOST} couldn't be reached from this machine.", "network")


_PRICES = _Prices()


def pick(items):
    """The Linux pay-as-you-go hourly price among a size's meters: {hourly, currency, meter}, or None."""
    rows = [i for i in items if i.get("type") == "Consumption" and i.get("unitOfMeasure") == "1 Hour"
            and not any(word in f"{i.get('productName', '')} {i.get('skuName', '')}".lower() for word in _NOT_LINUX_ON_DEMAND)]
    if not rows:
        return None
    best = min(rows, key=lambda i: float(i.get("retailPrice") or 0))
    return {"hourly": float(best.get("retailPrice") or 0), "currency": best.get("currencyCode") or "USD",
            "meter": best.get("meterName") or ""}


def _fetch(region, vm_size):
    query = (f"serviceName eq 'Virtual Machines' and armRegionName eq '{region}' and armSkuName eq '{vm_size}'"
             " and priceType eq 'Consumption'")
    try:
        response = _PRICES.send(requests.Session(), "GET", URL, TIMEOUT, params={"$filter": query}, stream=True)
        if response.status_code != 200:
            raise ServiceError(f"{HOST} answered {response.status_code}.", "other")
        body = response.raw.read(MAX_BYTES + 1, decode_content=True)
        if len(body) > MAX_BYTES:
            raise ServiceError(f"{HOST} sent more than {MAX_BYTES // 1000} KB; not read.", "other")
        found = pick((json.loads(body) or {}).get("Items") or [])
        return found or {"error": f"No Linux pay-as-you-go price for {vm_size} in {region}."}
    except (ServiceError, WriteBlocked, ValueError) as error:
        return {"error": str(error).splitlines()[0][:200], "failed": True}


def vm_hourly(region, vm_size):
    """{hourly, currency, meter} or {error}: the size's Linux pay-as-you-go price, list price before any discount."""
    if ACTIVE["name"] != DEFAULT_CLOUD:
        return {"error": "Azure's public price list covers the public cloud only."}
    region, vm_size = (region or "").lower().replace(" ", ""), vm_size or ""
    if not region or not vm_size or not vm_size.replace("_", "").replace("-", "").isalnum() or not region.isalnum():
        return {"error": "No region or VM size to price."}
    key = (region, vm_size.lower())
    found = _cache.get(key)
    if found is None:
        found = _fetch(region, vm_size)
        _cache.put(key, found, ttl=FAILURE_SECONDS if found.get("failed") else None)
    return found
