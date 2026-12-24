"""Details for load balancers, VM scale sets and Event Grid system topics: their
state now and what failed in the last 24 hours, from Resource Graph, one GET and Azure Monitor. Failures counted by
Azure are coloured; how something is set up is said in words."""
from datetime import timedelta

from .. import ids
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, counted, fact, latest
from .network_reads import props

DAY = timedelta(hours=24)
UPGRADES = {"Automatic": "applied to every instance at once", "Rolling": "applied in batches",
            "Manual": "only when someone upgrades each instance"}
SHOWN = 10


def load_balancer(client, row, tolerant):
    """Its SKU (Basic is retired), pools, and which backends fail their health probe now (Standard reports it)."""
    p, sku = props(row), (row.get("sku") or {}).get("name") or ""
    pools = p.get("backendAddressPools") or []
    facts = [fact("SKU", "Basic: Microsoft retired Basic load balancers on 30 September 2025; move it to Standard",
                  WARNING, setting=True) if sku.lower() == "basic" else fact("SKU", sku),
             fact("Frontends", len(p.get("frontendIPConfigurations") or [])),
             fact("Backend pools", ", ".join(f"{bp.get('name')} ({_pool_size(bp)})" for bp in pools) or "none")]
    out = [{"title": "Load balancer", "facts": facts}]
    if sku.lower() == "standard":
        reads = Reads(client, row, tolerant)
        probes, paths = reads.all(lambda: reads.series("DipAvailability", "Average", "PT5M", "BackendIPAddress eq '*'"),
                                  lambda: reads.series("VipAvailability", "Average", "PT5M", "FrontendIPAddress eq '*'"))
        found = _backends(latest(probes)) + _availability(paths, "Frontend", _path)
        out.append({"title": "Health probes now", "facts": found or [fact("Health probes", "nothing reported in the last hour")],
                    "note": "The newest 5 minutes from Azure Monitor. A backend failing its probe gets no new connections; on "
                            "an AKS cluster's balancer that is normal for nodes without a pod of the service, so only "
                            "no backend passing at all is red."})
    return out


def _pool_size(pool):
    bp = pool.get("properties") or {}
    n = len(bp.get("backendIPConfigurations") or []) + len(bp.get("loadBalancerBackendAddresses") or [])
    return f"{n} backend{'s' if n != 1 else ''}"


def _availability(series, label, judge):
    return [judge(f"{label} {address}", value) for address, value in sorted(latest(series).items())][:SHOWN * 2]


def _backends(by_address):
    """Each backend's share of probes answered; red only when none passes (then new connections fail)."""
    if by_address and not any(v > 0 for v in by_address.values()):
        return [fact("Backends", f"none of {len(by_address)} passes its health probe: new connections fail", CRITICAL)]
    return [fact(f"Backend {a}", "fails its health probe: gets no new connections" if v <= 0 else f"answers {v:.0f}% of probes")
            for a, v in sorted(by_address.items())][:SHOWN * 2]


def _path(name, value):
    return fact(name, f"{value:.0f}% reachable", CRITICAL if value <= 0 else WARNING if value < 100 else HEALTHY)


def scale_set(client, row, tolerant):
    """How it's set up, in words; each instance's health is on the Instances tab."""
    p, sku = props(row), row.get("sku") or {}
    image = ((p.get("virtualMachineProfile") or {}).get("storageProfile") or {}).get("imageReference") or {}
    upgrade = (p.get("upgradePolicy") or {}).get("mode")
    named = " / ".join(str(image[k]) for k in ("offer", "sku", "version") if image.get(k))
    facts = [fact("Size", f"{sku.get('capacity')} × {sku.get('name')}" if sku.get("name") else None),
             fact("Orchestration", p.get("orchestrationMode")),
             fact("Upgrades", UPGRADES.get(upgrade, upgrade)),
             fact("Zones", ", ".join(row.get("zones") or []) or "none: all in one place"),
             fact("Image", ids.name_of(image["id"]) if image.get("id") else named or None)]
    return [{"title": "Scale set", "facts": facts, "note": "Each instance's health and Azure's events are on the Instances tab."}]


def system_topic(client, row, tolerant):
    """Where its events come from, its subscriptions, and events dropped, dead-lettered or failing delivery (24 h)."""
    p = props(row)
    reads = Reads(client, row, tolerant, window=DAY)
    subs, dropped, dead, failing = reads.all(
        lambda: reads.get(f"{row['id']}/eventSubscriptions").get("value") or [],
        lambda: reads.series("DroppedEventCount", "Total", "PT1H", "EventSubscriptionName eq '*'"),
        lambda: reads.series("DeadLetteredCount", "Total", "PT1H", "EventSubscriptionName eq '*'"),
        lambda: reads.series("DeliveryAttemptFailCount", "Total", "PT1H", "EventSubscriptionName eq '*'"))
    source = [fact("Events from", f"{ids.name_of(p.get('source'))} ({p.get('topicType')})" if p.get("source") else None)]
    listed = [_subscription(s) for s in subs[:SHOWN * 2]] or [fact("Subscriptions", "none: its events go nowhere")]
    lost = counted(dropped, "eventsubscriptionname")
    problems = [fact(f"{name}: dropped", f"{n:,.0f} event{'s' if n != 1 else ''} never delivered", CRITICAL) for name, n in lost]
    problems += [fact(f"{name}: dead-lettered", f"{n:,.0f}", WARNING) for name, n in counted(dead, "eventsubscriptionname")]
    problems += [fact(f"{name}: failed deliveries", f"{n:,.0f} attempts (retried)", WARNING)
                 for name, n in counted(failing, "eventsubscriptionname")]
    return [{"title": "System topic", "facts": source + listed},
            {"title": "Delivery, last 24 hours", "facts": problems[:SHOWN * 2] or [fact("Delivery", "nothing dropped or failed", HEALTHY)]}]


def _subscription(s):
    sp = s.get("properties") or {}
    state = sp.get("provisioningState") or ""
    where = ((sp.get("destination") or {}).get("endpointType") or "").replace("Function", "Azure Function")
    return fact(f"Subscription {s.get('name')}", f"to {where or 'a destination'}" + ("" if state in ("", "Succeeded") else f", {state}"),
                CRITICAL if state == "Failed" else None)
