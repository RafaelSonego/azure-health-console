"""A managed disk's Details for an incident: what it's attached to (or that nothing uses it while it's billed), an open
export link, how close it came to its limits in the last hour, its snapshots and how it's set up."""
from .. import ids
from ..arm import kql_string
from ..model import CRITICAL, HEALTHY, WARNING
from .backup_vault_details import REPLICATED, machine_words, vault_name
from .details_parts import Reads, age, ago, fact, moment
from .scale_rules import plural

DISK_WARN = 95  # % of its IOPS or bandwidth: at 100% Azure slows it down
MIB = 1024 ** 2
SHOWN = 20
ACCESS = {"AllowAll": "allowed, from any network", "AllowPrivate": "allowed only through its disk access (private link)",
          "DenyAll": "turned off"}
LINK_FROM = {"AllowAll": "the link works from any network", "AllowPrivate": "the link works only through its disk access"}
OPS = ("Composite Disk Read Operations/sec", "Composite Disk Write Operations/sec")
BYTES = ("Composite Disk Read Bytes/sec", "Composite Disk Write Bytes/sec")


def sections(client, row, tolerant):
    """Disk, Use in the last hour (when attached), Snapshots, How it's set up."""
    reads = Reads(client, row, tolerant)
    p = row.get("properties") or {}
    attached = p.get("diskState") in ("Attached", "ActiveSAS") and row.get("managedBy")
    lowered = kql_string(ids.normalise(row["id"]))
    *series, snapshots, replica = Reads.all(
        *[lambda n=n: reads.series(n, "Average", "PT5M", refused=None) for n in (OPS + BYTES if attached else ())],
        lambda: reads.query("Resources | where type =~ 'microsoft.compute/snapshots' | where "
                            f"tolower(tostring(properties.creationData.sourceResourceId)) == {lowered}"
                            " | project name, properties | order by tostring(properties.timeCreated) desc"),
        lambda: reads.query(f"recoveryservicesresources | where type =~ '{REPLICATED}'"
                            " | mv-expand d = properties.providerSpecificDetails.protectedManagedDisks"
                            f" | where tolower(tostring(d.recoveryReplicaDiskId)) == {lowered} | project id, properties")
        if p.get("diskState") == "ActiveSAS" else [])
    out = [_state(row, reads.now, (replica or [None])[0])]
    if attached:
        out.append(_use(p, series[:2], series[2:]))
    return out + [_snapshots(snapshots, reads.now), _setup(row)]


def _since(p, now):
    when = moment(p.get("LastOwnershipUpdateTime") or p.get("lastOwnershipUpdateTime"))
    return f" for {age(when, now) or 'a minute'}" if when else ""


def _replica(item, now):
    """Facts for a Site Recovery replica, whose export link Site Recovery holds open to copy into it."""
    p = item.get("properties") or {}
    machine = p.get("friendlyName") or "a virtual machine"
    _, words, _ = machine_words(p, now)
    return [fact("Export link", f"held open by Site Recovery: this disk is its copy of {machine}, and replication "
                                "writes into it through the link"),
            fact(f"Site Recovery (vault {vault_name(item['id'])})", words)]


def _state(row, now, replica=None):
    p = row.get("properties") or {}
    state, vm = p.get("diskState"), ids.name_of(row.get("managedBy")) if row.get("managedBy") else None
    billed = f"{p.get('diskSizeGB')} GB {(row.get('sku') or {}).get('name') or ''}".strip()
    if state == "ActiveSAS" and replica:
        facts = _replica(replica, now)
    elif state == "ActiveSAS":
        facts = [fact("Export link", "open: anyone with the link can download the whole disk until the export is "
                                     "revoked" + (f" ({LINK_FROM[p['networkAccessPolicy']]})" if p.get("networkAccessPolicy") in LINK_FROM else ""),
                      CRITICAL)]
        if vm:
            facts.append(fact("Attached to", vm))
    elif state == "Unattached":
        facts = [fact("Attached to", f"nothing{_since(p, now)}, still billed: {billed}")]
    elif state == "Reserved":
        facts = [fact("Attached to", f"{vm or 'a virtual machine'}, which is deallocated")]
    else:
        facts = [fact("Attached to", vm or state or "unknown")]
    shares = p.get("maxShares") or 1
    if shares > 1:
        facts.append(fact("Shared", f"up to {plural(shares, 'machine')} at once"))
    return {"title": "Disk", "facts": facts, "note": (
        "From its settings and Site Recovery. An open export link is red: anyone who has the link can download the disk, "
        "and it can't be attached until the export is revoked. Site Recovery's own replica disks keep one open to copy into "
        "them, so theirs isn't coloured. A disk attached to nothing isn't coloured: it may be "
        "kept on purpose, but it's billed all the same.")}


def _per_moment(groups):
    """{timestamp: the sum of every series' point at it} across `groups` (a list of series lists)."""
    out = {}
    for series in groups:
        for s in series or []:
            for t, v in s["points"]:
                if v is not None:
                    out[t] = out.get(t, 0) + v
    return out


def _share(groups, limit):
    """The highest share of `limit` (%), None without data or a limit."""
    found = _per_moment(groups)
    return round(100 * max(found.values()) / limit) if found and limit else None


def _use(p, ops, data):
    iops, mbps = p.get("diskIOPSReadWrite"), p.get("diskMBpsReadWrite")
    facts = []
    for label, groups, limit, words in (("IOPS", ops, iops, f"{iops:,} IOPS" if iops else None),
                                        ("Bandwidth", data, (mbps or 0) * MIB, f"{mbps} MB/s" if mbps else None)):
        share = None if any(g is None for g in groups) else _share(groups, limit)
        if any(g is None for g in groups):
            facts.append(fact(label, "not readable"))
        elif share is None:
            facts.append(fact(label, f"no data (limit {words})" if words else "no data"))
        else:
            facts.append(fact(label, f"{share}% of its {words} at most" + (", bursting above it" if share > 100 else ""),
                              WARNING if share >= DISK_WARN else HEALTHY))
    return {"title": "Use, last hour", "facts": facts, "note": (
        f"From Azure Monitor: reads and writes added up, 5-minute averages, against the limits its size and type give "
        f"it. Yellow from {DISK_WARN}%: at the limit Azure slows the disk down, and the machine waits. A disk that "
        "bursts can go above it for a while.")}


def _snapshots(found, now):
    if found is None:
        return {"title": "Snapshots", "facts": [fact("Snapshots", "not readable")]}
    facts = [fact(s["name"], ", ".join(filter(None, [
        f"taken {ago(moment((s.get('properties') or {}).get('timeCreated')), now)}"
        if (s.get("properties") or {}).get("timeCreated") else None,
        f"{(s.get('properties') or {}).get('diskSizeGB')} GB",
        "incremental" if (s.get("properties") or {}).get("incremental") else "full copy"]))) for s in found[:SHOWN]]
    if len(found) > SHOWN:
        facts.append(fact("More", f"{len(found) - SHOWN} more snapshots"))
    return {"title": f"Snapshots ({len(found)})", "facts": facts or [fact("Snapshots", "none")], "note": (
        "From Resource Graph: snapshots taken of this disk, newest first, in subscriptions you can read. Azure Backup's "
        "own restore points aren't listed here.")}


def _created(p):
    data = p.get("creationData") or {}
    source = data.get("sourceResourceId") or (data.get("imageReference") or {}).get("id") \
        or (data.get("galleryImageReference") or {}).get("id")
    option = data.get("createOption")
    return f"{option} ({ids.name_of(source)})" if source else option


def _setup(row):
    p = row.get("properties") or {}
    sku = (row.get("sku") or {}).get("name")
    return {"title": "How it's set up", "facts": [
        fact("Size", f"{p.get('diskSizeGB')} GB" if p.get("diskSizeGB") else None),
        fact("Type", sku + (f", performance tier {p['tier']}" if p.get("tier") else "") if sku else None),
        fact("Limits", ", ".join(filter(None, [f"{p['diskIOPSReadWrite']:,} IOPS" if p.get("diskIOPSReadWrite") else None,
                                               f"{p['diskMBpsReadWrite']} MB/s" if p.get("diskMBpsReadWrite") else None]))
             or None),
        fact("On-demand bursting", "on" if p.get("burstingEnabled") else "off"),
        fact("Encryption", {"EncryptionAtRestWithPlatformKey": "Microsoft's key",
                            "EncryptionAtRestWithCustomerKey": "your key",
                            "EncryptionAtRestWithPlatformAndCustomerKeys": "Microsoft's key and yours"}.get(
                                (p.get("encryption") or {}).get("type"), (p.get("encryption") or {}).get("type"))),
        fact("Export links", ACCESS.get(p.get("networkAccessPolicy"), p.get("networkAccessPolicy"))),
        fact("Created from", _created(p)),
        fact("OS", p.get("osType")),
        fact("Created", str(p.get("timeCreated") or "")[:10] or None)]}
