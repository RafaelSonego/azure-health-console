"""Where an App Service app's internet calls really leave, and from which public addresses, for the plan's and the app's
Network tab: the plan's own, an appliance behind the subnet's 0.0.0.0/0 route (or where that appliance's own subnet
sends them), a Virtual WAN hub's default route, the subnet's NAT gateway. Yellow where a route a gateway announces,
which nothing the console reads keeps, could change the answer. Resource Graph and GETs only: Reader is enough."""
import re

from .. import ids
from ..arm import kql_list
from ..model import WARNING
from .network_reads import NIC_TYPE, holder_name, ip_key, line, props, read, ref, rows

APP_SERVICE = "App Service's addresses"
FIREWALL_TYPE, HUB_TYPE, VWAN_API = "microsoft.network/azurefirewalls", "microsoft.network/virtualhubs", "2024-05-01"
HUB_RG = re.compile(r"rg_(.+)_[0-9a-f]{8}-[0-9a-f-]{27}")  # matched on a lower-case ID
HUB_GATEWAYS = {"expressRouteGateway": "ExpressRoute", "vpnGateway": "VPN"}
NOTE = ("From each app's integration subnet: its route table and NAT gateway, the default route a Virtual WAN hub sends "
        "it, and where the appliance it routes to sends calls on. Yellow where a route a VPN or ExpressRoute gateway "
        "announces could change the answer: only Azure's effective routes show those, a call the console doesn't make.")
FIXED = {"VirtualNetworkGateway": ("your own network, through the gateway", None, "The 0.0.0.0/0 route sends them to "
                                   "the VPN or ExpressRoute gateway: your network decides where they leave."),
         "None": ("nowhere", WARNING, "The subnet's 0.0.0.0/0 route drops them."),
         "unread": ("unknown", None, "Its integration subnet couldn't be read.")}


def default_route(table):
    """A route table's 0.0.0.0/0 route (its properties), or None."""
    return next((props(r) for r in props(table).get("routes") or [] if props(r).get("addressPrefix") == "0.0.0.0/0"), None)


def routes_all(app):
    p = props(app)
    routing = p.get("outboundVnetRouting") or {}  # where Resource Graph keeps it; vnetRouteAllEnabled is the older name
    return bool(routing.get("applicationTraffic") or routing.get("allTraffic") or p.get("vnetRouteAllEnabled")
                or (p.get("siteConfig") or {}).get("vnetRouteAllEnabled"))


def hub_of(peering):
    """The Virtual WAN hub a peering goes to (Azure keeps the hub's network in RG_<hub>_<guid>), or ""."""
    found = HUB_RG.fullmatch(ids.resource_group_of(ref(props(peering).get("remoteVirtualNetwork"))))
    return found[1] if found else ""


# ----------------------------------------------------------------- the way out, from the app's subnet

def _way(app, reach):
    """(kind, ref, …): ("app",), ("appliance", next-hop IP), a FIXED kind, or ("open", VNet, NAT ID, whether the
    subnet learns gateway routes) for _finish. Without routing all traffic calls skip the subnet; a route beats NAT."""
    subnet_id = (props(app).get("virtualNetworkSubnetId") or "").lower()
    if not subnet_id or not routes_all(app):
        return ("app", "", "")
    subnet = next((s for s in reach["subnets"] if s["id"] == subnet_id), None)
    if subnet is None:
        return ("unread", "", "")
    table = reach["rows"].get(subnet["route_table"])
    route = default_route(table) or {}
    hop = route.get("nextHopType")
    if hop == "VirtualAppliance":
        return ("appliance", route.get("nextHopIpAddress") or "", "")
    if hop in FIXED:
        return (hop, "", "")
    return ("open", subnet["vnet"], subnet["nat_gateway"], not props(table).get("disableBgpRoutePropagation"))


def _finish(way, hubs, reach):
    """An open way: the hub's default route if it sends one, else the NAT gateway, else App Service's addresses, with
    the doubt ("learns:<from what>" or "unread:<hub>") when a route nothing here keeps could still win."""
    if way[0] != "open":
        return way
    _, vnet, nat, learns = way
    kind, value = hubs.get(vnet, ("", "")) if learns else ("", "")
    if kind == "route":
        return ("hub", value, "")
    doubt = f"{kind}:{value}" if kind else ""
    if learns and not doubt and _uses_gateway(reach["rows"].get(vnet)):
        doubt = "learns:the VPN or ExpressRoute gateway it uses"
    return ("nat", nat, doubt) if nat else ("app", "", doubt)


def _uses_gateway(vnet):
    """Whether a network outside Virtual WAN learns routes from a gateway: its own, or its peer's."""
    p = props(vnet)
    return any(props(x).get("useRemoteGateways") and not hub_of(x) for x in p.get("virtualNetworkPeerings") or []) or any(
        (s.get("name") or "").lower() == "gatewaysubnet" and props(s).get("ipConfigurations") for s in p.get("subnets") or [])


# ----------------------------------------------------------------- what a Virtual WAN hub sends a network

def hub_defaults(client, vnets, errors):
    """{VNet ID: ("route", next-hop ID) | ("learns", from what) | ("unread", hub)} for VNets connected to a Virtual WAN
    hub whose connection takes the hub's default route. One query, then per hub its connections, intent and tables."""
    wanted = {}
    for vnet in vnets:
        for peering in props(vnet).get("virtualNetworkPeerings") or []:
            if hub_of(peering):
                wanted.setdefault(hub_of(peering), set()).add(vnet["id"].lower())
    if not wanted:
        return {}
    hubs = read(errors, "Resource Graph", lambda: client.query(  # the hub's network sits in a subscription Azure owns
        f"Resources | where type =~ '{HUB_TYPE}' | where name in~ ({kql_list(sorted(wanted))}) | project id, name,"
        " properties"), [])
    out = {vnet: ("unread", name) for name, spokes in wanted.items() for vnet in spokes}  # until a hub answers
    for hub in hubs:
        out.update(_hub_default(client, hub, wanted.get(hub["name"].lower(), set()), errors))
    return {vnet: answer for vnet, answer in out.items() if answer}


def _hub_default(client, hub, spokes, errors):
    """{VNet: answer, or None when the hub doesn't send it 0.0.0.0/0} for the spokes this hub has a connection for."""
    connections = read(errors, "Virtual WAN", lambda: client.get_paged(f"{hub['id']}/hubVirtualNetworkConnections",
                                                                       VWAN_API), None)
    if connections is None:
        return {}
    mine = {ref(props(c).get("remoteVirtualNetwork")): c for c in connections
            if ref(props(c).get("remoteVirtualNetwork")) in spokes}
    out = {vnet: None for vnet, c in mine.items() if not props(c).get("enableInternetSecurity")}
    taking = {vnet: c for vnet, c in mine.items() if vnet not in out}
    if not taking:
        return out
    intents = read(errors, "Virtual WAN", lambda: client.get_paged(f"{hub['id']}/routingIntent", VWAN_API), None)
    internet = next((p.get("nextHop") for i in intents or [] for p in props(i).get("routingPolicies") or []
                     if "Internet" in (p.get("destinations") or [])), None)
    gateways = " and ".join(label for key, label in HUB_GATEWAYS.items() if props(hub).get(key))
    learns = ("learns", f"the Virtual WAN hub's {gateways} gateway") if gateways else None
    tables = {}
    for vnet, connection in taking.items():
        table = ref((props(connection).get("routingConfiguration") or {}).get("associatedRouteTable"))
        if table and table not in tables:
            tables[table] = read(errors, "Virtual WAN", lambda: client.get(table, VWAN_API), None)
        hop = internet or next((r.get("nextHop") for r in props(tables.get(table)).get("routes") or []
                                if "0.0.0.0/0" in (r.get("destinations") or [])), None)
        unread = intents is None or (table and tables[table] is None)
        out[vnet] = ("route", hop.lower()) if hop else ("unread", hub["name"]) if unread else learns
    return out


# ----------------------------------------------------------------- where an appliance sends calls on

def _exits(client, holders, found, errors):
    """{holder ID: ("nat", NAT ID) | ("forced", next hop) | None}: a firewall's or appliance NIC's own subnet, read
    from its network (two queries at most). Its NAT gateway beats its own public IPs; a route away from the internet
    sends the calls on."""
    subnets = {h["id"].lower(): {ref(props(c).get("subnet")) for c in props(h).get("ipConfigurations") or []} - {""}
               for h in holders if h.get("type", "").lower() in (FIREWALL_TYPE, NIC_TYPE)}
    every = set().union(*subnets.values()) if subnets else set()
    found.update(rows(client, {ids.top_level(s) for s in every} - set(found), errors))
    attached = {s: _subnet_props(found.get(ids.top_level(s)), s) for s in every}
    found.update(rows(client, {ref(p.get(k)) for p in attached.values() for k in ("natGateway", "routeTable")}
                      - {""} - set(found), errors))
    return {holder: next(filter(None, (_exit(attached[s], found) for s in sorted(own))), None)
            for holder, own in subnets.items()}


def _exit(subnet, found):
    hop = (default_route(found.get(ref(subnet.get("routeTable")))) or {}).get("nextHopType")
    nat = ref(subnet.get("natGateway"))
    return ("forced", hop) if hop and hop != "Internet" else ("nat", nat) if nat else None


def _subnet_props(vnet, subnet_id):
    return next((props(s) for s in props(vnet).get("subnets") or [] if (s.get("id") or "").lower() == subnet_id), {})


# ----------------------------------------------------------------- putting it together

def _public_ids(row):
    """The public IPs and prefixes a NAT gateway, firewall or appliance NIC sends from."""
    p = props(row)
    return {ref(x) for x in (p.get("publicIpAddresses") or []) + (p.get("publicIpPrefixes") or [])} | {
        ref(props(c).get("publicIPAddress")) for c in p.get("ipConfigurations") or []}


def egress(client, apps, reach, errors):
    """{app ID: (where its internet calls leave, [public addresses], status, note, doubt)}: `doubt` when the colour
    says a route could change the answer (a setting to check), not that calls are dropped now."""
    ways = {a["id"]: _way(a, reach) for a in apps}
    vnets = {w[1] for w in ways.values() if w[0] == "open"}
    hubs = hub_defaults(client, [reach["rows"][v] for v in vnets if v in reach["rows"]], errors) if vnets else {}
    ways = {k: _finish(w, hubs, reach) for k, w in ways.items()}
    found = dict(reach["rows"])
    found.update(rows(client, {w[1] for w in ways.values() if w[0] == "hub"} - set(found), errors))
    held = {w[1]: (reach.get("held") or {}).get(w[1]) or [] for w in ways.values() if w[0] == "appliance"}
    exits = _exits(client, [h for hs in held.values() for h in hs], found, errors)
    senders = {w: _senders(w, held, exits, found) for w in set(ways.values())}
    pips = rows(client, set().union(*(_public_ids(r) for rs in senders.values() for r in rs)) - {""}, errors)
    context = {"found": found, "held": held, "exits": exits, "senders": senders, "pips": pips}
    return {a["id"]: (*_describe(a, ways[a["id"]], context), bool(ways[a["id"]][2]) and ways[a["id"]][0] not in FIXED)
            for a in apps}


def _senders(way, held, exits, found):
    """The rows whose public IPs a way's calls leave from."""
    if way[0] == "appliance":
        out = []
        for holder in held[way[1]]:
            exit_ = exits.get(holder["id"].lower())
            out += [] if exit_ and exit_[0] == "forced" else [found.get(exit_[1]) or {}] if exit_ else [holder]
        return out
    return [found.get(way[1]) or {}] if way[0] in ("nat", "hub") else []


def _addresses(rows_, pips):
    hub = {a.get("address") for r in rows_ for a in ((props(r).get("hubIPAddresses") or {}).get("publicIPs") or {})
           .get("addresses") or []}
    own = {props(pips.get(i)).get("ipAddress") or props(pips.get(i)).get("ipPrefix") for r in rows_ for i in _public_ids(r)}
    return sorted((own | hub) - {None, ""}, key=ip_key)


def _describe(app, way, context):
    found, addresses = context["found"], _addresses(context["senders"][way], context["pips"])
    name = (found.get(way[1]) or {}).get("name") or ids.name_of(way[1])
    if way[0] == "appliance":
        return _appliance(way[1], context["held"][way[1]], context, addresses)
    if way[0] == "hub":
        return f"{name}, in the Virtual WAN hub", addresses, None, "The hub sends the network 0.0.0.0/0, ahead of any NAT gateway."
    if way[0] in FIXED:
        return (FIXED[way[0]][0], [], *FIXED[way[0]][1:])
    if way[0] == "nat":
        where = f"NAT gateway {name}"
    else:
        where, addresses = APP_SERVICE, sorted({ip.strip() for ip in (props(app).get("outboundIpAddresses") or "")
                                                .split(",") if ip.strip()}, key=ip_key)
    return (where, addresses, *_doubt(way[2]))


def _doubt(doubt):
    """(status, note) for a way a route nothing here keeps could still change."""
    if not doubt:
        return None, ""
    kind, what = doubt.split(":", 1)
    if kind == "unread":
        return WARNING, (f"Its network is connected to Virtual WAN hub {what}, which couldn't be read (Reader on the "
                         "hub's subscription is needed): if the hub sends it 0.0.0.0/0, these calls go there instead.")
    return WARNING, (f"Its network learns routes from {what}: if your network announces 0.0.0.0/0 through it, these "
                     "calls go that way instead.")


def _appliance(ip, holders, context, addresses):
    names = ", ".join(map(holder_name, holders)) or f"the appliance at {ip}"
    if not holders:
        return names, [], None, "Nothing readable holds the route's next-hop address."
    exits = [context["exits"].get(h["id"].lower()) for h in holders]
    forced = next((e[1] for e in exits if e and e[0] == "forced"), None)
    if forced:
        return (f"{names}, then your own network", [], None, f"The appliance's own subnet sends 0.0.0.0/0 to "
                f"{forced}: calls leave from wherever that sends them.")
    nat = next((e[1] for e in exits if e and e[0] == "nat"), None)
    if nat:
        return (f"{names}, through NAT gateway {(context['found'].get(nat) or {}).get('name') or ids.name_of(nat)}",
                addresses, None, "The NAT gateway on the appliance's subnet sends its calls out, ahead of its own "
                "public IPs.")
    return names, addresses, None, ""


def rows_by_way(apps, answers):
    """The plan's apps grouped by where their internet calls leave: one row per way out, the most used first."""
    groups = {}
    for app in apps:
        where, addresses, status, note, doubt = answers[app["id"]]
        groups.setdefault((where, tuple(addresses), status, note, doubt), []).append(app["name"])
    ordered = sorted(groups.items(), key=lambda g: -len(g[1]))
    return [line(where, ", ".join(addresses) or "–", f"{len(names)} of {len(apps)}", status=status, note=note,
                 setting=doubt) for (where, addresses, status, note, doubt), names in ordered]
