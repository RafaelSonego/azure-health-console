"""An app with no Azure role, opened from Secrets' Its roles: the empty page still says what it may do outside Azure
(Microsoft Graph and other APIs). Outside the scope in Browse: its note closes and takes only its own height, and a
group's page (with Who can act on it) opens for a group outside the scope too."""
from html import unescape

from healthconsole.core import eventlog, graph
from tests.page import STATIC, Page
from tests.test_app_identities import SPS, PIPE, _web
from tests.test_app_roles import Tenant

APP_ID = SPS[PIPE]["app_id"]
GRANTED = {PIPE: [{"api": "Microsoft Graph", "kind": "application", "everyone": False, "permission": "User.ReadWrite.All"},
                  {"api": "Microsoft Graph", "kind": "delegated", "everyone": True, "permission": "User.Read"}]}


def test_the_route_finds_the_app_by_its_app_id_and_marks_tenant_wide_writes_yellow(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(graph, "search_service_principals", lambda provider, text: [SPS[PIPE]] if text == APP_ID else [])
    monkeypatch.setattr(graph, "api_permissions", lambda provider, principals: asked.append(principals) or GRANTED)
    audited = []
    monkeypatch.setattr(eventlog, "audit", lambda action, **kw: audited.append((action, kw["kind"], kw.get("detail"))))
    http = _web(Tenant(), tmp_path)
    data = http.post("/api/access/app/permissions", json={"app": {"app_id": APP_ID}}).get_json()
    assert asked == [[PIPE]] and data["name"] == "deploy-pipeline"  # looked up by the service principal, not the app ID
    rows = {r["permission"]: r for r in data["permissions"]}
    assert rows["User.ReadWrite.All"]["status"] and rows["User.ReadWrite.All"]["setting"]
    assert rows["User.Read"]["status"] is None and rows["User.Read"]["identity"] == "deploy-pipeline"
    assert ("access_app_permissions", "sensitive", {"looked_up": "deploy-pipeline", "looked_up_id": PIPE}) in audited
    assert http.post("/api/access/app/permissions", json={"app": {"app_id": "not-a-guid"}}).status_code == 400
    assert http.post("/api/access/app/permissions", json={"app": {"app_id": "00000000-0000-0000-0000-000000000009"}}).status_code == 404


def focused_page(answer):
    page = Page()
    page.run(f"""__answers["POST /api/access/app/permissions"] = {answer};
      state.auditFocus = {{ name: "old-spn", app_id: "{APP_ID}", filter: "{APP_ID}" }};""")
    return page


def test_the_empty_page_reads_the_permissions_once_then_lists_them():
    page = focused_page('{ name: "old-spn", notes: [], permissions: [{ permission: "User.ReadWrite.All", api: "Microsoft Graph",'
                        ' kind: "application", everyone: false, identity: "old-spn", status: "warning" }] }')
    assert "Reading its permissions outside Azure" in page.js("focusPermissionsHtml(state.auditFocus)")
    html = unescape(page.js("focusPermissionsHtml(state.auditFocus)"))
    assert "Permissions outside Azure" in html and "User.ReadWrite.All" in html and "application: as itself" in html
    page.js("focusPermissionsHtml(state.auditFocus)")
    sent = page.js("__sent.filter((s) => s.path.endsWith('/api/access/app/permissions'))")
    assert len(sent) == 1 and sent[0]["method"] == "POST" and APP_ID in sent[0]["body"]  # read once per app


def test_none_granted_says_so_and_a_refusal_says_why():
    none = focused_page('{ name: "old-spn", notes: [], permissions: [] }')
    none.js("focusPermissionsHtml(state.auditFocus)")
    assert "holds no permission outside Azure either" in none.js("focusPermissionsHtml(state.auditFocus)")
    gone = focused_page('{ __status: 404, body: { error: "Microsoft Graph doesn\'t have that app" } }')
    gone.js("focusPermissionsHtml(state.auditFocus)")
    assert "couldn't be read: Microsoft Graph doesn't have that app" in unescape(gone.js("focusPermissionsHtml(state.auditFocus)"))


def test_the_outside_scope_note_closes_until_the_next_resource_outside_it():
    page = Page()
    sub = "11111111-1111-1111-1111-111111111111"
    page.run(f"""state.subscriptions = [{{ id: "{sub}", name: "qa-sub" }}];
      state.target = {{ kind: "resource", id: "/subscriptions/{sub}/resourceGroups/rg-a/providers/x/y/fn", name: "fn" }};
      state.outside = {{ sub: "{sub}", rg: "rg-a", name: "fn", shown: true }}; renderPlace();""")
    assert not page.js('$("browse-outside").classList.contains("hidden")') and 'data-outside="close"' in page.js('$("browse-outside").innerHTML')
    page.run('__fire($("browse-outside"), "[data-outside]", { outside: "close" });')
    assert page.js('$("browse-outside").classList.contains("hidden")')
    page.run('state.outside = { ...state.outside, closed: undefined, name: "other" }; renderPlace();')  # another resource
    assert not page.js('$("browse-outside").classList.contains("hidden")')


def test_the_outside_note_takes_its_own_height_not_the_lists():
    css = (STATIC / "style.css").read_text()
    assert ".pickers:has(> .outside-bar:not(.hidden)) { grid-template-rows: auto 1fr; }" in css


def test_the_group_page_button_opens_a_group_outside_the_scope_with_who_can_act_on_it():
    page = Page()
    sub, other = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    page.run(f"""state.subscriptions = [{{ id: "{sub}", name: "dev-sub" }}, {{ id: "{other}", name: "stage-sub" }}];
      state.applied = {{ subs: new Set(["{sub}"]), groupSel: new Set(), tags: {{}}, allGroups: [], narrowed: false,
        groupRows: [{{ subscription_id: "{sub}", name: "shop-rg" }}] }};
      state.outside = {{ sub: "{other}", rg: "Data-Stage-RG", name: "Data-Stage-RG", shown: true }};""")
    assert page.js(f'groupAtKey("{sub}/SHOP-RG")') == {"subscription_id": sub, "name": "shop-rg"}
    assert page.js(f'groupAtKey("{other}/data-stage-rg")') == {"subscription_id": other, "name": "Data-Stage-RG", "outside": True}
    page.run(f'__fire($("summary"), "[data-group-page]", {{ groupPage: "{other}/Data-Stage-RG" }});')
    assert page.js("state.groupSummary") == f"{other}/data-stage-rg"  # the button used to do nothing here
    html = page.js('$("group-summary").innerHTML')
    assert "outside the current scope" in html and f'data-holders="/subscriptions/{other}/resourceGroups/Data-Stage-RG"' in html


def holders(page, **pick):
    people = [{"id": f"0000000{n}-0000-0000-0000-000000000000", "name": name, "kind": kind, "kind_label": label, "app_id": "",
               "roles": [{"role": role, "level": level, "scope_kind": "this resource"}]}
              for n, (name, kind, label, role, level) in enumerate([
                  ("deploy-app", "app", "App", "Owner", "manage_access"),
                  ("jobs-func", "managed_identity_system", "Managed identity", "Reader", "reads"),
                  ("ops-team", "group", "Group", "Reader", "reads")])]
    data = {"target": "resource group", "identities": people, "labels": {"manage_access": "Manages access", "reads": "Only reads"}}
    return unescape(page.call("roleHoldersHtml", data, pick))


def test_who_can_act_on_it_filters_by_kind_and_widest_access_and_each_pick_counts_with_the_others():
    page = Page()
    everyone = holders(page)
    assert "all kinds (3)" in everyone and ">Managed identity (1)<" in everyone and ">Only reads (2)<" in everyone
    assert 'data-shown="10" data-step="25"' in everyone and "data-nofilter" in everyone  # 10 first; no second filter box
    reads = holders(page, level="reads")
    assert "jobs-func" in reads and "ops-team" in reads and "deploy-app" not in reads
    assert ">Group (1)<" in reads and ">App (0)<" in reads and ">Reader (2)<" in reads  # counts follow the other picks
    groups = holders(page, level="reads", kind="Group")
    assert "ops-team" in groups and "jobs-func" not in groups
    found = holders(page, text="deploy")
    assert ">Owner (1)<" in found and ">Reader (0)<" in found  # every role stays listed, at 0 when the search rules it out


def test_a_holder_with_many_roles_shows_three_then_the_rest_folded():
    page = Page()
    roles = [{"role": f"Role {n}", "level": "reads", "scope_kind": "this resource"} for n in range(5)]
    html = unescape(page.call("holderRolesHtml", roles))
    assert html.index("Role 2") < html.index("<details") < html.index("Role 3") and "+2 more roles" in html
    assert "<details" not in page.call("holderRolesHtml", roles[:3])
