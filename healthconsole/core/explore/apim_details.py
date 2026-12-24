"""An API Management service's Details for an incident, from what Reader can see: its state and capacity per region,
whether it reaches what it depends on, its 5xx split into the backends' and its own with Azure's reasons in words,
which backend failed and why (its gateway logs), and what it holds. Names and counts only: never keys or named values."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from .app_gateway import error_level, threshold_words
from .details_parts import Reads, counted, fact, limit_colour, newest, peak, split_counts
from . import apim_contents, apim_logs
from .apim_logs import reason_words

APIS_SHOWN = 5
CODES = "GatewayResponseCodeCategory eq '*' and BackendResponseCodeCategory eq '*'"
STATE = {"Succeeded": (HEALTHY, "running"), "Activating": (None, "being created"), "Updating": (None, "being changed"),
         "Failed": (CRITICAL, "failed: Azure refuses reads and changes on it until it's fixed or recreated")}
NETWORK = {"None": "public: no virtual network", "External": "in a virtual network, with a public gateway address",
           "Internal": "in a virtual network, reachable only from inside it"}


def sections(client, row, tolerant, limits):
    """Service, Requests, Which backend failed and why, What it holds."""
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    hour = Reads(client, row, tolerant, day.now)
    props, sku = row.get("properties") or {}, (row.get("sku") or {}).get("name") or ""
    v2, injected = sku.endswith("V2"), props.get("virtualNetworkType") in ("External", "Internal")
    capacity, cpu, memory, network, codes, reasons, apis, total, backend, failed, held = Reads.all(
        lambda: day.series("Capacity", "Maximum", "PT5M", "Location eq '*'"),
        lambda: day.series("CpuPercent_Gateway", "Maximum", "PT5M") if v2 else [],
        lambda: day.series("MemoryPercent_Gateway", "Maximum", "PT5M") if v2 else [],
        lambda: hour.series("NetworkConnectivity", "Average", "PT5M", "ResourceType eq '*'") if injected else [],
        lambda: day.series("Requests", "Total", "PT5M", CODES),
        lambda: day.series("Requests", "Total", "PT1H", "LastErrorReason ne 'None'", 20),
        lambda: day.series("Requests", "Total", "PT1H", "GatewayResponseCodeCategory eq '5xx' and ApiId eq '*'", 10),
        lambda: day.series("Duration", "Average", "PT1H"),
        lambda: day.series("BackendDuration", "Average", "PT1H"),
        lambda: apim_logs.failed(client, day),
        lambda: apim_contents.held(day, row))
    hour_start = day.now - timedelta(hours=1)
    return [_service(row, capacity, cpu, memory, network, hour_start),
            _requests(codes, reasons, apis, total, backend, hour_start, limits), failed, *apim_contents.sections(row, held, day.now)]


def _service(row, capacity, cpu, memory, network, hour_start):
    props, sku = row.get("properties") or {}, row.get("sku") or {}
    colour, words = STATE.get(props.get("provisioningState"), (None, props.get("provisioningState")))
    regions = [f"{row.get('location')} ({sku.get('capacity')} unit{'s' if sku.get('capacity') != 1 else ''})"]
    regions += [f"{r.get('location')} ({(r.get('sku') or {}).get('capacity')} units)" for r in props.get("additionalLocations") or []]
    platform = props.get("platformVersion")
    tier = sku.get("name") + (": no SLA, for testing" if sku.get("name") == "Developer" else "")
    place = NETWORK.get(props.get("virtualNetworkType"), props.get("virtualNetworkType"))
    facts = [fact("State", words, colour), fact("Tier", tier), fact("Regions", ", ".join(regions)), fact("Network", place)]
    if platform == "stv1":
        facts.append(fact("Platform", "stv1: retired by Azure in 2024, it can stop working; migrate to stv2", WARNING,
                          setting=True))
    for s in capacity:
        facts.append(_limit(f"Capacity, {s['dims'].get('location') or 'all regions'}", [s], hour_start))
    for label, series in (("Gateway CPU", cpu), ("Gateway memory", memory)):
        if peak(series) is not None:
            facts.append(_limit(label, series, hour_start))
    facts += _dependencies(network)
    return {"title": "Service", "facts": facts, "note": (
        "Capacity: how busy its units are (CPU, memory and queues together), the highest 5 minutes in the last hour and "
        "over 24 h; yellow from 80% in the last hour, red from 95%. Past about 80% for long, add units or regions. "
        "In a virtual network, Azure checks it can reach the Azure services it needs to run (its storage, Key Vault "
        "for certificates, Entra ID for sign-ins, where it sends logs…): these aren't your APIs' backends.")}


def _limit(label, series, hour_start):
    recent, worst = peak(series, hour_start), peak(series)
    last = "no data in the last hour" if recent is None else f"{recent:.0f}% at most in the last hour"
    return fact(label, f"{last}, {worst:.0f}% in 24 h", limit_colour(recent))


def _dependencies(network):
    """Unreachable only when no 5-minute point in the hour says reachable: single points flip between 0 and 1 live."""
    best = {}
    for s in network:
        points = [v for _, v in s["points"] if v is not None]
        if len(points) >= 3:
            best[s["dims"].get("resourcetype") or s["label"]] = max(points)
    down = sorted(name for name, value in best.items() if value <= 0)
    if not best:
        return []
    if not down:
        return [fact("Reaches the Azure services it needs to run",
                     f"yes, all {len(best)} in the last hour: {', '.join(sorted(best))}", HEALTHY)]
    return [fact(f"Can't reach {name}", "not once in the last hour: the parts of the service that need it fail. A rule, "
                 "route or DNS in its virtual network usually blocks it", CRITICAL) for name in down]


def _requests(codes, reasons, apis, total, backend, hour_start, limits):
    day, hour = split_counts(codes, ("gatewayresponsecodecategory", "backendresponsecodecategory"), hour_start)
    all_day, all_hour = sum(day.values()), sum(hour.values())
    facts = [fact("Requests", f"{all_day:,.0f} in 24 h, {all_hour:,.0f} in the last hour")]
    for label, own in (("Server errors (5xx) from its backends", False), ("Server errors (5xx) made by the gateway", True)):
        found, recent = _server_errors(day, own), _server_errors(hour, own)
        if found:
            facts.append(fact(label, f"{recent:,.0f} in the last hour, {found:,.0f} in 24 h",
                              error_level(recent, all_hour, limits) if recent else None))
    if not any(gw == "5xx" for gw, _ in day):
        facts.append(fact("Server errors (5xx)", "none in 24 h", HEALTHY if all_day else None))
    refused = sum(v for (gw, _), v in day.items() if gw == "4xx")
    if refused:
        facts.append(fact("Refused (4xx)", f"{refused:,.0f} in 24 h: a key, token, URL or policy the caller got wrong"))
    for reason, count in counted(reasons, "lasterrorreason")[:6]:
        words, side = reason_words(reason)
        label = f"Failed because {words}" if side else f"Failed, Azure's reason {reason}"
        facts.append(fact(label, f"{count:,.0f} in 24 h" + (f": {side} ({reason})" if side else "")))
    top = counted(apis, "apiid")[:APIS_SHOWN]
    if top:
        facts.append(fact("APIs with the most 5xx", ", ".join(f"{api} {n:,.0f}" for api, n in top)))
    whole, behind = newest(total), newest(backend)
    if whole is not None and all_hour:
        facts.append(fact("Average time, last hour", f"{whole:,.0f} ms" + (
            f", of which the backend {behind:,.0f} ms: the gateway adds {max(whole - behind, 0):,.0f} ms"
            if behind is not None else "")))
    return {"title": "Requests", "facts": facts, "note": (
        f"From Azure Monitor. A 5xx from its backends: the backend answered it; made by the gateway: no backend answer "
        f"(unreachable, timed out, or a policy failed). A 5xx is {threshold_words(limits)}.")}


def _server_errors(counts, own):
    """5xx the gateway made itself (`own`: no 5xx from a backend behind it), or the backends' own."""
    return sum(v for (gw, be), v in counts.items() if gw == "5xx" and (be != "5xx") == own)

