"""The Network tab for network resources themselves: a VNet, NSG, route table, private DNS zone, load balancer, public
IP, NAT gateway, Azure Firewall, VPN/ExpressRoute gateway and connection, Traffic Manager. Each reads what it needs and
returns {facts, sections, hosts, zone_ids, path_ids}, red where the data says traffic breaks. Reads only."""
import json

from .. import ids, taxonomy
from ..model import CRITICAL, HEALTHY, WARNING
from . import network_reads as nr
from .network_reads import fact, line, props, read, ref, rows, section

DNS_API, CONNECTION_API = "2020-06-01", "2024-05-01"
RECORD_PAGES = 2  # 200 records: a zone with auto-registration can hold thousands
CONNECTION_COLUMNS = ["Connection", "Type", "Other side", "Status", "Data in", "Data out"]
CONNECTION_STATUS = {"Connected": HEALTHY, "Connecting": WARNING, "Unknown": WARNING, "NotConnected": CRITICAL}
TM_STATUS = {"Online": HEALTHY, "Degraded": CRITICAL, "Inactive": WARNING}


def _named(found, resource_id):
    return (found.get(resource_id) or {}).get("name") or ids.name_of(resource_id) if resource_id else "none"


def _applies_to(subnet_ids, nics=(), found=None):
    """Blast radius: every subnet and network interface a shared resource (NSG, route table, NAT gateway) is on."""
    found = found or {}
    out = [line(ids.name_of(s), "subnet", ids.name_of(s.split("/subnets/")[0]), link=s) for s in subnet_ids]
    out += [line(nr.holder_name(found[n]) if n in found else ids.name_of(n), "network interface", "–", link=n) for n in nics]
    return section("applies", "What it applies to", ["Name", "Kind", "Virtual network"], out,
                   "" if out else "Attached to nothing: it applies nowhere.")


def _vnet(client, target, errors, limits):
    p, vnet_id = props(target), target["id"].lower()
    subnets = [nr.subnet(target, (s.get("id") or "").lower(), limits) for s in p.get("subnets") or []]
    found = rows(client, nr.attachments(subnets), errors)
    subnet_rows = []
    for s in subnets:
        usage = nr.usage_fact(s["usage"])
        subnet_rows.append(line(s["name"], s["prefix"], usage["value"], _named(found, s["nsg"]), _named(found, s["route_table"]),
                                _named(found, s["nat_gateway"]), s["delegation"], status=s["usage"]["status"],
                                note=usage["note"], link=s["id"]))
    links = read(errors, "DNS zone links", lambda: client.query(
        f"Resources | where type =~ '{nr.LINK_TYPE}' | where tolower(tostring(properties.virtualNetwork.id)) == "
        f"{json.dumps(vnet_id)} | project id, name, properties"), [])
    zone_rows = [line(ids.name_of(link["id"].lower().split("/virtualnetworklinks/")[0]),
                      "on" if props(link).get("registrationEnabled") else "off", props(link).get("virtualNetworkLinkState"),
                      status=nr.link_status(link)) for link in links]
    return {"facts": [fact("Address space", (p.get("addressSpace") or {}).get("addressPrefixes")),
                      fact("DNS servers", (p.get("dhcpOptions") or {}).get("dnsServers") or "Azure-provided"),
                      fact("DDoS protection", "on" if p.get("enableDdosProtection") else "off")],
            "sections": [section("vnet-subnets", "Subnets", ["Subnet", "Range", "Addresses in use", "NSG", "Route table",
                                                             "NAT gateway", "Delegated to"], subnet_rows),
                         nr.peerings_section(target),
                         section("vnet-zones", "Private DNS zones it resolves", ["Zone", "Auto-registration", "Link state"],
                                 zone_rows, "" if zone_rows else "No private DNS zone is linked: private endpoint names "
                                 "resolve here only through DNS servers that forward to a linked network.")],
            "path_ids": list(found)}


def _nsg(client, target, errors, limits):
    p = props(target)
    subnet_ids, nic_ids = [ref(s) for s in p.get("subnets") or []], [ref(n) for n in p.get("networkInterfaces") or []]
    nics = rows(client, nic_ids, errors)
    return {"facts": [fact("Applies to", f"{len(subnet_ids)} subnet(s), {len(nic_ids)} network interface(s)")],
            "sections": [*nr.nsg_sections(target), _applies_to(subnet_ids, nic_ids, nics)]}


def _route_table(client, target, errors, limits):
    p = props(target)
    owners = nr.ip_owners(client, nr.next_hops(target), errors)
    subnet_ids = [ref(s) for s in p.get("subnets") or []]
    return {"facts": [fact("Routes learned from VPN or ExpressRoute", "ignored on these subnets"
                           if p.get("disableBgpRoutePropagation") else "used")],
            "sections": [nr.routes_section(target, owners, "Routes"), _applies_to(subnet_ids)]}


def _dns_zone(client, target, errors, limits):
    records, more = read(errors, "DNS records", lambda: client.get_pages(
        f"{target['id']}/A", DNS_API, max_pages=RECORD_PAGES), ([], False))
    pairs = [(r.get("name"), a.get("ipv4Address"), props(r).get("isAutoRegistered"))
             for r in records for a in props(r).get("aRecords") or []]
    owners = nr.ip_owners(client, [ip for _, ip, _ in pairs], errors)
    privatelink = target["name"].lower().startswith("privatelink.")
    out = []
    for name, ip, auto in pairs:
        held = owners.get(ip)
        status, note = (HEALTHY, "") if held else (None, "")
        if held is not None and not held:
            status, note = ((CRITICAL, "No private endpoint has this address: left behind when one was deleted or recreated.")
                            if privatelink else (None, "Nothing your session can read has this address."))
        out.append(line(f"{name}.{target['name']}" if name != "@" else target["name"], ip,
                        ", ".join(held or []) or "–", "auto" if auto else "", status=status, note=note))
    return {"facts": [fact("Record sets", props(target).get("numberOfRecordSets"))],
            "sections": [section("dns-records", "A records", ["Name", "Answers", "Held by", "Registered"], out,
                                 "The first 200 records only." if more else "")],
            "zone_ids": {target["id"].lower()}}


def _load_balancer(client, target, errors, limits):
    p = props(target)
    pips = rows(client, [ref(props(f).get("publicIPAddress")) for f in p.get("frontendIPConfigurations") or []], errors)
    facts, sections, hosts = nr.load_balancer(client, target, pips, errors)
    data_path = nr.latest(next(iter(nr.metric(client, target["id"], "VipAvailability", "Average", errors).values()), []))
    if data_path is not None:
        facts.append(fact("Frontend answering (data path)", f"{round(data_path)}%",
                          HEALTHY if data_path >= 100 else CRITICAL if data_path == 0 else WARNING,
                          "" if data_path >= 100 else "Azure can't reach the frontend through the load balancer."))
    members = [line(b.get("name"), len(props(b).get("backendIPConfigurations") or [])
                    + len(props(b).get("loadBalancerBackendAddresses") or [])) for b in p.get("backendAddressPools") or []]
    return {"facts": facts, "hosts": hosts, "path_ids": list(pips),
            "sections": [section("lb-pools", "Backend pools", ["Pool", "Members"], members), *sections]}


def _public_ip(client, target, errors, limits):
    p = props(target)
    owner = ids.top_level(ref(p.get("ipConfiguration")) or ref(p.get("natGateway")))
    state = p.get("provisioningState") or ""
    fqdn = (p.get("dnsSettings") or {}).get("fqdn")
    return {"facts": [fact("Address", p.get("ipAddress") or "not allocated"), fact("Allocation", p.get("publicIPAllocationMethod")),
                      fact("SKU", (target.get("sku") or {}).get("name")), fact("DNS name", fqdn or "none"),
                      fact("Attached to", f"{ids.name_of(owner)} ({taxonomy.display_name(ids.resource_type_of(owner))})"
                           if owner else "nothing", None if owner else WARNING, "" if owner else "Nothing answers on it: "
                           "a DNS record or an allow list that still names this address points at nothing."),
                      fact("State", state, CRITICAL if state == "Failed" else None,
                           "Its last change failed: check the resource's Activity tab." if state == "Failed" else "")],
            "hosts": [(fqdn, p.get("ipAddress"), None)], "path_ids": [owner]}


def _nat_gateway(client, target, errors, limits):
    p = props(target)
    pips = rows(client, [ref(x) for x in p.get("publicIpAddresses") or []], errors)
    failed = nr.metric(client, target["id"], "SNATConnectionCount", "Total", errors, metric_filter="ConnectionState eq 'Failed'")
    lost = round(sum(sum(v) for v in failed.values())) if failed else None
    facts = [fact("Public addresses", [props(x).get("ipAddress") or x["name"] for x in pips.values()] or "none"),
             fact("Public IP prefixes", [ids.name_of(ref(x)) for x in p.get("publicIpPrefixes") or []] or "none"),
             fact("Idle timeout", f"{p.get('idleTimeoutInMinutes') or 4} minutes")]
    if lost is not None:
        facts.append(fact(f"Failed connections, last {nr.METRIC_MINUTES} minutes", lost, CRITICAL if lost else HEALTHY,
                          "Out of SNAT ports: add public addresses or reuse connections." if lost else ""))
    return {"facts": facts, "sections": [_applies_to([ref(s) for s in p.get("subnets") or []])], "path_ids": list(pips)}


def _firewall(client, target, errors, limits):
    p = props(target)
    configs = [props(c) for c in p.get("ipConfigurations") or []]
    pips = rows(client, [ref(c.get("publicIPAddress")) for c in configs], errors)
    health = nr.latest(next(iter(nr.metric(client, target["id"], "FirewallHealth", "Average", errors).values()), []))
    snat = nr.latest(next(iter(nr.metric(client, target["id"], "SNATPortUtilization", "Maximum", errors).values()), []))
    facts = [fact("Tier", (p.get("sku") or {}).get("tier")),
             fact("Private address", [c["privateIPAddress"] for c in configs if c.get("privateIPAddress")] or "none"),
             fact("Public addresses", [props(x).get("ipAddress") or x["name"] for x in pips.values()] or "none"),
             fact("Policy", ids.name_of(ref(p.get("firewallPolicy"))) or "classic rules"),
             fact("Threat intelligence", p.get("threatIntelMode"))]
    if health is not None:
        facts.append(fact("Health now", f"{round(health)}%", HEALTHY if health >= 100 else WARNING,
                          "" if health >= 100 else "Azure reports it degraded; running out of SNAT ports is the usual cause."))
    if snat is not None:
        facts.append(fact("SNAT ports in use, peak", f"{round(snat)}%", WARNING if snat >= 80 else HEALTHY,
                          "Close to running out: outbound connections start failing at 100%." if snat >= 80 else ""))
    return {"facts": facts, "path_ids": list(pips) + [ref(p.get("firewallPolicy"))]}


def _connection_line(connection):
    p = props(connection)
    status = p.get("connectionStatus") or ""
    peer = ref(p.get("localNetworkGateway2")) or ref(p.get("virtualNetworkGateway2")) or ref(p.get("peer"))
    return line(connection.get("name"), p.get("connectionType"), ids.name_of(peer), status,
                _bytes(p.get("ingressBytesTransferred")), _bytes(p.get("egressBytesTransferred")),
                status=CONNECTION_STATUS.get(status), link=connection.get("id"),
                note="No tunnel: nothing crosses it." if status == "NotConnected" else "")


def _bytes(value):
    return f"{value / 2**20:,.1f} MiB" if isinstance(value, (int, float)) else None


def _live(client, connections, errors):
    """Each connection as ARM reports it now: Resource Graph doesn't keep the tunnel's status."""
    def one(c):
        return read(errors, "connection status", lambda: client.get(c["id"], CONNECTION_API), None) or c
    return nr.each(connections, one)


def _gateway(client, target, errors, limits):
    p, gid = props(target), json.dumps(target["id"].lower())
    found = read(errors, "Resource Graph", lambda: client.query(
        "Resources | where type =~ 'microsoft.network/connections'"
        f" | where tolower(tostring(properties.virtualNetworkGateway1.id)) == {gid}"
        f" or tolower(tostring(properties.virtualNetworkGateway2.id)) == {gid} | project id, name, properties"), [])
    connections = _live(client, found, errors)
    return {"facts": [fact("Type", p.get("gatewayType")), fact("VPN type", p.get("vpnType")),
                      fact("SKU", (p.get("sku") or {}).get("name")), fact("Active-active", "on" if p.get("activeActive") else "off"),
                      fact("BGP", f"on, ASN {(p.get('bgpSettings') or {}).get('asn')}" if p.get("enableBgp") else "off")],
            "sections": [section("connections", "Connections", CONNECTION_COLUMNS, [_connection_line(c) for c in connections],
                                 "" if connections else "No connections.")],
            "path_ids": [c["id"] for c in found]}


def _connection(client, target, errors, limits):
    live = _live(client, [target], errors)[0]
    return {"sections": [section("connections", "Connection", CONNECTION_COLUMNS, [_connection_line(live)])],
            "path_ids": [ref(props(target).get(k)) for k in ("virtualNetworkGateway1", "localNetworkGateway2", "virtualNetworkGateway2")]}


def _traffic_manager(client, target, errors, limits):
    p = props(target)
    dns, monitor = p.get("dnsConfig") or {}, p.get("monitorConfig") or {}
    fqdn = dns.get("fqdn") or (f"{dns['relativeName']}.trafficmanager.net" if dns.get("relativeName") else "")
    overall = monitor.get("profileMonitorStatus") or ""
    endpoints = [line(e.get("name"), (e.get("properties") or {}).get("target"), (e.get("properties") or {}).get("endpointStatus"),
                      (e.get("properties") or {}).get("endpointMonitorStatus"),
                      status=TM_STATUS.get((e.get("properties") or {}).get("endpointMonitorStatus")),
                      note="Fails its health check: Traffic Manager stops sending people there."
                      if (e.get("properties") or {}).get("endpointMonitorStatus") == "Degraded" else "")
                 for e in p.get("endpoints") or []]
    check = " ".join(str(x) for x in (monitor.get("protocol"), monitor.get("port"), monitor.get("path")) if x)
    return {"facts": [fact("DNS name", fqdn), fact("Routing", p.get("trafficRoutingMethod")), fact("Health check", check),
                      fact("Overall", overall, TM_STATUS.get(overall), "Every endpoint fails its check." if overall == "Degraded" else "")],
            "sections": [section("tm-endpoints", "Endpoints", ["Endpoint", "Target", "Enabled", "Health check"], endpoints)],
            "hosts": [(fqdn, None, monitor.get("port"))]}


VIEWS = {
    "microsoft.network/virtualnetworks": _vnet,
    "microsoft.network/networksecuritygroups": _nsg,
    "microsoft.network/routetables": _route_table,
    "microsoft.network/privatednszones": _dns_zone,
    "microsoft.network/loadbalancers": _load_balancer,
    "microsoft.network/publicipaddresses": _public_ip,
    "microsoft.network/natgateways": _nat_gateway,
    "microsoft.network/azurefirewalls": _firewall,
    "microsoft.network/virtualnetworkgateways": _gateway,
    "microsoft.network/connections": _connection,
    "microsoft.network/trafficmanagerprofiles": _traffic_manager,
}
