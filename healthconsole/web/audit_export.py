"""The access audit as an export: the rows the page kept, then the document for Markdown, CSV or PDF."""
from ..core import access_audit, app_identities


def audit_item_key(item):
    return f"{item.get('role_id', '')}|{item['scope']}|{item.get('via') or ''}"


def audit_kept(entries, keep):
    """The entries and roles the page shows, in its order: keep = [[entry id, [audit_item_key]], ...]; None: all."""
    if keep is None:
        return entries
    by_id, out = {e["id"]: e for e in entries}, []
    for entry_id, keys in keep:
        entry, wanted = by_id.get(entry_id), set(keys or [])
        items = [i for i in (entry or {}).get("items", []) if audit_item_key(i) in wanted]
        if items:
            broad = sum(1 for i in items if i["level"] in app_identities.BROAD_LEVELS
                        and i.get("scope_type") in ("subscription", "management group", "tenant root"))
            out.append({**entry, "items": items, "broad": broad})
    return out


def audit_doc(people, apps, orphaned, notes, subtitle, view, filtered):
    labels = access_audit.LEVEL_LABELS
    rows = [[p["name"], p.get("upn") or "", "guest" if p.get("guest") else "", labels[i["level"]], i["role"], i["scope_label"],
             i["type_label"], i["via"] or "direct", i["until"] or "standing", "yes" if i["eligible_too"] else "",
             i.get("condition") or "", i.get("note") or ("PIM status unknown: resource group not readable" if i.get("pim_unknown") else "")]
            for p in people for i in p["items"]]
    app_rows = [[a["name"] or a["id"], a["kind_label"], a.get("resource_label") or "", labels[i["level"]], i["role"],
                 i["scope_label"], i["type_label"], "inherited from above" if i.get("inherited") else "in scope",
                 "yes" if a["broad"] else "", i.get("condition") or ""]
                for a in apps for i in a["items"]]
    people_section = {"heading": "What each person can do without PIM",
                      "columns": ["Person", "Sign-in name", "Guest", "Can", "Role", "Where", "Type", "How",
                                  "Until", "Could use PIM instead", "Condition", "Note"], "rows": rows}
    apps_section = {"heading": "What each app or managed identity can do",
                    "columns": ["App or identity", "Kind", "Belongs to", "Can", "Role", "Where", "Type", "Assigned",
                                "Broad (manages access or changes everything on a subscription or above)", "Condition"],
                    "rows": app_rows}
    orphaned_section = {"heading": "Assignments to deleted users, groups or apps", "columns": ["Object ID", "Type", "Role", "Can", "Where"],
                        "rows": [[o["principal_id"], o["principal_type"], o["role"], labels[o["level"]], o["scope_label"]]
                                 for o in orphaned]}
    # A CSV holds one section: the list on screen first. Filtered, only that list goes out.
    listed, other = (apps_section, people_section) if view == "apps" else (people_section, apps_section)
    sections = [listed] if filtered else [listed, other, orphaned_section]
    if filtered:
        subtitle += " Only what the filters on the page showed."
    return {"title": "Access audit", "subtitle": subtitle,
            "sections": sections + [{"heading": "Notes", "columns": ["Note"], "rows": [[n] for n in notes]}]}
