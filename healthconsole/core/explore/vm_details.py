"""A virtual machine's Details for an incident: its state and agent, extensions that failed, its disks against their
limits in the last hour, whether it's backed up or replicated (and whether that works), missing updates and how it's
set up. A Custom Script or Run Command extension's message is never shown: it can carry the script's output."""
from .. import ids
from ..arm import kql_list, kql_string
from ..model import CRITICAL, HEALTHY, WARNING
from .backup_vault_details import ITEMS, REPLICATED, item_words, machine_words, vault_name
from .details_parts import Reads, ago, fact, moment, peak
from .scale_rules import plural

DISK_WARN = 95  # % of a disk's IOPS or bandwidth: at 100% Azure slows it down
SCRIPTS = ("customscriptextension", "customscript", "runcommandwindows", "runcommandlinux", "runcommandhandlerwindows",
           "runcommandhandlerlinux")
POWER = {"PowerState/running": "running", "PowerState/deallocated": "stopped and deallocated: compute isn't billed",
         "PowerState/stopped": "stopped but not deallocated: compute is still billed",
         "PowerState/starting": "starting", "PowerState/stopping": "stopping", "PowerState/deallocating": "deallocating"}
CLASSES = ("critical", "security")


def sections(client, row, tolerant):
    """Virtual machine, Extensions, Disks, Backup and Site Recovery, Patching, How it's set up."""
    reads = Reads(client, row, tolerant)
    lowered = ids.normalise(row["id"])
    storage = (row.get("properties") or {}).get("storageProfile") or {}
    disk_ids = [ids.normalise((d.get("managedDisk") or {}).get("id") or "") for d in [storage.get("osDisk") or {}]
                + (storage.get("dataDisks") or [])]
    view, os_iops, os_bw, data_iops, data_bw, disks, protection, patches = Reads.all(
        lambda: reads.get(f"{row['id']}/instanceView", unreadable=None),
        *[lambda n=n, f=f: reads.series(n, "Average", "PT5M", f, refused=None) for n, f in (
            ("OS Disk IOPS Consumed Percentage", None), ("OS Disk Bandwidth Consumed Percentage", None),
            ("Data Disk IOPS Consumed Percentage", "LUN eq '*'"), ("Data Disk Bandwidth Consumed Percentage", "LUN eq '*'"))],
        lambda: reads.query(f"Resources | where tolower(id) in ({kql_list([d for d in disk_ids if d])})"
                            " | project id = tolower(id), name, sku, properties") if any(disk_ids) else [],
        lambda: reads.query(f"recoveryservicesresources | where type in~ ({kql_list([ITEMS, REPLICATED])})"
                            f" | where tolower(tostring(properties.sourceResourceId)) == {kql_string(lowered)}"
                            f" or tolower(tostring(properties.providerSpecificDetails.fabricObjectId)) == {kql_string(lowered)}"
                            " | project id, type = tolower(type), name, properties"),
        lambda: reads.query("patchassessmentresources | where type =~ 'microsoft.compute/virtualmachines/patchassessmentresults'"
                            f" | where tolower(id) startswith {kql_string(lowered + '/')} | project properties"))
    usage = {"os": (os_iops, os_bw), "data": (data_iops, data_bw)}
    return [_state(view, reads.now), _extensions(view), _disks(storage, disks, usage), _protection(protection, reads.now),
            _patching(patches, reads.now), _setup(row, view)]


def _state(view, now):
    if view is None:
        return {"title": "Virtual machine", "facts": [fact("State", "not readable")]}
    codes = {s.get("code"): s for s in view.get("statuses") or []}
    power = next((c for c in codes if (c or "").startswith("PowerState/")), None)
    facts = [fact("Power", POWER.get(power, (codes.get(power) or {}).get("displayStatus") or "unknown"))]
    failed = next((s for c, s in codes.items() if (c or "").lower().startswith("provisioningstate/failed")), None)
    if failed:
        facts.append(fact("Last change", f"failed: {' '.join(str(failed.get('message') or '').split())[:300]}", CRITICAL))
    agent = view.get("vmAgent") or {}
    status = next(iter(agent.get("statuses") or []), {})
    if power == "PowerState/running":
        ready = status.get("displayStatus") == "Ready"
        version = agent.get("vmAgentVersion")
        why = "" if ready else f": {(status.get('message') or 'Azure can not reach it').rstrip('.')}. Extensions, backups and Run Command need it"
        facts.append(fact("VM agent", (status.get("displayStatus") or "not reporting") + why
                          + (f" (version {version})" if version not in (None, "Unknown") else ""), HEALTHY if ready else WARNING))
    health = ((view.get("vmHealth") or {}).get("status") or {})
    if health:
        unhealthy = "unhealthy" in (health.get("code") or "").lower()
        facts.append(fact("Its own health report", health.get("displayStatus") or health.get("code"),
                          CRITICAL if unhealthy else HEALTHY))
    redeploy = view.get("maintenanceRedeployStatus") or {}
    if redeploy.get("isCustomerInitiatedMaintenanceAllowed"):
        facts.append(fact("Planned maintenance", f"you can start it yourself until "
                                                 f"{str(redeploy.get('preMaintenanceWindowEndTime') or '')[:10]}, "
                                                 f"Azure does it from {str(redeploy.get('maintenanceWindowStartTime') or '')[:10]}",
                          WARNING))
    return {"title": "Virtual machine", "facts": facts, "note": (
        "From Azure's instance view. A failed last change (a resize, an extension, a start) is red; the VM agent not "
        "ready is yellow: extensions, backups and Run Command stop working. Its own health report (the Application Health extension) unhealthy is red.")}


def _extension(ext):
    """(name, words, colour) for one extension from the instance view."""
    statuses = ext.get("statuses") or []
    failed = next((s for s in statuses if s.get("level") == "Error" or "/failed" in (s.get("code") or "").lower()), None)
    kind = (ext.get("type") or "").split(".")[-1]
    if failed:
        script = kind.lower() in SCRIPTS
        message = "" if script else " ".join(str(failed.get("message") or "").split())[:300]
        return ext.get("name"), f"failed ({kind})" + (f": {message}" if message else
                                                      ": its message isn't shown, it can carry the script's output"
                                                      if script else ""), WARNING
    state = next((s.get("displayStatus") for s in statuses), None) or "no status"
    return ext.get("name"), f"{state} ({kind})", HEALTHY if "succeeded" in state.lower() or state == "Ready" else None


def _extensions(view):
    if view is None:
        return {"title": "Extensions", "facts": [fact("Extensions", "not readable")]}
    found = sorted((_extension(e) for e in view.get("extensions") or []), key=lambda x: (x[2] != WARNING, (x[0] or "").lower()))
    return {"title": f"Extensions ({len(found)})", "facts": [fact(n, w, c) for n, w, c in found] or [fact("Extensions", "none")],
            "note": ("From Azure's instance view: the agents and scripts installed on it. A failed one is yellow with "
                     "Azure's message (a script's isn't shown): what it does (security, monitoring, sign-in) isn't "
                     "happening on this VM.")}


def _peak_by_lun(series):
    """{LUN as text: highest point in the hour}."""
    out = {}
    for s in series or []:
        lun = str(s["dims"].get("lun", ""))
        found = peak([s])
        if found is not None:
            out[lun] = max(out.get(lun, 0), found)
    return out


def _use(iops, bandwidth):
    """("IOPS 96%, bandwidth 40% at most", colour) from two peaks; ("", None) without data."""
    parts = [f"{label} {round(v)}%" for label, v in (("IOPS", iops), ("bandwidth", bandwidth)) if v is not None]
    if not parts:
        return "", None
    top = max(v for v in (iops, bandwidth) if v is not None)
    return ", ".join(parts) + " at most in the last hour", WARNING if top >= DISK_WARN else HEALTHY


def _disks(storage, disks, usage):
    by_id = {d["id"]: d for d in disks or []}
    os_iops, os_bw = (peak(s) if s is not None else None for s in usage["os"])
    data_iops, data_bw = (_peak_by_lun(s) for s in usage["data"])
    rows = [("OS disk", storage.get("osDisk") or {}, os_iops, os_bw)] + [
        (f"Data disk (LUN {d.get('lun')})", d, data_iops.get(str(d.get("lun"))), data_bw.get(str(d.get("lun"))))
        for d in sorted(storage.get("dataDisks") or [], key=lambda d: d.get("lun") or 0)]
    facts = []
    for label, d, iops, bandwidth in rows:
        found = by_id.get(ids.normalise((d.get("managedDisk") or {}).get("id") or ""), {})
        p = found.get("properties") or {}
        size = p.get("diskSizeGB") or d.get("diskSizeGB")
        words = ", ".join(filter(None, [
            d.get("name") or found.get("name"), f"{size} GB" if size else None,
            (found.get("sku") or {}).get("name") or (d.get("managedDisk") or {}).get("storageAccountType"),
            f"caching {d.get('caching')}" if d.get("caching") else None]))
        use, colour = _use(iops, bandwidth)
        facts.append(fact(label, words + (f"; {use}" if use else ""), colour))
    return {"title": f"Disks ({len(rows)})", "facts": facts or [fact("Disks", "none")], "note": (
        f"From its settings and Azure Monitor: each disk and how close it came to its IOPS and bandwidth limits in the "
        f"last hour (5-minute averages). Yellow from {DISK_WARN}%: at the limit Azure slows the disk down, and the VM "
        "waits. Each disk's own Details has its settings and snapshots.")}


def _protection(found, now):
    title = "Backup and Site Recovery"
    if found is None:
        return {"title": title, "facts": [fact("Backup", "not readable")]}
    facts = []
    for item in found:
        vault = vault_name(item["id"])
        if item["type"] == ITEMS:
            _, words, colour = item_words(item, now)
            facts.append(fact(f"Backup (vault {vault})", words, colour))
        else:
            _, words, colour = machine_words(item.get("properties") or {}, now)
            facts.append(fact(f"Site Recovery (vault {vault})", words, colour))
    if not any(f["label"].startswith("Backup") for f in facts):
        facts.insert(0, fact("Backup", "not backed up by a Recovery Services vault you can read"))
    if not any(f["label"].startswith("Site Recovery") for f in facts):
        facts.append(fact("Site Recovery", "not copied to another region"))
    return {"title": title, "facts": facts, "note": (
        "From Resource Graph: its backup and its copy in another region, as the vault reports them (the vault's "
        "Details has more). Not backed up isn't coloured: plenty of VMs don't need it.")}


def _patching(found, now):
    title = "Patching"
    if found is None:
        return {"title": title, "facts": [fact("Updates", "not readable")]}
    if not found:
        return {"title": title, "facts": [fact("Updates", "Azure Update Manager doesn't assess this VM: missing "
                                                          "updates aren't known here")]}
    p = found[0].get("properties") or {}
    counts = p.get("availablePatchCountByClassification") or {}
    when = moment(p.get("lastModifiedDateTime"))
    if p.get("status") == "Failed":
        error = ((p.get("errorDetails") or {}).get("details") or [{}])[0].get("message") or (p.get("errorDetails") or {}).get("message")
        facts = [fact("Last check", f"failed {ago(when, now)}" + (f": {error}" if error else ""), WARNING)]
    else:
        missing = {c: counts.get(c) or 0 for c in CLASSES}
        other = sum(v or 0 for k, v in counts.items() if k not in CLASSES)
        words = ", ".join(f"{v} {k}" for k, v in missing.items() if v) or "no critical or security update"
        facts = [fact("Missing updates", words + (f" (and {plural(other, 'other')})" if other else "") + f", checked {ago(when, now)}",
                      WARNING if missing["critical"] or missing["security"] else HEALTHY)]
    if p.get("rebootPending"):
        facts.append(fact("Restart", "pending: installed updates wait for a restart", WARNING))
    return {"title": title, "facts": facts, "note": (
        "From Azure Update Manager's last check. Missing critical or security updates are yellow, so is a failed check "
        "or a restart that installed updates are waiting for.")}


def _setup(row, view):
    p = row.get("properties") or {}
    image = (p.get("storageProfile") or {}).get("imageReference") or {}
    security = p.get("securityProfile") or {}
    uefi = security.get("uefiSettings") or {}
    boot = ((p.get("diagnosticsProfile") or {}).get("bootDiagnostics") or {})
    os_name = (view or {}).get("osName") and f"{view.get('osName')} {view.get('osVersion') or ''}".strip()
    facts = [fact("Size", (p.get("hardwareProfile") or {}).get("vmSize")),
             fact("Where", f"zone {', '.join(row['zones'])}" if row.get("zones") else
                  f"availability set {ids.name_of((p.get('availabilitySet') or {}).get('id'))}" if p.get("availabilitySet")
                  else "no zone or availability set: one host failure stops it"),
             fact("OS", os_name or " ".join(filter(None, [image.get("offer"), image.get("sku")])) or
                  (p.get("storageProfile") or {}).get("osDisk", {}).get("osType")),
             fact("Security type", (security.get("securityType") or "Standard") + (
                 f" (secure boot {'on' if uefi.get('secureBootEnabled') else 'off'}, "
                 f"vTPM {'on' if uefi.get('vTpmEnabled') else 'off'})" if uefi else "")),
             fact("Boot diagnostics", "on" if boot.get("enabled") else "off"),
             fact("Priority", "Spot: Azure can take it back (" + (p.get("evictionPolicy") or "Deallocate").lower() + ")"
                  if p.get("priority") == "Spot" else "regular"),
             fact("License", p.get("licenseType") or "included in the price"),
             fact("Created", str(p.get("timeCreated") or "")[:10] or None)]
    return {"title": "How it's set up", "facts": facts}
