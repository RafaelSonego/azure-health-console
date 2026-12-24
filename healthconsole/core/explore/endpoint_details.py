"""A private endpoint's Details: its connection to the resource it reaches (pending, refused or disconnected, and
whether that resource still exists), the private addresses it answers on and how its names reach DNS. No zone group
is said without colour: many companies register these names in their own DNS."""
from .. import ids, taxonomy
from ..arm import kql_list
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, fact

STATES = {"Approved": HEALTHY, "Pending": WARNING, "Rejected": CRITICAL, "Disconnected": CRITICAL}
MEANS = {"Pending": "waiting for the resource's owner to approve it: nothing goes through yet",
         "Rejected": "the resource's owner refused it: nothing goes through",
         "Disconnected": "the resource removed it: nothing goes through"}


def sections(client, row, tolerant):
    """Connection, Addresses, DNS: one Resource Graph query for the targets, one GET for the zone groups."""
    p = row.get("properties") or {}
    links = (p.get("privateLinkServiceConnections") or []) + (p.get("manualPrivateLinkServiceConnections") or [])
    wanted = [ids.normalise((link.get("properties") or {}).get("privateLinkServiceId") or "") for link in links]
    reads = Reads(client, row, tolerant)
    targets, groups = Reads.all(
        lambda: reads.query(f"Resources | where tolower(id) in ({kql_list([w for w in wanted if w])})"
                            " | project id = tolower(id), name, type = tolower(type), kind") if any(wanted) else [],
        lambda: reads.get(f"{row['id']}/privateDnsZoneGroups", unreadable={"value": None}).get("value"))
    return [_connection(row, links, targets), _addresses(p), _dns(groups, p)]


def _connection(row, links, targets):
    p = row.get("properties") or {}
    found = {t["id"]: t for t in targets or []}
    facts = []
    if p.get("provisioningState") == "Failed":
        facts.append(fact("Provisioning", "Failed: Azure couldn't finish creating or changing it", CRITICAL))
    for link in links:
        lp = link.get("properties") or {}
        state = (lp.get("privateLinkServiceConnectionState") or {}).get("status") or "unknown"
        why = (lp.get("privateLinkServiceConnectionState") or {}).get("description")
        target_id = ids.normalise(lp.get("privateLinkServiceId") or "")
        target = found.get(target_id)
        words = state + (f": {MEANS[state]}" if state in MEANS else "") + (f" ({why})" if why and state != "Approved" else "")
        facts.append(fact("Connection", words, STATES.get(state, WARNING)))
        if target:
            facts.append({**fact("Reaches", target["name"]), "kind": taxonomy.display_name(target["type"], target.get("kind"))})
        elif targets is None:
            facts.append(fact("Reaches", ids.name_of(target_id) or target_id))
        else:
            gone = state != "Approved"
            facts.append(fact("Reaches", f"{ids.name_of(target_id) or target_id}: not found. " + (
                "It was deleted, so this endpoint is left over" if gone else "It is in a subscription you can't read"),
                CRITICAL if gone else None))
        facts.append(fact("Part", ", ".join(lp.get("groupIds") or []) or None))
    return {"title": "Connection", "facts": facts or [fact("Connection", "none")], "note": (
        "From Azure: the endpoint's link to the resource it reaches. Yellow while waiting for approval; red when "
        "refused, disconnected or failed, or when the resource it reaches no longer exists.")}


def _addresses(p):
    facts = []
    for config in p.get("customDnsConfigs") or []:
        facts.append(fact(config.get("fqdn") or "name", ", ".join(config.get("ipAddresses") or []) or None))
    for config in p.get("ipConfigurations") or []:
        cp = config.get("properties") or {}
        facts.append(fact(f"Fixed address ({cp.get('memberName') or cp.get('groupId') or config.get('name')})",
                          cp.get("privateIPAddress")))
    subnet = (p.get("subnet") or {}).get("id") or ""
    parts = subnet.split("/")
    if subnet:
        facts.append(fact("Subnet", f"{parts[-1]} in VNet {parts[-3]}" if len(parts) > 3 else subnet))
    for nic in p.get("networkInterfaces") or []:
        facts.append(fact("Network interface", ids.name_of(nic.get("id"))))
    if p.get("customNetworkInterfaceName"):
        facts.append(fact("Interface name set to", p["customNetworkInterfaceName"]))
    return {"title": "Addresses", "facts": facts or [fact("Addresses", "none reported")], "note": (
        "From Azure: each name the resource answers on through this endpoint and its private address in the VNet.")}


def _dns(groups, p):
    if groups is None:
        return {"title": "DNS", "facts": [fact("Zone group", "not readable")]}
    facts = []
    for group in groups:
        for config in (group.get("properties") or {}).get("privateDnsZoneConfigs") or []:
            cp = config.get("properties") or {}
            records = [f"{r.get('fqdn')} → {', '.join(r.get('ipAddresses') or [])}" for r in cp.get("recordSets") or []]
            facts.append(fact(ids.name_of(cp.get("privateDnsZoneId")) or config.get("name"),
                              "; ".join(records) or "no record yet"))
    if not facts:
        named = len(p.get("customDnsConfigs") or [])
        facts.append(fact("Zone group", "none: Azure doesn't add its names to a private DNS zone. They are registered "
                                        "in your own DNS or by hand" + (f" ({named} names above)" if named else "")))
    return {"title": "DNS", "facts": facts, "note": (
        "From Azure: the private DNS zones that hold this endpoint's names, so they resolve to its private address. "
        "Without a zone group a company's own DNS must hold them, which this console can't see.")}
