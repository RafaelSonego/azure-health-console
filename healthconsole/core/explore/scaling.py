"""Can it still scale? Autoscale settings that target a resource, and AKS node pools,
compared with current capacity. "Already at max" is the peak-traffic question."""
import json
from datetime import datetime, timedelta, timezone

from .. import ids
from ..arm import ArmError, kql_list, unreadable
from ..model import CRITICAL, HEALTHY, INFO, WARNING
from . import scale_own, scale_rules

NEAR_MAX = 0.8


def _status(current, maximum, minimum=None):
    """Red at the maximum, yellow near it; a minimum as high as the maximum is a fixed size, not a limit reached."""
    if current is None or not maximum or fixed(minimum, maximum):
        return INFO
    if current >= maximum:
        return CRITICAL
    if current >= NEAR_MAX * maximum:
        return WARNING
    return HEALTHY


def fixed(minimum, maximum):
    return isinstance(minimum, (int, float)) and isinstance(maximum, (int, float)) and 0 < maximum <= minimum


def _fixed_note(item):
    """Says why a fixed size has no colour, so "3 of max 3" doesn't read as a limit reached."""
    if fixed(item.get("min"), item.get("max")):
        item["detail"] = (f"{item['detail']} Its minimum is also its maximum, so it stays at {item['max']}: "
                          "a fixed size, not a limit reached.").strip()
    return item


def autoscale_settings(client, target_ids):
    """{target_id: [setting]} for every enabled autoscale setting aimed at these resources."""
    if not target_ids:
        return {}
    rows = client.query(
        "Resources | where type =~ 'microsoft.insights/autoscalesettings'"
        " | extend target = tolower(tostring(properties.targetResourceUri))"
        f" | where target in ({kql_list([t.lower() for t in target_ids])})"
        " | project target, name, enabled=tobool(properties.enabled), profiles=properties.profiles")
    out = {}
    for row in rows:
        out.setdefault(row["target"], []).append(row)
    return out


def _capacity(row):
    capacity = (row.get("sku") or {}).get("capacity")
    return int(capacity) if isinstance(capacity, (int, float)) else None


UNITS_PER_INSTANCE = 10  # Azure: one v2 instance is about 10 capacity units (FixedBillableCapacityUnits = min x 10)


def gateway_instances(client, resource_id, now=None):
    """(now, peak) instances over the last hour, estimated from the CapacityUnits metric (Azure has no instance count)."""
    from .metrics import read  # imported here: metrics imports health, which imports this module

    end = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    payload, series = read(client, resource_id, "CapacityUnits", "Maximum", end - timedelta(hours=1), end, "PT5M")
    points = [v for s in series for _, v in s["points"] if isinstance(v, (int, float))]
    if not points:
        return None, None
    estimate = lambda units: max(1, -(-int(units) // UNITS_PER_INSTANCE))  # noqa: E731  (round up)
    return estimate(points[-1]), estimate(max(points))


def items_for(row, settings):
    """Scaling facts for one resource row (with id, type, kind, properties and sku). Works for any type."""
    items = []
    current = _capacity(row)
    for setting in settings:
        profiles = setting.get("profiles") or []
        maxima = [int((p.get("capacity") or {}).get("maximum") or 0) for p in profiles]
        minima = [int((p.get("capacity") or {}).get("minimum") or 0) for p in profiles]
        highest = max(maxima) if maxima else None
        enabled = setting.get("enabled") is not False
        status = _status(current, highest, min(minima) if minima else None) if enabled else WARNING
        detail = ("Autoscale is disabled." if not enabled else
                  f"{len(profiles)} profile(s); highest maximum across profiles {highest}.")
        items.append({"kind": "autoscale", "name": setting.get("name"), "current": current,
                      "min": min(minima) if minima else None, "max": highest, "status": status, "detail": detail,
                      "profiles": scale_rules.profiles(setting, row.get("id") or "")})

    props = row.get("properties") or {}
    for own in scale_own.items(row, ids.name_of(row.get("id") or "")):
        items.append({**own, "status": _status(own["current"], own["max"], own["min"]) if own["current"] is not None
                      else own["status"]})
    for pool in props.get("agentPoolProfiles") or []:
        autoscale = bool(pool.get("enableAutoScaling"))
        count, maximum = pool.get("count"), pool.get("maxCount")
        if autoscale:
            status, detail = _status(count, maximum, pool.get("minCount")), _pool_role(pool)
        else:
            # A system pool may legitimately run fixed-size; user pools can't absorb a peak without it.
            status = WARNING if pool.get("mode") != "System" else INFO
            detail = f"{_pool_role(pool)}; autoscaling disabled"
        if (pool.get("powerState") or {}).get("code") == "Stopped":
            status, detail = WARNING, detail + "; pool is stopped"
        items.append({"kind": "node pool", "name": pool.get("name"), "current": count,
                      "min": pool.get("minCount"), "max": maximum, "status": status, "detail": detail})
    return [_fixed_note(item) for item in items]


def _pool_role(pool):
    """"D16, system pool: runs Kubernetes' own pods …" or "user pool: runs your workloads", plus Spot when it is."""
    role = ("system pool: runs Kubernetes' own pods (and workloads, unless tainted)" if pool.get("mode") == "System"
            else "user pool: runs your workloads")
    spot = "; Spot: Azure may take its nodes back" if pool.get("scaleSetPriority") == "Spot" else ""
    return ", ".join(filter(None, [pool.get("vmSize"), role])) + spot


COLUMNS = "id, name, type=tolower(type), kind, sku, properties"


def scaling(client, resource_id):
    """Scaling view for one resource; a web app is judged by its App Service plan."""
    target = resource_id.lower()
    errors = []
    try:
        rows = client.query(f"Resources | where tolower(id) == {json.dumps(target)}"
                            f" | project {COLUMNS}")
    except ArmError as error:
        return {"items": [], "errors": [str(error)]}
    if not rows:
        return {"items": [], "errors": [unreadable(client, resource_id)]}
    row = rows[0]
    subject, own = row, []
    note = ""
    if row["type"] == scale_own.SITE:
        plan_id = ((row.get("properties") or {}).get("serverFarmId") or "").lower()
        plans = client.query(f"Resources | where tolower(id) == {json.dumps(plan_id)}"
                             f" | project {COLUMNS}") if plan_id else []
        own = scale_own.site(row, plans[0] if plans else None)
        if plans:
            subject = plans[0]
            note = f"Capacity comes from its App Service plan, {ids.name_of(plan_id)}."
    try:
        settings = autoscale_settings(client, [subject["id"]]).get(subject["id"].lower(), [])
    except ArmError as error:
        settings, errors = [], [f"autoscale: {error}"]
    items = own + items_for(subject, settings)
    for item in items:
        if item["kind"] == "autoscale (built in)":
            try:
                current, peak = gateway_instances(client, subject["id"])
            except ArmError as error:
                errors.append(f"capacity units: {str(error).splitlines()[0][:200]}")
                continue
            if current is not None:
                item.update(current=current, status=_status(peak, item["max"], item["min"]),
                            detail=f"{item['detail']} About {current} now, {peak} at most in the last hour: estimated from "
                                   f"capacity units (Azure reports no instance count; one instance is about {UNITS_PER_INSTANCE}).")
    if not items and _capacity(subject) is not None:
        sku = (subject.get("sku") or {}).get("name")
        items.append(scale_own.item("fixed", ids.name_of(subject["id"]), _capacity(subject), detail=(
            f"Nothing scales it: capacity stays at {_capacity(subject)}{f' ({sku})' if sku else ''} until someone changes it.")))
    return {"items": items, "note": note, "errors": errors}
