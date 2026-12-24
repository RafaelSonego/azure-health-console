"""A resource's Network tab, for an incident: how traffic reaches it and leaves it. What sits in a network gets the
network around it (interfaces, load balancers, private endpoints with the DNS they need, subnets with NSG, routes,
peerings and how full they are) plus its own settings (network_views); a network resource gets what it does
(network_resources). Then its firewall, changes anywhere on that path, and copy-ready checks. Reads only."""
from .. import exposure, ids, taxonomy
from ..arm import gone, kql_list, unreadable
from ..model import CRITICAL, HEALTHY, INFO, WARNING
from . import activity, network_edge, network_ports, network_resources, network_services, network_views
from . import network_reads as nr
from .network_reads import HOSTNAME, LB_TYPE, NIC_TYPE, ZONE_TYPE, fact, props, read, ref, rows
from .network_views import SEEDS

VIEWS = {**network_resources.VIEWS, **network_edge.VIEWS, **network_services.VIEWS}
DESCRIBE = {**network_views.DESCRIBE, **network_services.DESCRIBE}

PE_TYPE = exposure.PE_TYPE
NSG_TYPE = "microsoft.network/networksecuritygroups"
ZONE_GROUP_API, DNS_API = "2023-09-01", "2020-06-01"
# The port each private link sub-resource listens on; anything else is HTTPS.
PORTS = {"sqlserver": 1433, "rediscache": 6380, "redisenterprise": 10000, "postgresqlserver": 5432, "mysqlserver": 3306,
         "mongodb": 10255, "cassandra": 10350, "namespace": 5671}
CONNECTION_STATUS = {"approved": HEALTHY, "pending": WARNING}
HOPS = 3  # resource → network interface → virtual network → its subnet's NSG and route table
EXPAND = {NIC_TYPE, PE_TYPE}  # what leads further; a VNet or NSG would pull in everything on it
EMPTY = {"facts": [], "sections": [], "endpoints": [], "zones": [], "subnets": [], "firewall": None, "changes": [],
         "commands": []}


def _rule_endpoint(p):
    """A data collection rule's traffic goes to its endpoint, else to the workspace it sends to."""
    workspaces = ((p.get("destinations") or {}).get("logAnalytics") or [{}])
    return p.get("dataCollectionEndpointId") or workspaces[0].get("workspaceResourceId")


# Types reached through another resource that has the network settings: {type: its ID from the row's properties}.
VIA = {"microsoft.sqlvirtualmachine/sqlvirtualmachines": lambda p: p.get("virtualMachineResourceId"),
       "microsoft.insights/datacollectionrules": _rule_endpoint}


def shows_network(row):
    """The page's Network tab: a network resource, one with private endpoints or a firewall, one whose settings
    name a subnet, network interface or other network resource, or one reached through another (a database)."""
    return _own_network(row) or bool(_reached_through(row))


def _reached_through(row):
    """The resource whose network settings apply to this one: what VIA names, or a child's parent ("" for none)."""
    kind = (row.get("type") or "").lower()
    if kind in VIA:
        return ids.normalise(VIA[kind](props(row)) or "")
    nested = kind.count("/") > 1 and not kind.startswith("microsoft.network/") and ids.parent_of(row.get("id") or "")
    return ids.top_level(row["id"]) if nested else ""


def _own_network(row):
    kind = (row.get("type") or "").lower()
    return (kind in VIEWS or kind in DESCRIBE or kind == PE_TYPE or exposure.has_network_settings(row)
            or any(nr.network_refs(row)))


def network_path(client, resource_id, hours=24, limits=(80, 90), port_settings=None):
    """`port_settings`: what names and judges NSG ports (network_ports.annotate)."""
    errors = []
    target = _target(client, resource_id, errors)
    if target is None:
        return {**EMPTY, "errors": errors or [unreadable(client, resource_id)]}
    other = "" if _own_network(target) else _reached_through(target)
    if other:
        return _through(client, other, hours, limits, port_settings, errors)
    if target["type"] in VIEWS:
        part = VIEWS[target["type"]](client, target, errors, limits)
        zone_ids = part.get("zone_ids") or set()
        out = {**EMPTY, "facts": part.get("facts", []), "sections": part.get("sections", []),
               "zones": nr.zones(client, zone_ids, [], errors),
               "changes": _changes(client, [target["id"], *zone_ids, *(part.get("path_ids") or [])], hours, errors),
               "commands": _commands(part.get("hosts", [])), "errors": errors}
        nsgs = {target["id"].lower(): target} if target["type"] == NSG_TYPE else {}
    else:
        out = _in_network(client, target, hours, limits, errors)
        nsgs = out.pop("nsgs")
    network_ports.annotate(client, out, nsgs, port_settings or {}, errors)
    return out


def _through(client, parent_id, hours, limits, port_settings, errors):
    """What has no network settings of its own (a SQL database, a SQL VM) is reached through another resource (its
    server, its VM): that one's tab, said so first."""
    parent = _target(client, parent_id, errors)
    name = (parent or {}).get("name") or ids.name_of(parent_id)
    if parent is None or not _own_network(parent):
        return {**EMPTY, "facts": [fact("Reached through", name, note="It has no network settings of its own, and "
                                        "neither does it: nothing here decides who can reach it.")], "errors": errors}
    out = network_path(client, parent_id, hours, limits, port_settings)
    kind = taxonomy.display_name(parent["type"], parent.get("kind"))
    out["facts"].insert(0, fact("Reached through", f"its {kind} {name}", note="It has no network settings of its "
                                "own: everything below is its parent's, and applies to it."))
    out["errors"] = errors + out["errors"]
    return out


def _in_network(client, target, hours, limits, errors):
    seeds = SEEDS[target["type"]](client, target, errors) if target["type"] in SEEDS else []
    reach = {**_reach(client, target, errors, limits, seeds), "seeds": seeds}
    found = reach["rows"]
    reach["held"] = nr.holders(client, nr.next_hops(*(found.get(s["route_table"]) for s in reach["subnets"])), errors)
    part = DESCRIBE[target["type"]](client, target, reach, errors) if target["type"] in DESCRIBE else {}
    endpoints = {target["id"].lower(): target} if target["type"] == PE_TYPE else {
        k: r for k, r in found.items() if r["type"] == PE_TYPE}
    groups = _zone_groups(client, endpoints, errors)
    records = _records(client, groups, errors)
    zone_ids = {c["zone"].lower() for configs in groups.values() for c in configs} | reach["zone_ids"] | (
        part.get("zone_ids") or set())
    owners = nr.owner_names(reach["held"])
    sections, hosts = _around(client, target, reach, errors, part.get("ips", []))
    pe_hosts = [(fqdn, ip, _port(pe)) for pe in endpoints.values() for fqdn, ip in _addresses(props(pe), found)]
    return {
        "facts": part.get("facts", []), "sections": part.get("sections", []) + sections,
        "endpoints": [_endpoint(pe, found, groups.get(key, []), records, client) for key, pe in sorted(endpoints.items())],
        "zones": nr.zones(client, zone_ids, {s["vnet"] for s in reach["subnets"]}, errors),
        "subnets": [nr.subnet_out(s, found, owners) for s in reach["subnets"]],
        "firewall": _firewall(client, target, errors) if exposure.has_network_settings(target) else None,
        "changes": _changes(client, [target["id"], *(s["id"] for s in seeds), *found, *zone_ids], hours, errors),
        "commands": _commands(pe_hosts + part.get("hosts", []) + hosts),
        "errors": errors, "nsgs": {k: r for k, r in found.items() if r["type"] == NSG_TYPE},
    }


def _target(client, resource_id, errors):
    found = read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where tolower(id) in ({kql_list([resource_id.lower()])})"
        f" | project id, name, type=tolower(type), sku, properties, {exposure.COLUMNS}"), [])
    return found[0] if found else None


def _reach(client, target, errors, limits, seeds=()):
    """The network around a resource, read a hop at a time (one query each): interfaces, private endpoints, load
    balancers and public IPs it names, the VNets its subnets are in, and those subnets' NSG, route table and NAT.
    `seeds`: resources whose subnets carry its traffic too (an App Service plan's apps)."""
    allowed = {ids.normalise(r["value"]) for r in exposure.rule_list(target) if "/subnets/" in (r["value"] or "").lower()}
    subnet_ids, tops = nr.network_refs(target)
    subnet_ids |= {s for seed in seeds for s in nr.network_refs(seed)[0]}
    subnet_ids -= allowed  # a firewall rule naming a subnet lets it in; the resource doesn't sit there
    frontier = {ids.top_level(s) for s in subnet_ids} | (tops - {ids.top_level(a) for a in allowed})
    found, seen, subnets = {}, set(), []
    for _ in range(HOPS):
        frontier -= seen
        seen |= frontier
        got = rows(client, {i for i in frontier if ids.resource_type_of(i) != ZONE_TYPE}, errors)
        found.update(got)
        frontier = set()
        for row in got.values():
            if row["type"] in EXPAND:
                more_subnets, more = nr.network_refs(row)
                subnet_ids |= more_subnets
                frontier |= more | {ids.top_level(s) for s in more_subnets}
            elif row["type"] == LB_TYPE:
                frontier |= {ref(props(f).get("publicIPAddress")) for f in props(row).get("frontendIPConfigurations") or []}
        subnets = [nr.subnet(found[ids.top_level(s)], s, limits) for s in sorted(subnet_ids) if ids.top_level(s) in found]
        frontier = (frontier | set(nr.attachments(subnets))) - {""}
    return {"rows": found, "subnets": subnets,
            "zone_ids": {i for i in seen | tops if ids.resource_type_of(i) == ZONE_TYPE}}


def _around(client, target, reach, errors, own_ips):
    """Network interfaces, an NSG on them, and load balancers they sit behind (their probes for this resource's own
    addresses): (sections, hosts)."""
    found = reach["rows"]
    nics = ([target] if target["type"] == NIC_TYPE else []) + [
        r for r in found.values() if r["type"] == NIC_TYPE and not props(r).get("privateEndpoint")]
    sections, hosts = [nr.interfaces_section(nics, found)] if nics else [], []
    own_ips = [*own_ips, *(ip for nic in nics for ip in nr.private_ips(props(nic)))]
    on_subnets = {s["nsg"] for s in reach["subnets"]}
    sections += [x for k, r in sorted(found.items()) if r["type"] == NSG_TYPE and k not in on_subnets
                 for x in nr.nsg_sections(r, " (on the network interface)")]
    for lb in (r for _, r in sorted(found.items()) if r["type"] == LB_TYPE):
        _, lb_sections, lb_hosts = nr.load_balancer(client, lb, found, errors, own_ips)
        sections += lb_sections
        hosts += lb_hosts
    return sections, hosts


def _zone_groups(client, endpoints, errors):
    """{endpoint ID: [{zone, records: [{name, fqdn, ips}]}]}: what each endpoint registered in private DNS zones."""
    def one(pe_id):
        groups = read(errors, "DNS zone groups",
                      lambda: client.get_paged(f"{endpoints[pe_id]['id']}/privateDnsZoneGroups", ZONE_GROUP_API), [])
        return pe_id, [{"zone": (c.get("properties") or {}).get("privateDnsZoneId") or "",
                        "records": [{"name": r.get("recordSetName"), "fqdn": r.get("fqdn"), "ips": r.get("ipAddresses") or []}
                                    for r in (c.get("properties") or {}).get("recordSets") or [] if r.get("recordType") == "A"]}
                       for g in groups for c in props(g).get("privateDnsZoneConfigs") or []]
    return dict(nr.each(endpoints, one))


def _records(client, groups, errors):
    """{(zone ID, record name): [IPs the zone answers with] or None when the record isn't there}."""
    wanted = sorted({(c["zone"].lower(), r["name"]) for configs in groups.values() for c in configs
                     for r in c["records"] if c["zone"] and r["name"]})

    def one(key):
        zone, name = key
        got = read(errors, "DNS records", lambda: client.get(f"{zone}/A/{name}", DNS_API, tolerate=(404,)), False)
        if got is False:
            return key, False
        return key, None if got is None else [a.get("ipv4Address") for a in props(got).get("aRecords") or []]
    return dict(nr.each(wanted, one))


def _endpoint(pe, found, configs, records, client=None):
    p = props(pe)
    connection = next(iter((p.get("privateLinkServiceConnections") or [])
                           + (p.get("manualPrivateLinkServiceConnections") or [])), {})
    cprops = connection.get("properties") or {}
    granted = cprops.get("privateLinkServiceConnectionState") or {}
    state = granted.get("status") or ""
    registered = {_public_name(r["fqdn"]): (c["zone"], r["name"]) for c in configs for r in c["records"]}
    return {
        "id": pe["id"], "name": pe["name"], "state": _state_words(state, granted, cprops, client),
        "state_status": CONNECTION_STATUS.get(state.lower(), CRITICAL if state else None),
        "group": ", ".join(cprops.get("groupIds") or []), "subnet": ref(p.get("subnet")),
        "names": [_name_row(fqdn, ip, registered, records) for fqdn, ip in _addresses(p, found)],
        "zones": sorted({ids.name_of(c["zone"]) for c in configs if c["zone"]}),
    }


def _state_words(state, granted, cprops, client):
    """A refused connection says why: the service was deleted (it answers 404), else its owner's note."""
    if not state or state.lower() in CONNECTION_STATUS:
        return state or "–"
    target = cprops.get("privateLinkServiceId") or ""
    if client is not None and target and gone(client, target):
        return f"{state}: the service it reached no longer exists"
    return f"{state}: {granted['description']}" if granted.get("description") else state


def _addresses(p, found):
    """(FQDN, private IP) pairs: from the endpoint's NIC (what it really has), else its customDnsConfigs."""
    pairs = []
    for nic in p.get("networkInterfaces") or []:
        for ipc in props(found.get(ref(nic), {})).get("ipConfigurations") or []:
            ip = (ipc.get("properties") or {}).get("privateIPAddress")
            link = (ipc.get("properties") or {}).get("privateLinkConnectionProperties") or {}
            pairs += [(fqdn, ip) for fqdn in link.get("fqdns") or []]
    return pairs or [(c.get("fqdn"), ip) for c in p.get("customDnsConfigs") or [] for ip in c.get("ipAddresses") or []]


def _port(pe):
    p = props(pe)
    groups = [g.lower() for c in (p.get("privateLinkServiceConnections") or []) + (p.get("manualPrivateLinkServiceConnections") or [])
              for g in (c.get("properties") or {}).get("groupIds") or []]
    return next((PORTS[g] for g in groups if g in PORTS), 443)


def _public_name(fqdn):
    """The name callers use: a zone group records shopst.privatelink.blob…, the endpoint's NIC says shopst.blob…."""
    return (fqdn or "").lower().rstrip(".").replace(".privatelink.", ".")


def _name_row(fqdn, ip, registered, records):
    """One name: the endpoint's IP next to the IP the private DNS zone answers with, red when they differ."""
    where = registered.get(_public_name(fqdn))
    row = {"fqdn": fqdn, "ip": ip, "zone": ids.name_of(where[0]) if where else "", "dns_ips": [], "status": None, "note": ""}
    if where is None:
        row.update(status=INFO, note=f"Not recorded in an Azure private DNS zone by this endpoint: fine when your own DNS "
                                     f"servers answer this name with {ip}; check there if callers can't connect.")
        return row
    answer = records.get((where[0].lower(), where[1]), False)
    if answer is False:
        row["note"] = "The zone's record couldn't be read (see the notes below)."
    elif answer is None:
        row.update(status=CRITICAL, note=f"The record is missing from {row['zone']}: the name won't resolve to the endpoint.")
    elif ip in answer:
        row.update(dns_ips=answer, status=HEALTHY)
    else:
        row.update(dns_ips=answer, status=CRITICAL,
                   note=f"The zone answers {', '.join(answer) or 'nothing'}, but the endpoint's IP is {ip}: callers reach the wrong address.")
    return row


def _firewall(client, target, errors):
    row = dict(target)
    for add, what in ((exposure.add_web_restrictions, "access restrictions"), (exposure.add_firewall_rules, "firewall rules")):
        _, error = read(errors, what, lambda add=add: add(client, [row]), (None, None))
        if error:
            errors.append(f"{what}: {error}")
    p = props(row)
    acl = p.get("networkAcls") or p.get("networkRuleSet") or row.get("ruleSet") or {}
    found = exposure.classify(row)
    return {"public_access": p.get("publicNetworkAccess") or "–",
            "default_action": acl.get("defaultAction") or "–",
            "bypass": acl.get("bypass") or "–",
            "summary": found["what"] if found else "Not reachable from the internet, as far as its settings say.",
            "level": found["level"] if found else None, "rules": exposure.rule_list(row)}


def _changes(client, path_ids, hours, errors):
    path_ids = [i for i in path_ids if i]
    names = {i.lower(): ids.name_of(i) for i in path_ids}
    found = read(errors, "changes", lambda: activity.changes(client, path_ids, hours), [])
    return [{**r, "on": names.get(r.get("target") or "", ids.name_of(r.get("target")))} for r in found]


def _commands(hosts):
    """Copy-ready checks from where the person sits, one block per address and port: each name it goes by should
    answer that address (nslookup), then one test that the port opens. A name a shell would read is never used."""
    blocks, seen = {}, set()
    for host, expect, port in hosts:
        port = int(port) if str(port or "").isdigit() else None
        if not HOSTNAME.fullmatch(host or "") or (host.lower(), port) in seen:
            continue
        seen.add((host.lower(), port))
        block = blocks.setdefault((expect or host.lower(), port), {"names": [], "expect": expect or "", "port": port,
                                                                   "connect": host})
        if not nr.is_ip(host):
            block["names"].append(host)
    out = []
    for b in blocks.values():
        unix, windows = [f"nslookup {n}" for n in b["names"]], [f"Resolve-DnsName {n}" for n in b["names"]]
        if b["port"]:
            unix.append(f"nc -vz {b['connect']} {b['port']}")
            windows.append(f"Test-NetConnection {b['connect']} -Port {b['port']}")
        out.append({"names": b["names"], "address": b["connect"] if not b["names"] else "", "expect": b["expect"],
                    "port": b["port"], "unix": unix, "windows": windows})
    return out
