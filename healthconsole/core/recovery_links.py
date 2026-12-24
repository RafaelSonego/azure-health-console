"""Links Backup and Site Recovery keep in their own records, not in the resources' properties: a vault and what it
protects, a replicated VM and the replica disks Site Recovery writes its copy into. One query per type and batch."""
from .arm import ArmError, kql_list
from .explore.backup_vault_details import ITEMS, REPLICATED

VM = "microsoft.compute/virtualmachines"
DISK = "microsoft.compute/disks"
VAULT = "microsoft.recoveryservices/vaults"
BATCH = 100
VAULT_SHOWN = 20  # a vault's protected resources drawn on its own graph; more become a note
LABELS = {ITEMS: "backs up", REPLICATED: "replicates"}
COPY = "Site Recovery copy"
REPLICA = "replica disk"

_PROTECTED = ("recoveryservicesresources | where type in~ ({types})"
              " | extend vault = tolower(extract(@'^(.*?/vaults/[^/]+)', 1, id)),"
              " source = tolower(iff(isnotempty(properties.sourceResourceId), tostring(properties.sourceResourceId),"
              " tostring(properties.providerSpecificDetails.fabricObjectId)))")


def links(client, nodes, warnings):
    """(node_id, other_id, label, other_draws_it) for the readable nodes: other_draws_it means the link is drawn from
    the other resource (a vault to what it protects). A vault lists what it protects only on its own graph (hop 0)."""
    by_type = {}
    for node in nodes:
        if node.readable:
            by_type.setdefault(node.type, []).append(node.id)
    vaults = [n.id for n in nodes if n.readable and n.type == VAULT and n.hop == 0]
    return (_machines(client, by_type.get(VM, [])) + _replica_disks(client, by_type.get(DISK, []))
            + _vaults(client, vaults, warnings))


def _query(client, kql, wanted):
    """Rows for `kql` (with {ids} for one batch of `wanted`); nothing when Resource Graph refuses."""
    rows = []
    for start in range(0, len(wanted), BATCH):
        try:
            rows += client.query(kql.format(ids=kql_list(wanted[start:start + BATCH])))
        except ArmError:
            return []
    return rows


def _machines(client, vm_ids):
    """A VM's vaults (backed up or replicated) and the replica disks its copy is written into."""
    kql = (_PROTECTED.format(types=kql_list([ITEMS, REPLICATED])) + " | where source in ({ids})"
           " | project vault, source, type = tolower(type), disks = properties.providerSpecificDetails.protectedManagedDisks")
    vaults, out = {}, []
    for row in _query(client, kql, vm_ids):
        vaults.setdefault((row["source"], row["vault"]), set()).add(row.get("type"))
        out += [(row["source"], replica, COPY, False) for replica in _replicas(row.get("disks"))]
    return [(vm, vault, _label(types), True) for (vm, vault), types in sorted(vaults.items())] + out


def _label(types):
    """"backs up", "replicates", or both when one vault does both for the same resource."""
    return " and ".join(sorted({LABELS.get(t, "protects") for t in types}))


def _replicas(disks):
    """The replica disk IDs Site Recovery names for a replicated VM's disks (none until it creates them)."""
    return [str(d["recoveryReplicaDiskId"]).lower() for d in disks or [] if isinstance(d, dict) and d.get("recoveryReplicaDiskId")]


def _replica_disks(client, disk_ids):
    """A replica disk's machine and vault: Site Recovery's own copy of the machine's disk."""
    kql = (f"recoveryservicesresources | where type =~ '{REPLICATED}'"
           " | mv-expand d = properties.providerSpecificDetails.protectedManagedDisks"
           " | extend replica = tolower(tostring(d.recoveryReplicaDiskId)) | where replica in ({ids})"
           " | project replica, vault = tolower(extract(@'^(.*?/vaults/[^/]+)', 1, id)),"
           " source = tolower(tostring(properties.providerSpecificDetails.fabricObjectId))")
    out = []
    for row in _query(client, kql, disk_ids):
        if row.get("source"):
            out.append((row["replica"], row["source"], COPY, True))
        out.append((row["replica"], row["vault"], REPLICA, True))
    return out


def _vaults(client, vault_ids, warnings):
    """What each vault protects, the first VAULT_SHOWN by ID; past that, a note says how many there are."""
    kql = (_PROTECTED.format(types=kql_list([ITEMS, REPLICATED])) + " | where vault in ({ids}) and isnotempty(source)"
           " | summarize by vault, source, type = tolower(type)")
    protected = {}
    for row in _query(client, kql, vault_ids):
        protected.setdefault(row["vault"], {}).setdefault(row["source"], set()).add(row.get("type"))
    out = []
    for vault, sources in sorted(protected.items()):
        for source in sorted(sources)[:VAULT_SHOWN]:
            out.append((vault, source, _label(sources[source]), False))
        if len(sources) > VAULT_SHOWN:
            warnings.append(f"The vault protects {len(sources)} resources; the first {VAULT_SHOWN} are shown.")
    return out
