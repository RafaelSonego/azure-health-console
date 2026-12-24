"""The Network tab for what isn't in a subnet but still decides who gets through: Log Analytics, Application Insights
and data collection endpoints (who may send and query, through which private link scope), an Azure Monitor private
link scope (what it covers), a Logic App (who may call it, the addresses it calls from), an application security
group and a network security perimeter (what they apply to). Reads only."""
import json
from urllib.parse import urlsplit

from .. import ids, taxonomy
from ..arm import kql_list
from ..model import CRITICAL, WARNING
from . import network_reads as nr
from .network_reads import fact, line, props, read, ref, rows, section

SCOPE_API, PERIMETER_API = "2021-07-01-preview", "2024-07-01"
AI_TYPE, DCE_TYPE = "microsoft.insights/components", "microsoft.insights/datacollectionendpoints"
DCR_TYPE, ASSOCIATION_TYPE = "microsoft.insights/datacollectionrules", "microsoft.insights/datacollectionruleassociations"
NIC_TYPE, NSG_TYPE = nr.NIC_TYPE, "microsoft.network/networksecuritygroups"
ACCESS = {"Enabled": "allowed", "Disabled": "off: only through a private link scope's private endpoint",
          "SecuredByPerimeter": "only as its network security perimeter allows"}
SCOPE_MODES = {"Open": "Open: networks using its endpoint still reach resources outside it",
               "PrivateOnly": "Private only: networks using its endpoint reach only what it covers"}
PERIMETER_MODES = {"Learning": "Learning: it logs what it would block and blocks nothing.",
                   "Audit": "Audit: it logs what it would block and blocks nothing."}


# ----------------------------------------------------------------- Azure Monitor

def _monitor(client, target, errors, limits):
    """Log Analytics, Application Insights, a data collection endpoint: public access, and the scopes it's in."""
    p, kind = props(target), target["type"]
    listed = p.get("privateLinkScopedResources") or p.get("PrivateLinkScopedResources") or []
    scope_ids = sorted({ids.top_level(r.get("resourceId") or r.get("ResourceId") or "") for r in listed} - {""})
    extra = []
    if kind == DCE_TYPE:
        senders, used_by = _senders(client, target, errors)
        facts = [_access("Public network access", (p.get("networkAcls") or {}).get("publicNetworkAccess"), scope_ids,
                         CRITICAL, f"Agents can't send through it{used_by}")]
        hosts = [(urlsplit((p.get(k) or {}).get("endpoint") or "").hostname, None, 443)
                 for k in ("logsIngestion", "configurationAccess", "metricsIngestion")]
        extra = [senders]
    else:
        app = kind == AI_TYPE
        facts = [_access("Sending data from public networks", p.get("publicNetworkAccessForIngestion"), scope_ids,
                         CRITICAL if app else WARNING, "Apps' telemetry is refused" if app else "Agents can't send it data"),
                 _access("Querying from public networks", p.get("publicNetworkAccessForQuery"), scope_ids, CRITICAL,
                         "Nobody can query it")]
        if app and p.get("WorkspaceResourceId"):
            facts.append(fact("Stores its data in", ids.name_of(p["WorkspaceResourceId"]),
                              note="Queries through the workspace follow the workspace's own settings."))
        hosts = []
    found = rows(client, scope_ids, errors)
    scopes = [{**line((found.get(s) or {}).get("name") or ids.name_of(s), *_modes(found.get(s)),
                      len(props(found.get(s)).get("privateEndpointConnections") or []) if s in found else "–"),
               "open": {"id": s, "tab": "network"}} for s in scope_ids]
    return {"facts": facts, "hosts": hosts, "path_ids": scope_ids,
            "sections": [section("monitor-scopes", "Private link scopes it's in",
                                 ["Scope", "Sending data through it", "Querying through it", "Private endpoints"],
                                 scopes, "" if scopes else "In no Azure Monitor private link scope."), *extra]}


def _senders(client, target, errors):
    """The data collection rules that send through an endpoint and the machines on each: (section, " (N rules and M
    machines depend on it)" or "")."""
    me = json.dumps(target["id"].lower())
    rules = read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where type =~ '{DCR_TYPE}' | where tolower(tostring(properties.dataCollectionEndpointId)) == {me}"
        " | project id, name, properties"), [])
    wanted = [r["id"].lower() for r in rules]
    links = read(errors, "Resource Graph", lambda: client.query(
        f"insightsresources | where type =~ '{ASSOCIATION_TYPE}'"
        " | extend rule = tolower(tostring(properties.dataCollectionRuleId)),"
        " endpoint = tolower(tostring(properties.dataCollectionEndpointId))"
        f" | where endpoint == {me}" + (f" or rule in ({kql_list(wanted)})" if wanted else "") +
        " | project machine = tostring(split(tolower(id), '/providers/microsoft.insights/')[0]), rule, endpoint"), [])
    on = lambda key, value: len({x["machine"] for x in links if x.get(key) == value})  # noqa: E731
    out = [line(r["name"], ", ".join(ids.name_of(d.get("workspaceResourceId")) for d in
                                     (props(r).get("destinations") or {}).get("logAnalytics") or []),
                on("rule", r["id"].lower()), link=r["id"]) for r in sorted(rules, key=lambda r: r["name"].lower())]
    machines = on("endpoint", target["id"].lower())
    used_by = f" ({len(rules)} rule(s) and {machines} machine(s) depend on it)" if rules or machines else ""
    return section("dce-senders", "What sends through it", ["Data collection rule", "Sends to", "Machines on the rule"],
                   out, f"{machines} machine(s) use it as their endpoint." if out or machines
                   else "No data collection rule names it."), used_by


def _access(label, value, scope_ids, status=None, broken=""):
    """Public access off with no scope to come in through: blocked for everyone (said when `broken` names who)."""
    if value != "Disabled":
        return fact(label, ACCESS.get(value, value))
    if scope_ids or not broken:
        return fact(label, ACCESS["Disabled"])
    return fact(label, "off", status, f"{broken}: public access is off and it's in no private link scope.")


def _modes(scope):
    modes = props(scope).get("accessModeSettings") or {}
    return (modes.get("ingestionAccessMode") or "–", modes.get("queryAccessMode") or "–") if scope else ("–", "–")


def _scope(client, target, reach, errors):
    """An Azure Monitor private link scope: its access modes and the workspaces and components it covers."""
    modes = props(target).get("accessModeSettings") or {}
    covered = read(errors, "scoped resources", lambda: client.get_paged(f"{target['id']}/scopedResources", SCOPE_API), [])
    out = []
    for item in covered:
        linked = ids.normalise(props(item).get("linkedResourceId"))
        out.append({**line(ids.name_of(linked), taxonomy.display_name(ids.resource_type_of(linked))),
                    "open": {"id": linked, "tab": "network"}})
    return {"facts": [fact("Sending data through it", SCOPE_MODES.get(modes.get("ingestionAccessMode"), modes.get("ingestionAccessMode"))),
                      fact("Querying through it", SCOPE_MODES.get(modes.get("queryAccessMode"), modes.get("queryAccessMode"))),
                      fact("Exceptions to its modes", len(modes.get("exclusions") or []))],
            "sections": [section("scope-covers", "What it covers", ["Resource", "Type"], out,
                                 "" if out else "It covers nothing: its private endpoint reaches no workspace or component.")]}


# ----------------------------------------------------------------- Logic Apps

def _logic_app(client, target, errors, limits):
    p = props(target)
    access, ends = p.get("accessControl") or {}, p.get("endpointsConfiguration") or {}
    addresses = lambda part, key: [a.get("address") for a in (ends.get(part) or {}).get(key) or [] if a.get("address")]  # noqa: E731
    rbac = "People still need Azure access to it as well."
    facts = [_callers("Who may call its triggers", access.get("triggers"), "only other Logic Apps",
                      "Each call still needs its signed URL or token."),
             _callers("Who may read run inputs and outputs", access.get("contents"), "nobody", rbac),
             _callers("Who may manage it through its endpoint", access.get("workflowManagement"), "nobody", rbac),
             fact("It calls out from", addresses("workflow", "outgoingIpAddresses") or "–",
                  note="Built-in HTTP actions come from these: partners allowlist them."),
             fact("Managed connectors call out from", addresses("connector", "outgoingIpAddresses") or "–",
                  note="Shared by every Logic App in the region."),
             fact("Integration service environment", ids.name_of(ref(p.get("integrationServiceEnvironment"))) or "none")]
    return {"facts": facts, "hosts": [(urlsplit(p.get("accessEndpoint") or "").hostname, None, 443)]}


def _callers(label, part, empty, note):
    """Allowed caller ranges: none set is any address (`note` says what still applies); an empty list is `empty`."""
    found = (part or {}).get("allowedCallerIpAddresses")
    if found is None:
        return fact(label, "any address", note=note)
    return fact(label, [a.get("addressRange") for a in found if a.get("addressRange")] or empty)


# ----------------------------------------------------------------- application security groups

def _asg(client, target, errors, limits):
    """Which network interfaces are in it, and the NSG rules that name it."""
    key = json.dumps(target["id"].lower())
    nics = read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where type =~ '{NIC_TYPE}' | where tolower(tostring(properties.ipConfigurations)) contains {key}"
        " | project id, name, type=tolower(type), properties"), [])
    nsgs = read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where type =~ '{NSG_TYPE}' | where tolower(tostring(properties.securityRules)) contains {key}"
        " | project id, name, properties"), [])
    me = target["id"].lower()
    members = [line(nr.holder_name(n), ", ".join(nr.private_ips(props(n))), ids.name_of(ref(
        (next(iter(props(n).get("ipConfigurations") or []), {}).get("properties") or {}).get("subnet"))), link=n["id"])
        for n in nics]
    rules = [line(nsg["name"], r.get("name"), props(r).get("direction"), props(r).get("access"), side,
                  ", ".join(props(r).get("destinationPortRanges") or [props(r).get("destinationPortRange") or "–"]),
                  link=nsg["id"])
             for nsg in nsgs for r in props(nsg).get("securityRules") or []
             for side in [_side(props(r), me)] if side]
    note = "" if members else "No network interface is in it: rules naming it match no address." if rules else ""
    return {"facts": [fact("Network interfaces in it", len(members), WARNING if rules and not members else None, note,
                           setting=True)],
            "path_ids": [n["id"] for n in nsgs],
            "sections": [section("asg-members", "Network interfaces in it", ["Interface", "Private IP", "Subnet"], members,
                                 "" if members else "None."),
                         section("asg-rules", "NSG rules that name it",
                                 ["NSG", "Rule", "Direction", "Access", "As", "Ports"], rules,
                                 "" if rules else "No NSG rule names it: being in it changes nothing.")]}


def _side(rule, asg_id):
    named = lambda key: asg_id in {ref(x) for x in rule.get(key) or []}  # noqa: E731
    sides = (("source", "sourceApplicationSecurityGroups"), ("destination", "destinationApplicationSecurityGroups"))
    return " and ".join(word for word, key in sides if named(key))


# ----------------------------------------------------------------- network security perimeters

def _perimeter(client, target, errors, limits):
    """Its resources (and whether each is enforced or only learning) and every profile's access rules."""
    pid = target["id"]
    profiles, associations = nr.each([f"{pid}/profiles", f"{pid}/resourceAssociations"], lambda path: read(
        errors, "perimeter", lambda: client.get_paged(path, PERIMETER_API), []))
    rules = nr.each(profiles, lambda prof: (prof, read(errors, "access rules", lambda: client.get_paged(
        f"{prof['id']}/accessRules", PERIMETER_API), [])))
    members = []
    for a in associations:
        p = props(a)
        resource, mode = ref(p.get("privateLinkResource")), p.get("accessMode") or ""
        broken = (p.get("hasProvisioningIssues") or "").lower() == "yes"
        members.append(line(ids.name_of(resource), taxonomy.display_name(ids.resource_type_of(resource)),
                            ids.name_of(ref(p.get("profile"))), mode,
                            status=CRITICAL if broken else WARNING if mode in PERIMETER_MODES else None,
                            note="Azure couldn't apply the perimeter to it." if broken else PERIMETER_MODES.get(mode, ""),
                            link=resource, setting=not broken))
    allowed = [line(prof.get("name"), r.get("name"), props(r).get("direction"), _allows(props(r)))
               for prof, found in rules for r in found]
    return {"facts": [fact("Resources in it", len(members)), fact("Profiles", [x.get("name") for x in profiles] or "none")],
            "path_ids": [ids.top_level(ref(props(a).get("privateLinkResource"))) for a in associations],
            "sections": [section("nsp-members", "Resources in it", ["Resource", "Type", "Profile", "Access mode"], members,
                                 "" if members else "No resource is in it."),
                         section("nsp-rules", "Access rules", ["Profile", "Rule", "Direction", "Allows"], allowed,
                                 "Its resources reach each other; anything else needs a rule here." if allowed
                                 else "No access rules: only its own resources reach each other.")]}


def _allows(p):
    parts = [*(p.get("addressPrefixes") or []), *(f"service tag {t}" for t in p.get("serviceTags") or []),
             *(f"subscription {ids.name_of(ref(s)) or ref(s)}" for s in p.get("subscriptions") or []),
             *(p.get("fullyQualifiedDomainNames") or []),
             *(f"perimeter {ids.name_of(ref(x))}" for x in p.get("networkSecurityPerimeters") or [])]
    return ", ".join(parts) or "nothing"


VIEWS = {
    "microsoft.operationalinsights/workspaces": _monitor,
    AI_TYPE: _monitor,
    DCE_TYPE: _monitor,
    "microsoft.logic/workflows": _logic_app,
    "microsoft.network/applicationsecuritygroups": _asg,
    "microsoft.network/networksecurityperimeters": _perimeter,
}
DESCRIBE = {"microsoft.insights/privatelinkscopes": _scope}
