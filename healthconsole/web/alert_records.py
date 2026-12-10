"""What alert rules read from the saved scope's connections: ServiceNow incidents and monitoring tools' open alerts,
as alert items. Setup problems and read failures come back as text, never as an empty list."""
from ..core import integrations
from ..core.arm import ArmError
from ..core.integrations import matching, monitors, sn_data
from ..core.integrations import servicenow as sn


def _strong(matches):
    """Exact or distinctive-name matches only: a short or plain name would alert on other teams' records."""
    return [m for m in matches if m["confidence"] in ("exact", "name")]


def servicenow_records(console, arm_client, scope, subscriptions, groups, rule):
    """The saved scope's ServiceNow connection: open incidents at or above the rule's priority that name a resource
    in scope (13b)."""
    name = (scope.get("connections") or {}).get("servicenow")
    prefix = f"sn|{(name or '').lower()}|"
    if not name:
        return [{"prefix": prefix, "items": [], "setup": f"ServiceNow: the saved scope '{scope['name']}' has no "
                 "ServiceNow connection. Pick one in the Scope bar, then Saved scopes → Update."}]
    _tenant, _key, integ = console.tenant_integrations(arm_client)
    cfg = integrations.find_servicenow(integ, name)
    blocked = console.servicenow_unavailable(cfg) if cfg else {
        "reason": f"There's no ServiceNow connection called {name} any more.",
        "fix": "Pick another in the Scope bar and update the saved scope."}
    if blocked:
        return [{"prefix": prefix, "items": [], "setup": f"ServiceNow: {blocked['reason']} {blocked['fix']}".strip()}]
    try:
        data = sn_data.collect(cfg, matching.inventory(arm_client, subscriptions, groups))
    except (sn.ServiceNowError, ArmError) as error:
        return [{"prefix": prefix, "items": [], "error": f"ServiceNow ({name}): {str(error).splitlines()[0]}"}]
    items = []
    for incident in data["incidents"]:
        hits = _strong(incident["matches"])
        if incident["priority"] > rule["servicenow_priority"] or not hits:
            continue
        items.append({"key": prefix + incident["number"], "signal": "servicenow",
                      "status": "critical" if incident["priority"] <= 1 else "warning",
                      "title": f"{incident['number']} ({incident['priority_label'] or 'P' + str(incident['priority'])}): "
                               f"{incident['title']}",
                      "detail": f"{name} · {incident['group'] or 'no assignment group'} · names "
                                f"{', '.join(h['name'] for h in hits[:3])}",
                      "resource_id": hits[0]["id"], "name": incident["number"]})
    return [{"prefix": prefix, "items": items, "truncated": data["truncated"]["incident"]}]


def monitor_records(console, arm_client, scope, subscriptions, groups, rule):
    """Each monitoring connection the saved scope names: open alerts (issues) on something in scope."""
    named = {kind: name for kind, name in (scope.get("connections") or {}).items() if kind != "servicenow"}
    if not named:
        return [{"prefix": "mon|", "items": [], "setup": f"Monitoring: the saved scope '{scope['name']}' has no "
                 "monitoring connection. Pick one in the Scope bar, then Saved scopes → Update."}]
    _tenant, _key, integ = console.tenant_integrations(arm_client)
    return [_monitor_records(integ, kind, name, arm_client, subscriptions, groups) for kind, name in named.items()]


def _monitor_records(integ, kind, name, arm_client, subscriptions, groups):
    prefix = f"mon|{name.lower()}|"
    monitor = integrations.find_monitor(integ, name)
    if not monitor or not monitor.get("enabled") or kind not in monitors.PROVIDERS:
        why = ("isn't connected yet" if monitor and kind not in monitors.PROVIDERS
               else "is turned off" if monitor else "doesn't exist any more")
        return {"prefix": prefix, "items": [], "setup": f"Monitoring: {name} {why}. Fix it in Settings → "
                "Integrations, or pick another in the Scope bar and update the saved scope."}
    try:
        view = monitors.connection(monitor, matching.inventory(arm_client, subscriptions, groups))
    except ArmError as error:
        return {"prefix": prefix, "items": [], "error": f"{name}: {str(error).splitlines()[0]}"}
    if not view.get("available"):
        key = "setup" if view.get("problems") else "error"
        return {"prefix": prefix, "items": [], key: f"{name}: {view['reason']} {view.get('fix', '')}".strip()}
    items = []
    for issue in view["issues"]:
        hits = _strong(issue["matches"])
        if issue["priority"] not in ("critical", "warning") or not hits:
            continue
        items.append({"key": prefix + issue["id"], "signal": "monitors", "status": issue["priority"],
                      "title": f"{view['label']} ({name}): {issue['title']}",
                      "detail": " · ".join(x for x in (issue["condition"], issue["policy"],
                                                       ", ".join(issue["entities"][:3])) if x),
                      "resource_id": hits[0]["id"], "name": issue["title"] or issue["id"]})
    return {"prefix": prefix, "items": items, "truncated": view.get("truncated", False)}
