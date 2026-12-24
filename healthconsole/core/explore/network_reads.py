"""What every Network tab view shares: rows from Resource Graph, a subnet with its NSG, routes, peerings and how full it
is, DNS zone links, which resource holds an address, a metric's recent values, and the fact/section shapes the page
draws. Reads only."""
import ipaddress
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .. import ids, network
from ..arm import MAX_CONNECTIONS, AccessDenied, ArmError, kql_list
from ..model import CRITICAL, HEALTHY, WARNING
from . import metrics

LINK_TYPE = "microsoft.network/privatednszones/virtualnetworklinks"
NIC_TYPE, VNET_TYPE, LB_TYPE = ("microsoft.network/networkinterfaces", "microsoft.network/virtualnetworks",
                                "microsoft.network/loadbalancers")
PIP_TYPE, ZONE_TYPE = "microsoft.network/publicipaddresses", "microsoft.network/privatednszones"
# Resources whose private IPs a route or DNS record can point at.
HOLDER_TYPES = (NIC_TYPE, LB_TYPE, "microsoft.network/azurefirewalls", "microsoft.network/applicationgateways",
                "microsoft.network/virtualnetworkgateways")
NSG_COLUMNS = ["Priority", "Name", "Access", "Protocol", "Source", "Destination", "Ports"]
# What Azure does after an NSG's own rules, per direction.
NSG_DEFAULTS = {"Inbound": "allow from inside the virtual network and from Azure's load balancer, deny the rest",
                "Outbound": "allow to inside the virtual network and to the internet, deny the rest"}
METRIC_MINUTES = 30
OWNER_BATCH = 100
HOSTNAME = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")  # a DNS name and nothing a shell or KQL would read
POLICIES = {"Enabled": "On: the NSG and route table apply to private endpoints",
            "Disabled": "Off: the NSG and route table don't apply to private endpoints",
            "NetworkSecurityGroupEnabled": "NSG only: the route table doesn't apply to private endpoints",
            "RouteTableEnabled": "Route table only: the NSG doesn't apply to private endpoints"}


def props(row):
    return (row or {}).get("properties") or {}


def ref(value):
    """The ID in an ARM reference ({"id": …}), lower case; "" when there's none."""
    return ((value or {}).get("id") or "").lower() if isinstance(value, dict) else ""


def fact(label, value, status=None, note="", setting=False):
    """`setting` (here and below): how it's set up, not something wrong now: Overview's Needs attention skips it."""
    shown = ", ".join(value) if isinstance(value, list) else value
    return {"label": label, "value": "–" if shown in (None, "") else str(shown), "status": status, "note": note,
            **({"setting": True} if setting else {})}


def section(kind, title, columns, rows, note="", setting=False):
    return {"kind": kind, "title": title, "note": note, "columns": columns, "rows": rows,
            **({"setting": True} if setting else {})}


def line(*cells, status=None, link=None, note="", setting=False):
    """One table row: its cells, a status pill and what it means, and the resource the first cell names."""
    return {"cells": ["–" if c in (None, "") else str(c) for c in cells], "status": status, "id": link or None, "note": note,
            **({"setting": True} if setting else {})}


def read(errors, what, fetch, empty):
    """A read that can fail without sinking the tab: its error is named, the rest still shows."""
    try:
        return fetch()
    except AccessDenied as error:
        errors.append(str(error))
    except ArmError as error:
        errors.append(f"{what}: {str(error).splitlines()[0][:300]}")
    return empty


def each(items, fetch):
    """`fetch` over every item at once (up to the client's connection limit), results in the items' order."""
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(MAX_CONNECTIONS, len(items))) as pool:
        return list(pool.map(fetch, items))


def rows(client, resource_ids, errors):
    """{lower-case ID: row} for these resources, in one Resource Graph query."""
    wanted = sorted({i.lower() for i in resource_ids if i})
    if not wanted:
        return {}
    found = read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where tolower(id) in ({kql_list(wanted)}) | project id, name, type=tolower(type), sku, properties"), [])
    return {r["id"].lower(): r for r in found}


def network_refs(row):
    """The network resources a row names, as (subnet IDs, top-level IDs)."""
    found = {i for i in ids.referenced_ids(row) if ids.resource_type_of(i).startswith("microsoft.network/")}
    subnets = {i for i in found if ids.resource_type_of(i) == "microsoft.network/virtualnetworks/subnets"}
    return subnets, {ids.top_level(i) for i in found}


# ----------------------------------------------------------------- subnets

def subnet(vnet, subnet_id, limits):
    """One subnet from its VNet's row: range, what's attached, and how many addresses are in use."""
    found = next((s for s in props(vnet).get("subnets") or [] if (s.get("id") or "").lower() == subnet_id), {})
    p = found.get("properties") or {}
    usage = network.subnet_usage({
        "subnet": found.get("name") or ids.name_of(subnet_id), "subnetId": subnet_id, "prefix": p.get("addressPrefix"),
        "prefixes": p.get("addressPrefixes"), "used": len(p["ipConfigurations"]) if "ipConfigurations" in p else None,
        "links": len(p.get("serviceAssociationLinks") or []), "delegations": p.get("delegations")}, *limits)
    return {"id": subnet_id, "name": found.get("name") or ids.name_of(subnet_id), "vnet": vnet["id"].lower(),
            "prefix": ", ".join(usage["cidrs"]), "nsg": ref(p.get("networkSecurityGroup")),
            "route_table": ref(p.get("routeTable")), "nat_gateway": ref(p.get("natGateway")),
            "delegation": usage["delegations"], "policies": p.get("privateEndpointNetworkPolicies") or "Disabled",
            "usage": usage}


def attachments(subnets):
    return [s[k] for s in subnets for k in ("nsg", "route_table", "nat_gateway") if s[k]]


def usage_fact(usage):
    if usage["percent"] is None:
        return fact("Addresses in use", usage["note"] or "not reported", usage["status"])
    note = "Full: new instances, nodes or endpoints can't get an address." if usage["status"] == CRITICAL else ""
    return fact("Addresses in use", f"{usage['used']} of {usage['usable']} ({usage['percent']}%)", usage["status"], note)


def subnet_out(s, found, owners):
    """A subnet as the page draws it: facts, then its NSG rules, routes and its network's peerings."""
    vnet, nsg, table = found[s["vnet"]], found.get(s["nsg"]), found.get(s["route_table"])
    name = lambda i: (found.get(i) or {}).get("name") or ids.name_of(i)  # noqa: E731
    facts = [fact("Address range", s["prefix"]), usage_fact(s["usage"]), fact("NSG", name(s["nsg"]) or "none"),
             fact("Route table", name(s["route_table"]) or "none"),
             fact("NAT gateway", name(s["nat_gateway"]) or "none"), fact("Delegated to", s["delegation"] or "nothing"),
             fact("Network policies for private endpoints", POLICIES.get(s["policies"], s["policies"])),
             fact("DNS servers", (props(vnet).get("dhcpOptions") or {}).get("dnsServers") or "Azure-provided")]
    sections = [*(nsg_sections(nsg) if nsg else []),
                routes_section(table, owners, f"Routes · {table['name']}") if table else None,
                peerings_section(vnet)]
    return {"id": s["id"], "name": s["name"], "vnet_name": vnet["name"], "facts": facts,
            "sections": [x for x in sections if x and (x["rows"] or x["kind"] == "nsg")]}


# ----------------------------------------------------------------- network interfaces

def pools(ip_configuration):
    """The load balancer and App Gateway backend pools an IP configuration sits in, as "balancer / pool"."""
    found = [ref(x) for key in ("loadBalancerBackendAddressPools", "applicationGatewayBackendAddressPools")
             for x in ip_configuration.get(key) or []]
    return ", ".join(f"{ids.name_of(ids.top_level(i))} / {ids.name_of(i)}" for i in found if i)


def interfaces_section(nics, found):
    """Each network interface's addresses, the NSG on it and the pools it's in."""
    out = []
    for nic in nics:
        p = props(nic)
        nsg = ref(p.get("networkSecurityGroup"))
        for ipc in p.get("ipConfigurations") or []:
            ip = ipc.get("properties") or {}
            pip = found.get(ref(ip.get("publicIPAddress")))
            out.append(line(nic["name"], ip.get("privateIPAddress"), props(pip).get("ipAddress") or ("yes" if pip else "none"),
                            ids.name_of(ref(ip.get("subnet"))), (found.get(nsg) or {}).get("name") or ids.name_of(nsg) or "none",
                            "on" if p.get("enableAcceleratedNetworking") else "off", pools(ip) or "none", link=nic["id"]))
    return section("nics", "Network interfaces", ["Interface", "Private IP", "Public IP", "Subnet", "NSG on the interface",
                                                  "Accelerated networking", "Load balancer or gateway pools"], out)


# ----------------------------------------------------------------- NSGs, routes, peerings

def nsg_sections(nsg, where=""):
    """An NSG's rules as two tables, inbound then outbound, each by priority, with Azure's defaults that follow."""
    out = []
    for direction, defaults in NSG_DEFAULTS.items():
        mine = sorted((r for r in props(nsg).get("securityRules") or [] if props(r).get("direction") == direction),
                      key=lambda r: props(r).get("priority") or 0)
        note = f"{'After these, ' if mine else 'No rules of its own: only '}Azure's defaults: {defaults}."
        out.append({**section("nsg", f"{direction} rules · {nsg['name']}{where}", NSG_COLUMNS,  # exposure: Security's
                              [_nsg_rule(r, direction) for r in mine], note, setting=True),
                    "nsg": nsg["id"].lower(), "direction": direction})
    return out


def _nsg_rule(rule, direction):
    """One rule's row, with its sources and ports kept as lists for what judges them (network_ports)."""
    p = props(rule)
    many = lambda one, plural: p.get(plural) or ([p[one]] if p.get(one) else [])  # noqa: E731
    sources, ports = many("sourceAddressPrefix", "sourceAddressPrefixes"), many("destinationPortRange", "destinationPortRanges")
    allow = (p.get("access") or "").lower() == "allow"
    groups = lambda key: [f"{ids.name_of(ref(x))} (group)" for x in p.get(key) or []]  # noqa: E731
    return {**line(p.get("priority"), rule.get("name"), p.get("access"), p.get("protocol"),
                   ", ".join(sources + groups("sourceApplicationSecurityGroups")),
                   ", ".join(many("destinationAddressPrefix", "destinationAddressPrefixes")
                             + groups("destinationApplicationSecurityGroups")), ", ".join(ports),
                   status=None if allow else WARNING),
            "sources": sources, "ports": ports, "allow": allow, "inbound": direction == "Inbound"}


def next_hops(*tables):
    """The appliance IPs these route tables send traffic to."""
    return {props(r).get("nextHopIpAddress") for t in tables if t for r in props(t).get("routes") or []
            if props(r).get("nextHopIpAddress")}


def routes_section(table, owners, title):
    out = []
    for r in props(table).get("routes") or []:
        p, hop = props(r), props(r).get("nextHopIpAddress") or ""
        held = owners.get(hop) if hop else None
        status, note = None, ""
        if hop and held is not None and not held:
            status, note = WARNING, "Nothing your session can read holds this address: traffic may go nowhere."
        out.append(line(r.get("name"), p.get("addressPrefix"), p.get("nextHopType"),
                        f"{hop} ({', '.join(held)})" if held else hop, status=status, note=note))
    return section("routes", title, ["Route", "Address prefix", "Next hop", "Next hop IP"], out)


def peerings_section(vnet):
    return section("peerings", f"Peerings · {vnet['name']}", ["Peering", "Remote network", "State", "Sync", "Gateway"],
                   [_peering(p) for p in props(vnet).get("virtualNetworkPeerings") or []])


def _peering(peering):
    p = props(peering)
    state, sync = p.get("peeringState") or "", p.get("peeringSyncLevel") or ""
    gateway = "uses the remote one" if p.get("useRemoteGateways") else "shares its own" if p.get("allowGatewayTransit") else ""
    status, note = HEALTHY, ""
    if state and state != "Connected":
        status, note = CRITICAL, f"{state}: no traffic flows between the two networks."
    elif sync and sync != "FullyInSync":
        status, note = WARNING, "An address space changed and the peering wasn't synced: new ranges aren't reachable."
    return line(peering.get("name"), ids.name_of(ref(p.get("remoteVirtualNetwork"))), state, sync, gateway,
                status=status, note=note)


# ----------------------------------------------------------------- DNS zones

def zones(client, zone_ids, vnet_ids, errors):
    """Each zone with the virtual networks linked to it; no link means nothing resolves names through it."""
    if not zone_ids:
        return []
    under = " or ".join(f"tolower(id) startswith {json.dumps(zone + '/virtualnetworklinks/')}" for zone in sorted(zone_ids))
    links = read(errors, "DNS zone links", lambda: client.query(
        f"Resources | where type =~ '{LINK_TYPE}' | where {under} | project id, name, properties"), [])
    out, own = [], {v.lower() for v in vnet_ids}
    for zone in sorted(zone_ids):
        mine = [_link(link) for link in links if link["id"].lower().split("/virtualnetworklinks/")[0] == zone]
        out.append({"id": zone, "name": ids.name_of(zone), "links": mine,
                    "endpoint_vnet_linked": any(link["vnet_id"].lower() in own for link in mine),
                    "status": CRITICAL if not mine else None,
                    "note": "Linked to no virtual network: nothing resolves names through it." if not mine else ""})
    return out


def link_status(link):
    return HEALTHY if (props(link).get("virtualNetworkLinkState") or "") in ("", "Completed") else WARNING


def _link(link):
    vnet = ref(props(link).get("virtualNetwork"))
    return {"vnet": ids.name_of(vnet), "vnet_id": vnet, "registration": bool(props(link).get("registrationEnabled")),
            "state": props(link).get("virtualNetworkLinkState") or "", "status": link_status(link)}


# ----------------------------------------------------------------- who holds an address

def ip_owners(client, ips, errors):
    """{IP: [names of what holds it]} for private IPs; [] when nothing readable has it, and an IP is left out when
    its read failed."""
    return owner_names(holders(client, ips, errors))


def owner_names(held):
    """holders' answer as ip_owners gives it: {IP: [names]}."""
    return {ip: [holder_name(row) for row in found] for ip, found in held.items()}


def holders(client, ips, errors):
    """{IP: [rows of what holds it]} for private IPs, a query per 100 (as ip_owners)."""
    wanted = sorted({ip for ip in ips if is_ip(ip)})
    out = {}
    for start in range(0, len(wanted), OWNER_BATCH):
        chunk = wanted[start:start + OWNER_BATCH]
        clause = " or ".join(f"tostring(properties) contains '\"{ip}\"'" for ip in chunk)
        found = read(errors, "address owners", lambda: client.query(
            f"Resources | where type in~ ({kql_list(HOLDER_TYPES)}) | where {clause} | project id, name, type, properties"),
            None)
        if found is None:
            continue
        held = [(set(private_ips(row.get("properties"))), row) for row in found]
        out.update({ip: [row for ips_, row in held if ip in ips_] for ip in chunk})
    return out


def is_ip(value):
    try:
        ipaddress.ip_address(value or "")
        return True
    except ValueError:
        return False


def private_ips(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "privateIPAddress" and isinstance(item, str):
                yield item
            else:
                yield from private_ips(item)
    elif isinstance(value, list):
        for item in value:
            yield from private_ips(item)


def holder_name(row):
    """A network interface is named by what it belongs to: the VM or private endpoint people know."""
    p = props(row)
    owner = ref(p.get("virtualMachine")) or ref(p.get("privateEndpoint"))
    return f"{row['name']} on {ids.name_of(owner)}" if owner else row["name"]


# ----------------------------------------------------------------- metrics

def metric(client, resource_id, name, aggregation, errors, metric_filter=None, minutes=METRIC_MINUTES):
    """{series label: [values, oldest first]} for the last half hour; {} when the resource doesn't report it."""
    end = datetime.now(timezone.utc).replace(microsecond=0)
    _, series = read(errors, f"{name} metric", lambda: metrics.read(
        client, resource_id, name, aggregation, end - timedelta(minutes=minutes), end, "PT5M",
        metric_filter=metric_filter), (None, []))
    return {s["label"]: [v for _, v in s["points"] if v is not None] for s in series}


def ip_key(text):
    try:
        return (0, ipaddress.ip_address(text))
    except ValueError:
        return (1, text)


def latest(values):
    return values[-1] if values else None


# ----------------------------------------------------------------- load balancers

def load_balancer(client, lb, pips, errors, only=()):
    """A load balancer's rules and, per backend, whether its health probe answers: (facts, sections, hosts). With
    `only` (a resource's own addresses), the probe table keeps those backends."""
    p = props(lb)
    fronts = {(f.get("id") or "").lower(): f for f in p.get("frontendIPConfigurations") or []}
    probes = {(x.get("id") or "").lower(): props(x) for x in p.get("probes") or []}
    address = lambda front: (props(front).get("privateIPAddress")  # noqa: E731
                             or props(pips.get(ref(props(front).get("publicIPAddress")))).get("ipAddress") or "")
    rules, hosts = [], []
    for r in p.get("loadBalancingRules") or []:
        rp = props(r)
        front, probe = fronts.get(ref(rp.get("frontendIPConfiguration"))), probes.get(ref(rp.get("probe"))) or {}
        ip = address(front) if front else ""
        rules.append(line(r.get("name"), f"{ip}:{rp.get('frontendPort')}" if ip else rp.get("frontendPort"),
                          rp.get("backendPort"), " ".join(str(x) for x in (probe.get("protocol"), probe.get("port"),
                                                                           probe.get("requestPath")) if x)))
        if ip and rp.get("frontendPort"):
            hosts.append((ip, ip, rp.get("frontendPort")))
    facts = [fact("SKU", (lb.get("sku") or {}).get("name")),
             fact("Frontend addresses", [address(f) or f.get("name") for f in fronts.values()])]
    sections = [section("lb-rules", f"Load balancer rules · {lb['name']}", ["Rule", "Frontend", "Backend port", "Health probe"],
                        rules), _probe_health(client, lb, errors, set(only))]
    return facts, sections, hosts


def _probe_health(client, lb, errors, only):
    """Each backend's health probe answers over the last half hour (Standard SKU only reports it)."""
    answered = metric(client, lb["id"], "DipAvailability", "Average", errors, metric_filter="BackendIPAddress eq '*'")
    mine = {k: v for k, v in answered.items() if not only or k in only}
    out = []
    for backend, values in sorted(mine.items(), key=lambda item: ip_key(item[0])):
        now = latest(values)
        status = None if now is None else HEALTHY if now >= 100 else CRITICAL if now == 0 else WARNING
        note = ("The probe gets no answer: the load balancer sends it nothing." if status == CRITICAL else
                "Some probes fail: it drops in and out of rotation." if status == WARNING else "")
        out.append(line(backend, "–" if now is None else f"{round(now)}%", status=status, note=note))
    others = len(answered) - len(mine)
    note = (f"This resource's addresses only; the load balancer has {others} other backend(s)." if others else
            "" if out else "No probe data: a Basic load balancer doesn't report it, or nothing is in its backend.")
    return section("lb-health", f"Health probe answers per backend, last {METRIC_MINUTES} minutes · {lb['name']}",
                   ["Backend address", "Probe answered"], out, note)
