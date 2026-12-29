"""A virtual machine scale set's instances and its health day by day. Resource Health keeps the scale set's history
(one row per change, never naming the VM, none per instance); the scale set's Activity Log holds its instances'
Resource Health events, each naming its instance, removed ones included. The two are read together."""
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from ..arm import ArmError, odata_string
from ..health import RESOURCE_HEALTH_API_VERSION
from .activity import ACTIVITY_LOG_API_VERSION, _activity_log

VMSS_TYPE = "microsoft.compute/virtualmachinescalesets"
COMPUTE_API_VERSION = "2024-07-01"
EVENT_FIELDS = "eventTimestamp,eventDataId,resourceId,category,properties"
EVENT_PAGES = 24  # one VM going up and down for a month logged ~1,100 events (6 pages of 200), most of them health
EVENT_SLICES = 4
EVENT_WORKERS = 8      # scale sets or VMs read at once: 39 nodes in ~4.6 s with no 429s (measured)
VM_EVENT_PAGES = 3     # per plain VM: one logs a few dozen events a month
VM_EVENT_FIELDS = "eventTimestamp,category,properties"
SET_EVENT_SLICES = 2   # per scale set, with up to EVENT_WORKERS sets at once
# Worst first: a day takes the worst state any of its rows had.
STATES = {"Unavailable": "critical", "Unhealthy": "critical", "Degraded": "warning", "Unknown": "unknown",
          "Available": "ok"}
_RANK = {"critical": 0, "warning": 1, "unknown": 2, "ok": 3}
CAUSES = {"PlatformInitiated": 0, "UserInitiated": 1}  # Azure's own, then someone's action, then "Unknown"
READS = {"record": "The scale set", "instances": "Instances", "statuses": "Resource Health history",
         "events": "Activity Log"}


def _base36(number):
    digits, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while True:
        number, rest = divmod(number, 36)
        out = digits[rest] + out
        if not number:
            return out


def computer_name(prefix, instance):
    """The name Azure gives a scale-set instance (and AKS its node): the prefix, then the instance ID in base 36 as
    six characters. Used for instances that are gone, so their events still carry the node's name."""
    return f"{prefix}{_base36(int(instance)).zfill(6)}" if str(instance).isdigit() else f"{prefix}_{instance}"


def instance_of(resource_id):
    """'3' for …/virtualMachineScaleSets/x/virtualMachines/3 (any case), '' for the scale set itself."""
    lowered = (resource_id or "").lower()
    return lowered.split("/virtualmachines/", 1)[1].split("/")[0] if "/virtualmachines/" in lowered else ""


def name_prefix(scale_set):
    """The computer name prefix of a scale set's record (its name when the record doesn't say)."""
    profile = ((scale_set.get("properties") or {}).get("virtualMachineProfile") or {}).get("osProfile") or {}
    return profile.get("computerNamePrefix") or scale_set.get("name") or ""


def computer_name_of(vm):
    """A VM's or scale-set instance's computer name (an AKS node's name), lower case; '' when its record has none."""
    return (((vm.get("properties") or {}).get("osProfile") or {}).get("computerName") or "").lower()


_REDEPLOY_BY = re.compile(r"before (\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}(?::\d{2})? ?[AP]M) UTC", re.I)


def redeploy_deadline(details):
    """The date Azure asks for a redeploy by, as ISO UTC, when its message gives one ("…redeploy your VM before
    11/30/2026 12:14 PM UTC…"); None otherwise."""
    found = _REDEPLOY_BY.search(details or "")
    if not found:
        return None
    text = re.sub(r"\s*([AP]M)$", r" \1", found.group(1).upper())
    for shape in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p"):
        try:
            return datetime.strptime(text, shape).replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
    return None


def platform_host_events(events, now=None):
    """What Azure itself did or found on one node's VM: Resource Health events with cause PlatformInitiated, one row
    per title (how many, first and last, Azure's message, health after it, and a redeploy deadline when it gives one)."""
    now = now or datetime.now(timezone.utc)
    by_title = {}
    for event in sorted(events, key=lambda e: e.get("eventTimestamp") or ""):
        props = event.get("properties") or {}
        if (event.get("category") or {}).get("value") != "ResourceHealth" or props.get("cause") != "PlatformInitiated":
            continue
        title = props.get("title") or "Platform event"
        row = by_title.setdefault(title, {"title": title, "count": 0, "first": event.get("eventTimestamp"), "details": ""})
        row["count"] += 1
        row["last"] = event.get("eventTimestamp")
        row["health"] = props.get("currentHealthStatus") or ""
        if props.get("details") and props["details"] != "Unknown":
            row["details"] = props["details"]
    rows = list(by_title.values())
    for row in rows:
        row["deadline"] = redeploy_deadline(row["details"])
        row["deadline_passed"] = bool(row["deadline"]) and row["deadline"] < now.strftime("%Y-%m-%dT%H:%M:%SZ")
    rows.sort(key=lambda r: r["last"] or "", reverse=True)
    return sorted(rows, key=lambda r: not (r["deadline"] and not r["deadline_passed"]))  # a date still ahead first


_IN_SET = re.compile(r"(/virtualMachineScaleSets/[^/]+/virtualMachines/).*", re.I)


def health_of(client, prefixes):
    """{VM ID, lower case: Resource Health now} for every VM whose ID starts with one of `prefixes`, in one Resource
    Graph query; {} when it can't be read."""
    if not prefixes:
        return {}
    where = " or ".join(f"tolower(id) startswith {json.dumps(p.lower())}" for p in prefixes)
    try:
        rows = client.query("HealthResources | where type =~ 'microsoft.resourcehealth/availabilitystatuses'"
                            f" | where {where}"
                            " | project id, state=tostring(properties.availabilityState),"
                            " summary=tostring(properties.summary), since=tostring(properties.occurredTime)",
                            subscriptions=sorted({p.split("/")[2] for p in prefixes}))
    except ArmError:
        return {}
    return {(r.get("id") or "").lower().split("/providers/microsoft.resourcehealth/")[0]: r for r in rows}


def last_reported(events):
    """The health Azure's latest Resource Health event about a VM left it in, whoever caused it; '' without one."""
    found = [e for e in events if (e.get("category") or {}).get("value") == "ResourceHealth"]
    latest = max(found, key=lambda e: e.get("eventTimestamp") or "", default={})
    return (latest.get("properties") or {}).get("currentHealthStatus") or ""


def recovered(state, rows):
    """Azure had a problem with this VM and says it's healthy now, with no move still to come: worth telling, not a warning."""
    return bool(rows) and state == "Available" and not any(r["deadline"] and not r["deadline_passed"] for r in rows)


def azure_events(client, sets, listed, plain, days=30, now=None):
    """Azure's own events about VMs over `days`: per scale set one Activity Log read, which names each instance,
    removed ones included (marked gone); per plain VM one read. `listed` maps a scale set's ID to its instances.
    Each node is keyed by its computer name, the way AKS names its nodes."""
    now = now or datetime.now(timezone.utc)
    # On the hour, so reading again asks the same first request and the ARM cache answers it.
    since = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:00:00Z")

    def read_set(scale_set):
        set_id, vms = scale_set["id"], listed.get(scale_set["id"], [])
        names = {instance_of(vm["id"]): computer_name_of(vm) for vm in vms if computer_name_of(vm)}
        summary = {"id": set_id, "name": scale_set.get("name") or set_id.rsplit("/", 1)[-1],
                   "pool": (scale_set.get("tags") or {}).get("aks-managed-poolName") or "", "instances": len(vms)}
        try:
            events, more = health_events(client, set_id, since, now, slices=SET_EVENT_SLICES)
        except ArmError as error:
            return summary, {}, len(vms), False, str(error).splitlines()[0]
        by_instance = defaultdict(list)
        for event in events:
            by_instance[instance_of(event.get("resourceId"))].append(event)
        found = {}
        for instance, found_events in by_instance.items():
            rows = platform_host_events(found_events, now) if instance else []
            if rows:
                name = names.get(instance) or computer_name(name_prefix(scale_set), instance).lower()
                found[name] = {"vm_id": f"{set_id}/virtualMachines/{instance}", "events": rows, "gone": instance not in names,
                               "health": last_reported(found_events)}
        summary.update(events=len(events), azure=sum(1 for e in events if (e.get("properties") or {}).get("cause") == "PlatformInitiated"))
        return summary, found, 0, more, None

    def read_vm(vm):
        name = computer_name_of(vm) or vm["id"].rsplit("/", 1)[-1].lower()
        path = f"/subscriptions/{vm['id'].split('/')[2]}/providers/Microsoft.Insights/eventtypes/management/values"
        try:
            found, more = client.get_pages(path, ACTIVITY_LOG_API_VERSION, params={
                "$filter": f"eventTimestamp ge '{since}' and resourceUri eq {odata_string(vm['id'])}",
                "$select": VM_EVENT_FIELDS}, max_pages=VM_EVENT_PAGES)
        except ArmError as error:
            return {"id": vm["id"], "name": name}, {}, 1, False, str(error).splitlines()[0]
        rows = platform_host_events(found, now)
        node = {"vm_id": vm["id"], "events": rows, "gone": False, "health": last_reported(found)}
        return {"id": vm["id"], "name": name}, ({name: node} if rows else {}), 0, more, None

    jobs = [(read_set, s) for s in sets] + [(read_vm, vm) for vm in plain]
    with ThreadPoolExecutor(max_workers=EVENT_WORKERS) as pool:
        results = list(pool.map(lambda job: job[0](job[1]), jobs))
    nodes = {}
    for _summary, found, *_rest in results:
        nodes.update(found)
    present = [n["vm_id"] for n in nodes.values() if not n["gone"]]
    live = health_of(client, sorted({_IN_SET.sub(r"\1", vm) for vm in present}))  # a set's instances share one prefix
    for n in nodes.values():  # Azure's state now, else the one its last event left
        n["health"] = "" if n["gone"] else (live.get(n["vm_id"].lower()) or {}).get("state") or n["health"]
        n["recovered"] = recovered(n["health"], n["events"])
    errors = sorted({e for *_rest, e in results if e})
    return {"available": True, "days": days, "read": sum(len(listed.get(s["id"], [])) for s in sets) + len(plain),
            "nodes": dict(sorted(nodes.items())),
            "scale_sets": [summary for (fn, _item), (summary, *_rest) in zip(jobs, results) if fn is read_set],
            "partial": [summary["name"] for summary, _found, _failed, more, _e in results if more],
            "failed": sum(failed for _s, _f, failed, _m, _e in results), "errors": errors[:3]}


def health_events(client, vmss_id, since, now=None, slices=EVENT_SLICES, pages=EVENT_PAGES):
    """(the scale set's and its instances' Resource Health events from the Activity Log, whether pages were left).
    The log can't be filtered by category next to a resource, so every event is read and the rest dropped."""
    events, more = _activity_log(client, vmss_id, since, now, fields=EVENT_FIELDS, pages=pages, slices=slices)
    return [e for e in events if (e.get("category") or {}).get("value") == "ResourceHealth"], more


def instances(client, vmss_id):
    """Each instance now: its computer name (an AKS node's name), power and provisioning state, and Resource Health's
    current state from Resource Graph (one query for all). Raises ArmError when the list is unreadable."""
    vms = client.get_paged(f"{vmss_id}/virtualMachines", COMPUTE_API_VERSION, params={"$expand": "instanceView"})
    health = {instance_of(vm): r for vm, r in health_of(client, [f"{vmss_id}/virtualMachines/"]).items()}
    out = []
    for vm in vms:
        props = vm.get("properties") or {}
        codes = [s.get("code") or "" for s in (props.get("instanceView") or {}).get("statuses") or []]
        power = next((c.split("/", 1)[1] for c in codes if c.startswith("PowerState/")), "")
        now = health.get(str(vm.get("instanceId")), {})
        out.append({"instance": str(vm.get("instanceId")), "id": vm.get("id"),
                    "name": ((props.get("osProfile") or {}).get("computerName") or vm.get("name") or "").lower(),
                    "power": power, "provisioning": props.get("provisioningState") or "",
                    "health": now.get("state") or "", "health_summary": now.get("summary") or "",
                    "health_since": now.get("since") or ""})
    return sorted(out, key=lambda r: int(r["instance"]) if r["instance"].isdigit() else 0)


def _day_state(props):
    return STATES.get(props.get("availabilityState") or props.get("title") or "", "unknown")


def history(statuses, events, names, current, days, now):
    """One row per day with anything: how many Resource Health changes the scale set had and its worst state, its
    most frequent messages, and what each instance's events said that day (Azure's own first), newest day first."""
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    by_day = defaultdict(lambda: {"count": 0, "worst": "ok", "messages": Counter(), "instances": defaultdict(dict)})
    for status in statuses:
        props = status.get("properties") or {}
        at = props.get("occuredTime") or props.get("occurredTime") or ""
        if at[:10] < cutoff:
            continue
        day = by_day[at[:10]]
        day["count"] += 1
        state = _day_state(props)
        day["worst"] = min(day["worst"], state, key=_RANK.get)
        if props.get("summary"):
            day["messages"][props["summary"]] += 1
    for event in events:
        at, props = event.get("eventTimestamp") or "", event.get("properties") or {}
        if at[:10] < cutoff:
            continue
        instance = instance_of(event.get("resourceId"))
        folded = by_day[at[:10]]["instances"][instance]
        title = props.get("title") or "Health event"
        row = folded.setdefault(title, {"title": title, "cause": props.get("cause") or "", "count": 0, "first": at,
                                        "last": at, "details": ""})
        row["count"] += 1
        row["first"], row["last"] = min(row["first"], at), max(row["last"], at)
        if props.get("details") and props["details"] != "Unknown":
            row["details"] = props["details"]
    out = []
    for day in sorted(by_day, reverse=True):
        entry = by_day[day]
        who = [{"instance": i, "name": names.get(i, "") if i else "", "gone": bool(i) and i not in current,
                "events": sorted(rows.values(), key=lambda r: (CAUSES.get(r["cause"], 2), -r["count"]))}
               for i, rows in entry["instances"].items()]
        who.sort(key=lambda w: (not any(e["cause"] == "PlatformInitiated" for e in w["events"]),
                                -sum(e["count"] for e in w["events"])))
        out.append({"day": day, "count": entry["count"], "worst": entry["worst"] if entry["count"] else "",
                    "messages": [{"text": t, "count": n} for t, n in entry["messages"].most_common(3)],
                    "instances": who})
    return out


def health_now(statuses):
    """The scale set's Resource Health now: the status Azure names "current"; None when it isn't there."""
    current = next((s for s in statuses if (s.get("id") or "").lower().endswith("/availabilitystatuses/current")), None)
    props = (current or {}).get("properties") or {}
    return {"state": props.get("availabilityState") or "Unknown", "summary": props.get("summary") or "",
            "since": props.get("occuredTime") or props.get("occurredTime") or ""} if current else None  # Azure's spelling


def health(client, vmss_id, days=30, now=None):
    """A scale set's instances now and its last `days` of health, day by day, plus Azure's own events per instance
    (a failing host, a redeploy and its deadline), instances already removed included. Read on demand only."""
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:00:00Z")
    out = {"days": days, "instances": [], "history": [], "gone": [], "partial": False, "errors": []}

    def read_record():
        return client.get(vmss_id, COMPUTE_API_VERSION) or {}

    def read_statuses():
        return client.get_paged(f"{vmss_id}/providers/Microsoft.ResourceHealth/availabilityStatuses",
                                RESOURCE_HEALTH_API_VERSION)

    jobs = {"record": read_record, "instances": lambda: instances(client, vmss_id), "statuses": read_statuses,
            "events": lambda: health_events(client, vmss_id, since, now)}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {key: pool.submit(job) for key, job in jobs.items()}
    got = {}
    for key, future in futures.items():
        try:
            got[key] = future.result()
        except ArmError as error:
            got[key] = None
            out["errors"].append(f"{READS[key]}: {str(error).splitlines()[0]}")
    events, out["partial"] = got["events"] or ([], False)
    out["instances"] = got["instances"] or []
    prefix = name_prefix(got["record"] or {"name": vmss_id.rsplit("/", 1)[-1]})
    names = {r["instance"]: r["name"] for r in out["instances"]}
    current = set(names)
    for event in events:
        instance = instance_of(event.get("resourceId"))
        if instance and instance not in names:
            names[instance] = computer_name(prefix, instance).lower()
    out["history"] = history(got["statuses"] or [], events, names, current, days, now)
    out["now"] = health_now(got["statuses"] or [])
    per_instance = defaultdict(list)
    for event in events:
        per_instance[instance_of(event.get("resourceId"))].append(event)
    for row in out["instances"]:
        row["azure"] = platform_host_events(per_instance.get(row["instance"], []), now)
        row["events"] = len(per_instance.get(row["instance"], []))
        row["recovered"] = recovered(row["health"] or last_reported(per_instance.get(row["instance"], [])), row["azure"])
    out["gone"] = [{"instance": i, "name": names[i], "events": len(evts), "azure": platform_host_events(evts, now)}
                   for i, evts in sorted(per_instance.items()) if i and i not in current]
    return out
