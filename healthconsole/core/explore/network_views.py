"""The Network tab's own part for what sits in a virtual network (scale sets, AKS, App Service, API Management, Container
Apps, App Gateway, flexible database servers, SQL Managed Instance): the settings on the resource that decide how its
traffic flows, red where two of them must agree and don't. Each returns {facts, sections, hosts, zone_ids}; `reach` is
what network_path already read around it: {"rows": {ID: row}, "subnets": [network_reads.subnet]}."""
from urllib.parse import urlsplit

from .. import ids
from ..arm import kql_list
from ..model import CRITICAL, HEALTHY, WARNING
from .network_egress import APP_SERVICE, NOTE, default_route, egress, routes_all, rows_by_way
from .network_reads import HOSTNAME, ZONE_TYPE, fact, ip_key, line, pools, props, read, ref, section

VMSS_NIC_API = "2018-10-01"
OUTBOUND = {"loadBalancer": "Through the cluster's load balancer", "managedNATGateway": "Through a NAT gateway AKS manages",
            "userAssignedNATGateway": "Through the NAT gateway on the node subnet",
            "userDefinedRouting": "Through the node subnet's route table (usually to a firewall)",
            "none": "Nothing set up by AKS: your own routing"}
APIM_MODES = {"None": "Not in a virtual network", "External": "In a virtual network; the gateway answers from the internet",
              "Internal": "In a virtual network; the gateway answers only from inside"}
SITE_TYPE, PLAN_TYPE = "microsoft.web/sites", "microsoft.web/serverfarms"
INTERNET_TRAFFIC = "Outbound internet traffic"  # the portal's name for route-all, on the app's VNet integration
DB_PORTS = {"microsoft.dbforpostgresql/flexibleservers": 5432, "microsoft.dbformysql/flexibleservers": 3306}


def _name(reach, resource_id):
    return (reach["rows"].get(resource_id) or {}).get("name") or ids.name_of(resource_id)


def _default_route(reach, subnet):
    return default_route(reach["rows"].get(subnet["route_table"]))


# ----------------------------------------------------------------- scale sets

def _scale_set(client, target, reach, errors):
    profile = (props(target).get("virtualMachineProfile") or {}).get("networkProfile") or {}
    out = []
    for config in profile.get("networkInterfaceConfigurations") or []:
        cp = config.get("properties") or {}
        for ipc in cp.get("ipConfigurations") or []:
            ip = ipc.get("properties") or {}
            out.append(line(config.get("name"), ids.name_of(ref(ip.get("subnet"))),
                            _name(reach, ref(cp.get("networkSecurityGroup"))) if cp.get("networkSecurityGroup") else "none",
                            "on" if cp.get("enableAcceleratedNetworking") else "off",
                            "yes" if ip.get("publicIPAddressConfiguration") else "no", pools(ip) or "none"))
    instances = _instance_ips(client, target, errors)
    return {"sections": [section("vmss-nics", "Network settings every instance gets",
                                 ["Interface", "Subnet", "NSG on the interface", "Accelerated networking", "Public IP each",
                                  "Load balancer or gateway pools"], out), instances],
            "ips": [r["cells"][1] for r in instances["rows"]]}


def _instance_ips(client, target, errors):
    title, columns = "Each instance's address", ["Instance", "Private IP"]
    if (props(target).get("orchestrationMode") or "Uniform") != "Uniform":
        return section("vmss-ips", title, columns, [], "Flexible scale set: each instance is a VM with its own Network tab.")
    nics, more = read(errors, "instance addresses", lambda: client.get_pages(
        f"{target['id']}/networkInterfaces", VMSS_NIC_API, max_pages=2), ([], False))
    found = sorted(((ids.name_of(ref(props(n).get("virtualMachine"))), (c.get("properties") or {}).get("privateIPAddress"))
                    for n in nics for c in props(n).get("ipConfigurations") or []),
                   key=lambda pair: (len(pair[0]), pair[0]))
    return section("vmss-ips", title, columns, [line(*pair) for pair in found],
                   "The first instances only; the scale set has more." if more else "")


# ----------------------------------------------------------------- AKS

def _cluster(client, target, reach, errors):
    p = props(target)
    net, api = p.get("networkProfile") or {}, p.get("apiServerAccessProfile") or {}
    outbound, ranges = net.get("outboundType") or "loadBalancer", api.get("authorizedIPRanges") or []
    access = ("Private: only from networks that resolve its private DNS zone" if api.get("enablePrivateCluster")
              else f"Public, allowed only from {', '.join(ranges)}" if ranges else "Public, from any address")
    pools_ = p.get("agentPoolProfiles") or []
    node_subnets = {(x.get("vnetSubnetID") or "").lower() for x in pools_} - {""}
    facts = [fact("Network plugin", " ".join(x for x in (net.get("networkPlugin"), net.get("networkPluginMode")) if x)),
             fact("Network policy", net.get("networkPolicy") or "none"),
             fact("Outbound traffic", OUTBOUND.get(outbound, outbound)),
             fact("Pod addresses", net.get("podCidr") or ("from the node subnet" if net.get("networkPlugin") == "azure"
                                                          and not net.get("networkPluginMode") else "–")),
             fact("Service addresses", net.get("serviceCidr")), fact("Cluster DNS address", net.get("dnsServiceIP")),
             fact("API server access", access), fact("API server name", p.get("privateFQDN") or p.get("fqdn"))]
    facts += _outbound_checks(outbound, [s for s in reach["subnets"] if s["id"] in node_subnets], reach)
    rows = [line(x.get("name"), ids.name_of(x.get("vnetSubnetID")) or "AKS-managed network",
                 ids.name_of(x.get("podSubnetID")) or "–", x.get("maxPods"), x.get("count")) for x in pools_]
    return {"facts": facts, "hosts": [(p.get("privateFQDN") or p.get("fqdn"), None, 443)],
            "sections": [section("aks-pools", "Node pools", ["Pool", "Node subnet", "Pod subnet", "Max pods per node",
                                                             "Nodes"], rows)]}


def _outbound_checks(outbound, subnets, reach):
    """Outbound type and the node subnet must agree, or nodes lose the internet and Azure's API."""
    out = []
    for s in subnets:
        default = _default_route(reach, s)
        if outbound == "userDefinedRouting" and not default:
            out.append(fact(f"Default route · {s['name']}", "none", CRITICAL, "Outbound is set to the route table, but it "
                            "has no 0.0.0.0/0 route: nodes can't reach the internet or Azure."))
        elif outbound in ("loadBalancer", "managedNATGateway") and (default or {}).get("nextHopType") == "VirtualAppliance":
            out.append(fact(f"Default route · {s['name']}", f"0.0.0.0/0 → {default.get('nextHopIpAddress')}", WARNING,
                            "Internet traffic goes to an appliance, but outbound is set to the load balancer: replies "
                            "come back another way and connections drop."))
        elif outbound == "userAssignedNATGateway" and not s["nat_gateway"]:
            out.append(fact(f"NAT gateway · {s['name']}", "none", CRITICAL,
                            "Outbound is set to a NAT gateway, but the node subnet has none."))
    return out


# ----------------------------------------------------------------- app platforms

def _web(client, target, reach, errors):
    subnet, all_traffic = _app_outbound(target, reach)
    facts = [fact("Outbound through a virtual network", subnet or "No: calls go out from App Service's shared addresses")]
    if all_traffic:
        facts.append(fact(INTERNET_TRAFFIC, *all_traffic, setting=True))
    where, addresses, status, note, doubt = egress(client, [target], reach, errors)[target["id"]]
    facts += [fact("Internet calls come from", where, status, note or NOTE.replace("each app's", "its"), setting=doubt),
              fact("Its public addresses", addresses or "not found", note="Partners allowlist these for it.")]
    return {"facts": facts, "hosts": [(props(target).get("defaultHostName"), None, 443)]}


def _app_outbound(app, reach):
    """(its integration subnet's name or "", (all-traffic value, status, note) or None): whether internet calls skip the
    subnet's 0.0.0.0/0 route, and the firewall behind it."""
    subnet_id = (props(app).get("virtualNetworkSubnetId") or "").lower()
    if not subnet_id:
        return "", None
    route_all = routes_all(app)
    subnet = next((s for s in reach["subnets"] if s["id"] == subnet_id), None)
    skipped = not route_all and subnet is not None and _default_route(reach, subnet) is not None
    off = ("Only private and service endpoint traffic goes through the network: internet calls leave from App "
           "Service's addresses.")
    skip = " They skip the subnet's 0.0.0.0/0 route (and the firewall behind it): turn on Outbound internet traffic."
    note = ("" if route_all else off) + (skip if skipped else "")
    return ids.name_of(subnet_id), ("on" if route_all else "off", WARNING if skipped else None, note)


def _shared_note(shared, total):
    """What the plan's own outbound addresses are for, given how many of its apps really call out from them."""
    if not total:
        return ""
    if not shared:
        return ("No app on it calls the internet from these: every app's calls leave another way (below). An app uses "
                "them again if it stops sending all its traffic through the network.")
    if shared < total:
        return (f"{shared} of {total} apps call the internet from these: partners allowlist them for those apps. The "
                "others' calls leave another way (below).")
    return "Every app on it calls the internet from these: partners allowlist them."


def _possible_note(possible, shared):
    if not possible:
        return ""
    if not shared:
        return ("Not used now: like the outbound addresses above, they matter only for an app that stops sending all its "
                "traffic through the network.")
    return "After a scale up or down, apps can call out from these too: allowlist them as well."


def plan_apps(client, target, errors):
    """The apps on an App Service plan: where its traffic goes is theirs (network_path walks from their subnets)."""
    return read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where type =~ '{SITE_TYPE}' | where tolower(tostring(properties.serverFarmId)) in"
        f" ({kql_list([target['id'].lower()])}) | project id, name, kind, type=tolower(type), properties"), [])


def _plan(client, target, reach, errors):
    """An App Service plan's outbound: the addresses its apps share, where each app's internet calls really leave, the
    subnets they integrate with, and each app."""
    apps = sorted(reach["seeds"], key=lambda a: a["name"].lower())
    split = lambda app, key: {ip.strip() for ip in (props(app).get(key) or "").split(",") if ip.strip()}  # noqa: E731
    now = sorted(set().union(*(split(a, "outboundIpAddresses") for a in apps)), key=ip_key)
    possible = sorted(set().union(*(split(a, "possibleOutboundIpAddresses") for a in apps)) - set(now), key=ip_key)
    subnets = sorted({ids.name_of(props(a).get("virtualNetworkSubnetId")) for a in apps} - {""})
    answers = egress(client, apps, reach, errors)
    shared = sum(e[0] == APP_SERVICE for e in answers.values())
    table, same = _apps_table(apps, reach, answers)
    every = "Outbound through" in same and bool(subnets)
    facts = [fact("Apps on it", len(apps)),
             fact("Outbound addresses", now or "–", note=_shared_note(shared, len(apps))),
             fact("More addresses it can move to", possible or "none", note=_possible_note(possible, shared)),
             fact("Virtual network integration", subnets or "No app uses one",
                  note=("Every app on the plan uses it. " if every else "") + "Each plan instance takes one address in "
                  "the subnet." if subnets else "")]
    if INTERNET_TRAFFIC in same and every:
        facts.append(fact(f"Every app's {INTERNET_TRAFFIC.lower()}", *same[INTERNET_TRAFFIC], setting=True))
    return {"facts": facts, "sections": [
        section("plan-egress", "Where its apps' internet calls come from", ["Leaves through", "Public addresses", "Apps"],
                rows_by_way(apps, answers), NOTE if apps else "No app runs on this plan."),
        table]}


def _apps_table(apps, reach, answers):
    """The apps table without the outbound columns every app has the same value in (said once instead: the subnet and
    all-outbound above it, the way out in the summary), and {column: (value, status, note)} for those."""
    outbound = {a["id"]: _app_outbound(a, reach) for a in apps}
    cells = {a["id"]: {"Outbound through": (outbound[a["id"]][0] or APP_SERVICE, None, ""),
                       INTERNET_TRAFFIC: outbound[a["id"]][1] or ("–", None, ""),
                       "Internet calls come from": (answers[a["id"]][0], None, "")} for a in apps}
    columns = ["Outbound through", INTERNET_TRAFFIC, "Internet calls come from"]
    same = {c: cells[apps[0]["id"]][c] for c in columns if len(apps) > 1 and len({cells[a["id"]][c] for a in apps}) == 1}
    kept = [c for c in columns if c not in same]
    rows_ = []
    for app in apps:
        flag = cells[app["id"]][INTERNET_TRAFFIC] if INTERNET_TRAFFIC in kept else ("", None, "")
        access = (props(app).get("publicNetworkAccess") or "Enabled").lower()
        rows_.append({**line(app["name"], *(cells[app["id"]][c][0] for c in kept), "off" if access == "disabled" else "on",
                             len(props(app).get("privateEndpointConnections") or []), status=flag[1], note=flag[2],
                             setting=True),
                      "open": {"id": app["id"], "tab": "network"}})
    return section("plan-apps", "Apps on this plan", ["App", *kept, "Public access", "Private endpoints"], rows_,
                   "" if apps else "No app runs on this plan."), same


def _apim(client, target, reach, errors):
    p = props(target)
    mode, private, public = p.get("virtualNetworkType") or "None", p.get("privateIPAddresses") or [], p.get("publicIPAddresses") or []
    host = urlsplit(p.get("gatewayUrl") or "").hostname
    expect = next(iter(private if mode == "Internal" else public), None)
    return {"facts": [fact("Network mode", APIM_MODES.get(mode, mode)), fact("Private addresses", private or "none"),
                      fact("Public addresses", public or "none")],
            "hosts": [(host, expect, 443)]}


def _container_env(client, target, reach, errors):
    p = props(target)
    internal, domain = bool((p.get("vnetConfiguration") or {}).get("internal")), p.get("defaultDomain") or ""
    facts = [fact("Apps answer", "only inside the network" if internal else "from the internet"),
             fact("Address", p.get("staticIp")), fact("Default domain", domain)]
    zone_ids = set()
    if internal and HOSTNAME.fullmatch(domain):
        found = read(errors, "Resource Graph", lambda: client.query(
            f"Resources | where type =~ '{ZONE_TYPE}' | where name =~ '{domain}' | project id"), [])
        zone_ids = {r["id"].lower() for r in found}
        if not zone_ids:
            facts.append(fact("Private DNS zone for the domain", "none", WARNING, "Apps' names resolve only if your own "
                              "DNS answers the environment's address for them.", setting=True))
    return {"facts": facts, "zone_ids": zone_ids, "hosts": [(p.get("staticIp"), p.get("staticIp"), 443)]}


def _app_gateway(client, target, reach, errors):
    p, state = props(target), props(target).get("operationalState") or ""
    fronts = {(f.get("id") or "").lower(): (props(f).get("privateIPAddress")
                                            or props(reach["rows"].get(ref(props(f).get("publicIPAddress")))).get("ipAddress") or "")
              for f in p.get("frontendIPConfigurations") or []}
    ports = {(x.get("id") or "").lower(): props(x).get("port") for x in p.get("frontendPorts") or []}
    listeners, hosts = [], []
    for item in p.get("httpListeners") or []:
        lp = props(item)
        ip, port = fronts.get(ref(lp.get("frontendIPConfiguration")), ""), ports.get(ref(lp.get("frontendPort")))
        names = lp.get("hostNames") or ([lp["hostName"]] if lp.get("hostName") else [])
        listeners.append(line(item.get("name"), f"{ip}:{port}", lp.get("protocol"), ", ".join(names) or "any"))
        hosts += [(n, ip, port) for n in names] + [(ip, ip, port)]
    backends = [line(b.get("name"), ", ".join(a.get("ipAddress") or a.get("fqdn") or "" for a in props(b).get("backendAddresses") or [])
                     or f"{len(props(b).get('backendIPConfigurations') or [])} instance(s)") for b in p.get("backendAddressPools") or []]
    waf = (p.get("webApplicationFirewallConfiguration") or {}).get("firewallMode") or ("policy" if p.get("firewallPolicy") else "off")
    return {"facts": [fact("Tier", (p.get("sku") or {}).get("tier")),
                      fact("State", state, HEALTHY if state == "Running" else CRITICAL if state else None,
                           "" if state in ("", "Running") else "Stopped: it answers nothing."),
                      fact("Web application firewall", waf)],
            "sections": [section("agw-listeners", "Listeners", ["Listener", "Frontend", "Protocol", "Host names"], listeners),
                         section("agw-backends", "Backend pools", ["Pool", "Members"], backends,
                                 "Backend health is a POST Reader can't make: Details shows each pool's healthy and "
                                 "unhealthy hosts from Azure Monitor instead.")],
            "hosts": hosts}


def _flexible(client, target, reach, errors):
    p = props(target)
    net = p.get("network") or {}
    delegated = net.get("delegatedSubnetResourceId")
    zone = net.get("privateDnsZoneArmResourceId") or net.get("privateDnsZoneResourceId")
    return {"facts": [fact("Network", f"Private, in subnet {ids.name_of(delegated)}" if delegated
                           else f"Public network access {net.get('publicNetworkAccess') or p.get('publicNetworkAccess') or '–'}"),
                      fact("Private DNS zone", ids.name_of(zone) or "none")],
            "hosts": [(p.get("fullyQualifiedDomainName"), None, DB_PORTS[target["type"]])]}


def _managed_instance(client, target, reach, errors):
    p = props(target)
    fqdn, public = p.get("fullyQualifiedDomainName") or "", bool(p.get("publicDataEndpointEnabled"))
    first, _, rest = fqdn.partition(".")
    return {"facts": [fact("Subnet", ids.name_of(p.get("subnetId"))),
                      fact("Public data endpoint", "on, port 3342" if public else "off")],
            "hosts": [(fqdn, None, 1433)] + ([(f"{first}.public.{rest}", None, 3342)] if public and rest else [])}


# Types whose traffic goes where other resources' settings send it: {type: reader of those resources}.
SEEDS = {PLAN_TYPE: plan_apps}

DESCRIBE = {
    "microsoft.compute/virtualmachinescalesets": _scale_set,
    "microsoft.containerservice/managedclusters": _cluster,
    "microsoft.web/sites": _web,
    "microsoft.web/serverfarms": _plan,
    "microsoft.apimanagement/service": _apim,
    "microsoft.app/managedenvironments": _container_env,
    "microsoft.network/applicationgateways": _app_gateway,
    "microsoft.dbforpostgresql/flexibleservers": _flexible,
    "microsoft.dbformysql/flexibleservers": _flexible,
    "microsoft.sql/managedinstances": _managed_instance,
}
