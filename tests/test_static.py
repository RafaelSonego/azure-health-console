import re
from collections import Counter
from pathlib import Path

from healthconsole.web import SCRIPTS

STATIC = Path(__file__).resolve().parents[1] / "healthconsole" / "web" / "static"
TEMPLATES = STATIC.parent / "templates"
TOP_LEVEL = re.compile(r"^(?:async\s+)?function\s+([\w$]+)|^(?:const|let|class)\s+([\w$]+)", re.M)


def app_js():
    """The page's script: every file in load order, as one text."""
    return "".join((STATIC / name).read_text() for name in SCRIPTS)


def test_every_script_file_is_loaded_and_each_runs_strict():
    on_disk = {f"js/{f.name}" for f in (STATIC / "js").glob("*.js")}
    assert on_disk == set(SCRIPTS), f"not loaded: {on_disk - set(SCRIPTS)}; missing: {set(SCRIPTS) - on_disk}"
    assert all((STATIC / name).read_text().startswith('"use strict";') for name in SCRIPTS)


def test_load_time_calls_only_use_what_an_earlier_file_declares():
    # A bare top-level call, or a handler passed by name, runs while the files load: across files nothing is hoisted.
    declared_in = {}
    for i, name in enumerate(SCRIPTS):
        for found in top_level_names((STATIC / name).read_text()):
            declared_in.setdefault(found, i)
    late = []
    for i, name in enumerate(SCRIPTS):
        for line in (STATIC / name).read_text().splitlines():
            used = re.findall(r"^([A-Za-z_$][\w$]*)\(", line) + re.findall(r'^\S.*addEventListener\("[\w-]+", ([A-Za-z_$][\w$]*)\)', line)
            late += [f"{name}: {u}" for u in used if declared_in.get(u, -1) > i]
    assert not late, f"used at load before its file has loaded: {late}"


def top_level_names(source):
    return [a or b for a, b in TOP_LEVEL.findall(source)]


def test_no_top_level_name_declared_twice():
    twice = sorted(name for name, count in Counter(top_level_names(app_js())).items() if count > 1)
    assert not twice, f"declared more than once in app.js (the last one silently wins): {twice}"


def test_finds_a_repeated_function():
    assert top_level_names("function ago(a) {}\nconst x = 1;\nasync function ago(b) {}\n") == ["ago", "x", "ago"]


def test_page_asks_for_versioned_files_its_script_still_finds():
    from flask import Flask

    from healthconsole.core import config
    from healthconsole.web import create_blueprint
    from tests.conftest import FakeClient
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant=None: FakeClient(), config.load("/nonexistent"), authorize=lambda: None))
    page = app.test_client().get("/").get_data(as_text=True)
    sources = re.findall(r'(?:src|href)="([^"]*static/(?:js/[\w-]+\.js|style\.css)[^"]*)"', page)
    assert len(sources) == len(SCRIPTS) + 1 and all(re.search(r"\?v=\d+$", s) for s in sources)
    scripts = [s.split("static/")[1].split("?")[0] for s in sources if "/js/" in s]
    assert scripts == SCRIPTS  # in load order: a file may use at load only what an earlier one declares
    # BASE is cut from the first script's own address: the page's root, wherever the blueprint is mounted
    assert 'const BASE = document.currentScript.src.replace(/static\\/js\\/[^/]*$/, "");' in (STATIC / SCRIPTS[0]).read_text()


def test_portal_links_in_the_page_get_the_tenant():
    html = (TEMPLATES / "index.html").read_text()
    links = re.findall(r'<a [^>]*href="https://portal\.azure\.com/#[^"]*"[^>]*>', html)
    assert links and all("data-portal=" in a for a in links)  # applyContext fills in #@tenant from data-portal
    assert "tenantPortal(data.activate_url)" in app_js()


def test_functions_that_pass_kind_to_tool_params_define_it():
    bodies = re.findall(r"^(?:async )?function (\w+)\(([^)]*)\)(.*?)^\}", app_js(), re.S | re.M)
    defines = re.compile(r"\b(?:const|let)\s+kind\b|\bfor \((?:const|let) kind of\b")
    missing = [name for name, params, body in bodies
               if "toolParams(kind" in body and not re.search(r"\bkind\b", params) and not defines.search(body)]
    assert bodies and not missing, f"kind is never defined in: {missing}"


def test_every_setting_section_is_drawn_on_the_settings_page():
    import re
    from healthconsole.core import config
    js = app_js()
    pane_of = dict(re.findall(r'(\w+): "(\w+)"', re.search(r"const PANE_OF = \{([^}]*)\}", js).group(1)))
    drawn = set(re.findall(r'\["(\w+)", "[^"]*"[,\]]', re.search(r"const THRESHOLD_SECTIONS = \[(.*?)\];", js, re.S).group(1)))
    sections = {section for section, _key, _kind, _help in config.SCHEMA if section}
    assert sections <= set(pane_of), f"no pane: {sections - set(pane_of)}"
    missing = {s for s in sections if pane_of[s] == "thresholds"} - drawn
    assert not missing, f"in the Thresholds pane but never drawn: {missing}"


def test_every_built_link_goes_through_safe_href():
    js = app_js()
    unchecked = [m.group(0) for m in re.finditer(r'href="\$\{(?!safeHref\()[^}]*\}', js)]
    assert not unchecked or unchecked == ['href="${url}'], unchecked  # inlineMarkdown's own link only takes https?://
    assert "safeHref(url)) window.open(url" in js  # the ServiceNow sign-in address too



def test_nothing_reaches_the_api_without_the_launch_key_header():
    js, html = app_js(), (TEMPLATES / "index.html").read_text()
    assert "sendBeacon" not in js  # a beacon can't carry a header
    assert not re.search(r'href="(?:\$\{[^}]*BASE[^}]*\})?api/', js + html)  # a plain link can't either
    assert not re.search(r"window\.open\((?!\"\")", js.replace('window.open(url, "_blank", "noopener");', ""))
    assert "headers.set(LAUNCH_HEADER, key)" in js and 'LAUNCH_HEADER = "X-AHC-Key"' in js


def test_list_settings_are_compared_by_their_contents():
    js = app_js()
    body = re.search(r"^function settingsChanges\(\) \{(.*?)^\}", js, re.S | re.M).group(1)
    assert "!sameSetting(now, field.value)" in body and "now !== field.value" not in body  # else a list stays unsaved


def test_the_folded_browse_strip_says_what_it_hides():
    js, html = app_js(), (TEMPLATES / "index.html").read_text()
    assert 'id="pane-unfold-count"' in html and 'id="pane-unfold-filter"' in html
    describe = re.search(r"const describe = \(\) => \{(.*?)\n  \};", js, re.S).group(1)
    assert '$("rg-count").textContent' in describe and '$("rg-filter").value' in describe
    assert 'observe($("rg-count")' in js and '$("rg-filter").addEventListener("input", describe)' in js


def test_every_partial_result_note_can_be_closed():
    js = app_js()
    assert ".observe(document.body, { childList: true, subtree: true })" in js  # notes drawn later get the × too
    assert "closedNotices.has(key)" in js and "closedNotices.add(note.dataset.noticeKey)" in js
    assert js.count('class="notice partial"') >= 20  # the notes it covers keep the class it looks for


def test_investigate_counts_say_their_window_next_to_most_recent():
    js = app_js()
    assert '"Failed with it"' not in js and '"Last failure"' not in js
    assert js.count("in the ${invSpan()}") >= 4 and "of all failures" in js and "most recent <strong>${esc(ago(r.last_seen))}" in js


def test_investigate_keeps_a_trail_and_folds_step_two_when_going_deeper():
    js, html = app_js(), (TEMPLATES / "index.html").read_text()
    assert 'id="inv-trail"' in html and "data-inv-unfold" in html
    step = re.search(r"^function invStep\(id, html\) \{(.*?)^\}", js, re.S | re.M).group(1)
    assert "renderInvTrail()" in step  # every step that opens updates the trail
    assert 'invCameFrom(b); loadInvSamples(' in js and re.search(r"invCameFrom\(b\);\s*invFollowedSample\(b\);\s*showInvSub", js)
    loader = re.search(r"^async function loadInvOperations\(\) \{(.*?)^\}", js, re.S | re.M).group(1)
    assert "inv.picked = null" in loader and '"collapsed"' in loader  # a new app starts unfolded


def test_a_component_with_many_apps_lists_a_few_and_stays_filterable():
    js = app_js()
    body = re.search(r"^function invAppsHtml\(c\) \{(.*?)^\}", js, re.S | re.M).group(1)
    assert "names.slice(0, INV_REPORTERS_SHOWN)" in body and "more</span>" in body
    assert "<span hidden>" in body  # the rest stay in the row's text, which the list filter searches


def test_a_followed_sample_folds_its_list_and_the_way_back_is_on_both_steps():
    js, html = app_js(), (TEMPLATES / "index.html").read_text()
    assert html.count("data-inv-back-samples") == 2  # step 3's folded heading and step 4's heading
    followed = re.search(r"^function invFollowedSample\(button\) \{(.*?)^\}", js, re.S | re.M).group(1)
    assert '"collapsed"' in followed and "inv.followedTraces" in followed and "FOLLOWED_HTML" in followed
    assert """const FOLLOWED_HTML = '<span class="seen-mark">✓ followed</span>';""" in js  # shared with What's wrong now
    assert "inv.followedTraces || new Set()).has(r.trace_id)" in js  # marks survive the list being drawn again


def test_step_one_lists_what_needs_a_look_and_finds_any_component_by_name():
    js, html = app_js(), (TEMPLATES / "index.html").read_text()
    assert 'id="inv-app-find"' in html and "Pick the app" in html and "Which app is failing?" not in html
    assert "const invNeedsLook = (c) => Boolean(c.status);" in js  # Triage's rule: the two pages list the same
    shown = re.search(r"^function invAppsShown\(all\) \{(.*?)^\}", js, re.S | re.M).group(1)
    assert "invReporters(c)" in shown and "inv.appsAll ? all" in shown
    assert 'list.dataset.nofilter = ""' in js  # one search box on that list, not two



def test_a_components_status_says_why_with_the_setting_behind_it():
    js = app_js()
    assert js.count("${aiWhyHtml(c)}") == 2  # Investigate's list and the resource page's App Insights panel
    from healthconsole.core.explore import appinsights
    linked = re.search(r"AI_CAUSE_SETTINGS = \{(.*?)\};", js, re.S).group(1)
    causes = dict(re.findall(r'(\w+): "appinsights\.(\w+)"', linked))
    found = appinsights.verdict({"requests/count": (100, 100), "requests/failed": (30, 1), "exceptions/count": (40, 1)})
    assert set(found[2]) <= set(causes) and set(causes.values()) == set(appinsights.RULES) - {"critical_failed_min"}  # its pair, critical_rate_percent, links
    why = js.split("function aiWhyHtml")[1].split("\n}\n")[0]
    assert "settingLink(names, " in why and ".map((cause) => settingLink" not in why  # one link for every reason, not one each
    opener = js.split("async function openSetting")[1].split("\n}\n")[0]
    assert 'list.forEach((n) => spotlight(' in opener  # and Settings outlines each setting behind it


def test_sign_in_offers_a_tenant_and_each_skipped_tenant_its_own_button():
    js = (STATIC / "js" / "signin.js").read_text()
    assert 'id="signin-screen-tenant"' in js and "renderSignInControls(box, field.value.trim())" in js
    assert 'data-signin-tenant="${esc(t.id)}"' in js and "[data-signin-tenant], [data-signin-continue]" in js
    assert "skippedHtml(data, output)" in js


def test_no_error_report_is_sent_once_the_launch_key_is_refused():
    js = (STATIC / "js" / "core.js").read_text()
    assert "launchKeyRefused = true;" in js and "if (launchKeyRefused || pageErrorsSent.has(key)" in js


def test_sign_out_is_its_own_menu_item_and_the_switch_panel_only_signs_in():
    html, js = (TEMPLATES / "index.html").read_text(), (STATIC / "js" / "signin.js").read_text()
    assert 'id="signout-menu"' in html and 'id="signout-account"' in html and "Switch account or tenant" in html
    assert '$("signout-menu").addEventListener("click"' in js and "signout-run" not in js
    assert "#signout-menu" in (STATIC / "js" / "boot.js").read_text()  # the menu closes when it's picked


def test_panes_turns_off_every_horizontal_scroll_box_around_tables():
    """A box with overflow-x: auto is a scroll container: Panes' sticky table headers (top: --head-h) would stick
    inside it, under the first rows, instead of under the view's header."""
    css = (STATIC / "style.css").read_text()
    boxes = re.search(r"\n([^\n{]*#inv-apps-out[^\n{]*)\{ overflow-x: auto; \}", css).group(1)
    panes = re.search(r"body\.layout-panes :is\(([^)]*)\) \{\s*overflow-x: visible;", css).group(1)
    turned_off = {p.strip() for p in panes.split(",")}
    assert {b.strip() for b in boxes.split(",")} <= turned_off
    # Azure's detector text (.md) and every section's body hold tables too, each in a rule of its own.
    for box in (".md", ".section-body"):
        assert re.search(rf"\n{re.escape(box)} \{{[^}}]*overflow-x: auto", css), box
        assert box in turned_off, box


def test_panes_never_scrolls_the_window():
    """Scripts' scrollIntoView still scrolls an overflow: hidden window, and Browse's min-height made the page taller than
    a short window: the Service Health banner scrolled off, or slid left. The body clips to the window instead."""
    css = (STATIC / "style.css").read_text()
    assert "html:has(> body.layout-panes) { overflow: hidden; }" in css
    assert "body.layout-panes { overflow: clip; height: 100dvh; }" in css
    assert re.search(r"\n\.layout \{[^}]*min-height: 420px", css)  # classic keeps it; panes drops it
    assert "body.layout-panes .layout { min-height: 0; }" in css


def test_a_resource_header_is_two_rows_and_its_tabs_pin_under_it_in_panes():
    """The header took a quarter of the window and Panes slid the tabs under it: where you are and when it was checked
    share a row, the name shares one with the actions, and the tabs stay pinned with lists' headers under them."""
    html = (STATIC.parent / "templates" / "index.html").read_text()
    rows = re.findall(r'<div class="head-row">(.*?)\n    </div>\n', html, re.S)
    assert 'id="crumbs"' in rows[0] and 'id="summary"' in rows[0]
    assert 'id="res-title"' in rows[1] and 'id="rerun"' in rows[1] and 'id="res-portal"' in rows[1]
    css = (STATIC / "style.css").read_text()
    assert re.search(r"body\.layout-panes #detail \.tabs \{ position: sticky; top: calc\(var\(--head-h", css)
    for pinned in ("table thead th", ".tab-tools"):
        assert f"body.layout-panes #detail {pinned} {{ top: calc(var(--head-h, 0px) + var(--tabs-h, 0px)); }}" in css
    assert 'pinUnder($("detail").querySelector(".tabs"), $("detail"), "--tabs-h")' in (STATIC / "js" / "resource-tabs.js").read_text()


def test_search_results_open_over_every_pinned_header():
    """The search box's results drop over the page: a sticky header at the same z-index, later in the page, hid them."""
    css = (STATIC / "style.css").read_text()
    search = int(re.search(r"\n\.search-results \{[^}]*z-index: (\d+)", css).group(1))
    sticky = [(rule, int(z)) for rule, z in re.findall(r"([^{}\n]*)\{[^}]*position: sticky;[^}]*z-index: (\d+)", css)]
    assert sticky
    for rule, z in sticky:
        assert z < search, rule


def test_the_alerts_history_scrolls_in_every_layout():
    """The Alerts bar is pinned above the panes and Panes never scrolls the page, so its list scrolls on its own."""
    css = (STATIC / "style.css").read_text()
    assert re.search(r"\n\.alert-list \{[^}]*max-height: 40vh; overflow: auto;", css)
    for rule in re.findall(r"body\.layout-panes [^{]*\{[^}]*\}", css):
        if "overflow: visible" in rule or "max-height: none" in rule:
            assert ".alert-list" not in rule, rule


def test_a_subscription_matches_by_id_only_from_a_guid_block():
    """Typing a few characters matches the names you see; an ID (hidden) matches from 8 characters, and says so."""
    js = (STATIC / "js" / "scope.js").read_text()
    assert "const SUB_ID_MIN = 8;" in js and "s.id.includes(filter)" not in js
    assert 'title="Matched by its subscription ID"' in js


def test_a_cluster_s_overview_has_one_list_and_folds_fine_signals():
    """AKS Overview: what's wrong in the cluster is in Needs attention, once, from the Nodes read; the Signals table is open only when one needs attention."""
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    nodes = (STATIC / "js" / "aks-nodes.js").read_text()
    assert "The cluster now" not in tabs + nodes and tabs.index('id="ov-cluster-fine"') < tabs.index('class="attn-list"') < tabs.index('id="ov-cluster-notes"')
    assert "renderClusterAttention(node)" in tabs and 'exploreGet("nodes", node)' in nodes.split("async function renderClusterAttention")[1][:260]
    css = (STATIC / "style.css").read_text()  # several reads fill the list: red is first whichever came last
    # Needs attention has its row to itself; what isn't an error comes after the signals.
    assert ".ov-wide { grid-column: 1 / -1; }" in css
    order = [tabs.index(x) for x in ('class="attn-list"', 'id="ov-runs-on"', 'class="ov-signals"', "accessHereSlot(node.id)", 'id="ov-security"', 'id="ov-elsewhere"')]
    assert order == sorted(order)
    assert ".attn-list .attn-row:has(> .pill.critical) { order: 1; }" in css and ".attn-list .attn-row { order: 2;" in css
    assert '<details class="ov-signals"${attention.length ? " open" : ""}>' in tabs


def test_a_cluster_shows_each_fact_once():
    """OOM kills and warning events are one list each with the sources that saw them (no "Also from" tables). Nodes
    keeps 1.6.0's pool table and links to Workloads → Capacity, which says why each pool is flagged, with Top
    consumers; a cluster has its Scaling tab."""
    sections = (STATIC / "js" / "sections.js").read_text()
    workloads = (STATIC / "js" / "aks-problems.js").read_text()
    explore = (STATIC / "js" / "explore.js").read_text()
    nodes = (STATIC / "js" / "aks-nodes.js").read_text()
    assert "Also from" not in sections and "poolsTable(k.pools" in sections and '["capacity", "Capacity"]' in sections
    assert "poolWhyHtml(k.pools || [], k.pool_workloads, k.pool_requests_warn)" in sections
    assert "poolWhyHtml(" not in nodes.split("function tabNodes")[1] and "topConsumersHtml" not in nodes
    assert 'JSON.stringify({ tab: "workloads", sub: "capacity" })' in nodes
    assert workloads.count('...(by ? ["Seen by"] : [])') == 2 and 'list.innerHTML = merged.length ? oomByWorkloadHtml(merged' in workloads
    assert 'list.innerHTML = merged.length ? warningEventsTable(merged, key)' in workloads
    assert '["scaling", "Scaling"]' in explore and "n.type !== AKS_TYPE" not in explore


def test_a_resource_s_identities_and_roles_are_on_details_with_one_line_on_overview():
    """Configuration, not health: Details lists every identity (system, user-assigned, kubelet) and its roles; Overview
    counts them in one line from the same cached read, or shows the list when the persona hides Details."""
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    assert tabs.count('exploreGet("identity-roles", node)') == 2 and "rolesHeldHtml" not in tabs
    assert '<div id="details-roles">' in tabs and '<div id="ov-roles"></div>' in tabs
    assert 'if (!personaTabs(allTabs()).some(([key]) => key === "details")) { box.innerHTML = identityRolesHtml(data); return; }' in tabs


def test_every_way_into_a_workload_opens_its_page_and_back_returns_to_the_list():
    """Workloads: lists, then one workload's page in their place, then back (as Investigate). The text-filter jump,
    the Open bar and the panel under the toolbar are gone; details › opens the page on Pods & events."""
    sections = (STATIC / "js" / "sections.js").read_text()
    workloads = (STATIC / "js" / "aks-workloads.js").read_text()
    assert 'openWorkloadPage(body, node, JSON.parse(workload.dataset.workload), { row: workload.closest("tr") })' in sections
    assert 'openWorkloadPage(body, node, JSON.parse(more.dataset.evidence), { view: "pods", row: more.closest("tr") })' in sections
    assert 'openWorkloadPage(body, node, { namespace: w.namespace, kind: w.kind, workload: w.name }, { from: "Go to workload" })' in workloads
    assert "filter.value = more.dataset.evidence" not in sections and "openPanelBar" not in workloads and "aks-go-out" not in sections
    assert 'class="aks-lists"' in sections and 'class="wl-page hidden"' in sections and 'class="trail wl-trail hidden"' in sections
    assert "openWorkload(page.querySelector(\".wl-page-body\"), page.querySelector(\".wl-page-head\"), node.id, target, view, !view)" in workloads


def test_where_you_were_is_kept_only_with_remember_views_and_a_new_resource_starts_fresh():
    core, tabs = (STATIC / "js" / "core.js").read_text(), (STATIC / "js" / "resource-tabs.js").read_text()
    for key in ("ahc.aksSub", "ahc.wlView", "ahc.aksParts"):
        assert f'"{key}"' in core.split("const VIEW_KEYS")[1].split("\n")[0]
    assert "const inMemory = (key) => VIEW_KEYS.has(key) && !state.rememberViews;" in core
    assert "forgetViews();" in tabs.split("if (state.detailNode !== node.id)")[1][:300]
    assert '<h5 class="ov-sub">${esc(activityTitle())}' in tabs and "Recent events" not in tabs


def test_a_section_s_header_counts_what_later_reads_add():
    """OOM kills and warning events from a monitoring tool arrive after the page is drawn: the header must count them
    (it read "none" above New Relic's kills), and What's wrong now must count every kill, not the rows listed."""
    sections, workloads = (STATIC / "js" / "sections.js").read_text(), (STATIC / "js" / "aks-problems.js").read_text()
    assert 'setPartCount(body, "ev-oom", ev.oomBase.length + extra.extra)' in sections
    assert 'setPartCount(body, "ev-events", ev.eventRows.length + extra.extra)' in sections
    assert "mergeMonitorOom(problems, extra.rows, extra.label, extra.byWorkload)" in sections
    assert "for (const r of byWorkload || rows)" in workloads


def test_every_investigate_section_folds_and_is_read_through_one_gate():
    js, html = app_js(), (TEMPLATES / "index.html").read_text()
    parts = dict(re.findall(r'<details class="inv-part" id="([^"]+)" data-part="([^"]+)" open>', html))
    gate = dict((pid, key) for key, pid in re.findall(r'(\w+): "(inv-\w+-part)"', re.search(r"const INV_PARTS = \{[^}]*\}", js).group(0)))
    assert parts == gate and len(parts) == 5 and 'data-inv-parts="open"' in html and 'data-inv-parts="close"' in html
    body = re.search(r"async function loadInvOperations\(\) \{(.*?)\n\}", js, re.S).group(1)
    assert all(f'invPart("{key}"' in body for key in parts.values()) and not re.search(r"\n  loadInv\w+\(", body)


def test_no_caller_escapes_fmt_twice():
    assert "esc(fmt(" not in app_js()  # fmt escapes already (test_page_logic): twice would show &amp; on the page


def test_every_configuration_tab_is_in_the_list_not_in_a_comment():
    """A trailing comment once swallowed Diagnostics and Vulnerabilities from CONFIG_TABS on every resource."""
    explore = (STATIC / "js" / "explore.js").read_text()
    line = next(l for l in explore.splitlines() if l.startswith("const CONFIG_TABS"))
    code = line.split("//")[0]
    for tab in ('["diagnostics", "Diagnostics"]', '["vulnerabilities", "Vulnerabilities"]', '["details", "Details"]'):
        assert tab in code


def test_an_app_box_in_the_graph_opens_the_audit_not_a_resource():
    """App boxes carry data-id for focus highlighting, but no resource is behind them: Browse must not open one."""
    browse = (STATIC / "js" / "browse.js").read_text()
    assert 'if (!hit || hit.dataset.gotoAudit) return;' in browse
    audit = (STATIC / "js" / "audit.js").read_text()
    assert 'closest("[data-goto-audit]")' in audit and 'state.secSub = "audit"' in audit
    index = (STATIC.parent / "templates" / "index.html").read_text()
    assert 'data-audit-view="apps"' in index and 'id="audit-kind"' in index and 'id="audit-broad"' in index


def test_app_rows_in_secrets_and_the_audit_open_its_roles_across_the_tenant():
    js = {name: (STATIC / "js" / f"{name}.js").read_text() for name in ("audit", "secrets", "user-access")}
    assert "data-app-roles=" in js["audit"] and "app_id: entry.app_id" in js["audit"]  # inside Show, not a second row button
    assert "all its roles</button>" not in js["audit"] and "data-audit-unfocus" in js["audit"]
    assert '"audit-sub", "audit-rg"]) $(id).value = "";  // all its roles' in js["audit"]  # the jump clears every other filter
    assert "data-app-roles=" in js["secrets"] and "app_id: r.app_id" in js["secrets"]  # Secrets knows only the app ID
    assert 'closest("[data-app-roles]")' in js["audit"] and '$("audit-where").value = "tenant"' in js["audit"]
    assert 'api("api/app-roles/apps"' in js["audit"] and "data-check-app" not in js["user-access"]
    assert 'api("api/access/app"' in js["user-access"] and "!user.isApp && !scope.subscriptions.length" in js["user-access"]
    index = (STATIC.parent / "templates" / "index.html").read_text()
    assert '<select id="secrets-which" aria-label="Which app registrations"><option value="role">' in index  # no scan-only "all"
    assert '<option value="all">all in the tenant</option>' in index
    assert '<option value="tenant">whole tenant</option>' in index
    assert '>Role given on <select id="audit-type"' in index and '<option value="">any kind of resource</option>' in index
    assert "data-audit-more" in js["audit"] and "apps.slice(0, state.auditAppsLimit)" in js["audit"]  # nothing hidden unsaid
    assert "(itself || `${it.scope_label} ${it.scope}`.toLowerCase().includes(text))" in js["audit"]  # a resource finds its holders
    assert 'id="audit-sub"' in index and '<select id="audit-rg" aria-label="Only roles given on this resource group or inside it" disabled>' in index
    assert "fillAuditPlaces(auditAppBase)" in js["audit"] and "fillAuditPlaces(auditPeopleBase)" in js["audit"]  # both views
    assert 'api("api/secrets/tenant-apps"' in js["secrets"] and "SECRETS_SHOWN" in js["secrets"]


def test_filter_bars_are_boxed_and_only_hold_filters():
    """Each list's filters sit in one `.filters` box; toolbars with Refresh/Run and query forms stay plain."""
    index = (TEMPLATES / "index.html").read_text()
    bars = re.findall(r'<div class="table-tools([^"]*)"[^>]*>(.{0,300})', index, re.S)
    boxed = {first for cls, first in bars if " filters" in cls}
    for anchor in ("data-sec-sev", 'id="vuln-search"', 'In scope: assigned on the scope', 'id="secrets-filter"', 'id="network-filter"',
                   'id="sn-filter-text"', 'id="mon-filter-text"', 'id="pim-filter"'):
        assert any(anchor in first for first in boxed), anchor
    assert not any(b in first for first in boxed for b in ("sec-refresh", "readiness-", "needs-", "inv-search-app", "Group by"))
    assert '<div class="table-tools filters vuln-filters" data-no-clear>' in index  # it has its own Show everything
    js = {name: (STATIC / "js" / f"{name}.js").read_text() for name in ("aks-nodes", "user-access", "resource-tabs", "filters")}
    assert '"table-tools filters"><input id="nodes-filter"' in js["aks-nodes"]
    assert '"table-tools filters"><input type="search" data-holders-text' in js["resource-tabs"]
    assert js["user-access"].count('<select id="user-order" data-not-filter>') == 2  # an order, not a filter
    assert 'dispatchEvent(new Event("input"' in js["filters"] and 'dispatchEvent(new Event("change"' in js["filters"]
    assert ".filters .filter-on" not in js["filters"] and ".filters select.filter-on" in (STATIC / "style.css").read_text()


def test_people_and_apps_filter_counts_follow_the_other_filters():
    """Each Role/Group/Type option counts what it would show with the other picks; ruled-out values stay at 0."""
    audit = (STATIC / "js" / "audit.js").read_text()
    assert "function fillAuditPicks" not in audit and "function fillAuditAppPicks" not in audit  # one shared filler
    assert audit.count("fillAuditFacets(") == 3  # declared, Apps, People
    assert 'fillAuditFacets(r.people, auditPeopleBase, [["audit-role", "role", "all roles"], ["audit-group", "via", "all groups"]' in audit
    assert "for (const e of entries) for (const name of names(e)) if (name) holders.set(name, 0);" in audit
    assert 'const role = pick("audit-role"), group = pick("audit-group"), type = pick("audit-type");' in audit


def test_a_person_s_widest_access_follows_the_roles_shown_and_says_when_all_roles_reach_further():
    audit = (STATIC / "js" / "audit.js").read_text()
    assert "return { ...p, index: i, items, level, overall: p.level };" in audit
    assert "with all roles</div>` : \"\"}" in audit and "p.overall !== p.level" in audit
    assert "AUDIT_ORDER.filter((k) => s.levels[k])" not in audit  # People's counters count the filtered list, as Apps' do
    assert "fillAuditFacets(r.people, auditPeopleBase," in audit and "fillAuditPlaces(auditPeopleBase)" in audit


def test_the_audit_bar_starts_with_where_it_s_assigned():
    index = (TEMPLATES / "index.html").read_text()
    order = ["audit-where", "audit-sub", "audit-rg", "audit-role", "audit-guests", "audit-filter"]  # where first, the text box last
    assert [index.index(f'id="{i}"') for i in order] == sorted(index.index(f'id="{i}"') for i in order)


def test_a_long_filter_dropdown_gets_a_search_box_over_the_real_select():
    """The <select> stays the source of truth: the picker sets it and fires input+change, so filters and Clear work as is."""
    js = (STATIC / "js" / "filters.js").read_text()
    assert "const PICK_MIN = 15;" in js and 'bar.querySelectorAll("select").forEach(syncPicker);' in js
    assert "select.selectedIndex = index;" in js and 'select.dispatchEvent(new Event("change", { bubbles: true }));' in js
    assert "words.every((w) => o.textContent.toLowerCase().includes(w))" in js  # anywhere in the name, every word
    assert "return [options[0], ...options.slice(1)" in js  # "all …" always on top
    assert "scrollIntoView" not in js  # the list scrolls itself; a page scroll closes the panel
    css = (STATIC / "style.css").read_text()
    assert ".pick-native { display: none !important; }" in css and ".filters .pick-button.filter-on" in css


def test_an_audit_role_opens_its_resource_or_group_in_browse():
    audit = (STATIC / "js" / "audit.js").read_text()
    assert audit.count("${auditOpenHtml(it.scope)}") == 2  # People's and Apps' Show tables
    assert '{ kind: "resource", id: parts.slice(0, 9).join("/"), name: parts[8] }' in audit  # a sub-resource opens its parent
    assert '{ kind: "group", group: `${parts[2]}/${parts[4]}`, name: parts[4] }' in audit
    assert 'if (browse) { openResource(JSON.parse(browse.dataset.open)); return; }' in audit


def test_the_secrets_switch_counts_what_the_cards_count():
    js = (STATIC / "js" / "secrets.js").read_text()
    assert "rows = needing(result.rows.filter((r) => isAppRow(r) === apps && secretsWhich(r)))" in js  # Show's pick applies
    assert "(includeOld || !isLongExpired(r)) && [\"critical\", \"warning\"].includes(r.status)" in js  # so does the 90-days box
    assert "const n = apps ? new Set(rows.map((r) => r.app_id)).size : rows.length;" in js  # apps counted as apps, like Show
    assert 'const appsText = (n) => `${fmt(n)} ${appWord(n)}`;' in js and '"Secrets & certificates that need action"' in js


def test_show_counts_only_the_apps_the_list_would_show():
    """Card picked, 90-days box and text all apply: an option whose apps are all hidden reads (0)."""
    js = (STATIC / "js" / "secrets.js").read_text()
    assert "const listed = (r) => (includeOld || !isLongExpired(r)) && wanted.includes(secretBucket(r))" in js
    assert "appsListed(s.result.rows.filter((r) => secretsWhich(r, option.value)))" in js and "appsListed(loaded.rows)" in js
    assert "const rows = sortedSecrets(visible.filter(listed));" in js  # the list and the counts share one rule


def test_an_app_s_roles_jump_says_where_it_came_from_and_goes_back():
    audit = (STATIC / "js" / "audit.js").read_text()
    assert "state.auditFocus = { name: app.name, id: app.id, app_id: app.app_id, filter: $(\"audit-filter\").value, from };" in audit
    assert "← Back to ${esc(f.from.label)}</button>" in audit and ">Show every app</button>" in audit
    assert "Back to the full list" not in audit  # one "back", and it goes where you came from
    assert "if (from.view) { showView(from.view); return; }" in audit


def test_an_app_with_no_role_still_gets_the_way_back():
    audit = (STATIC / "js" / "audit.js").read_text()
    empty = audit.index("!apps.length && focus ? `${focus}")
    assert empty < audit.index("'<p class=\"muted\">Nothing matches the filters.</p>'")  # the bar comes before the generic empty line
    assert "holds no Azure role you can read," in audit


def test_who_can_act_on_it_links_each_app_to_its_roles_and_back_to_the_resource():
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    assert 'data-app-roles="${esc(JSON.stringify({ id: i.id, app_id: i.app_id, name: i.name }))}"' in tabs
    audit = (STATIC / "js" / "audit.js").read_text()
    assert 'state.exploreNode ? state.exploreNode.name : ""' in audit and 'if (label) return { view: "browse", label };' in audit


def test_a_vault_lists_what_needs_action_and_folds_the_rest_on_overview_and_details():
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    assert tabs.count("vaultExpiryHtml(s, node)") == 1  # listed once, on Overview
    assert "data.sections.filter((s) => !isVaultExpiry(s))" in tabs and 'data-goto-tab="overview">Overview</button>' in tabs
    assert 'urgent = items.filter((f) => ["critical", "warning"].includes(f.status))' in tabs
    assert '<details class="more"><summary>' in tabs and "✓ Nothing expired or expiring" in tabs
    assert 'portalLinkHtml(node.id, { page: kind, label: "Open in portal ↗"' in tabs


def test_who_can_act_on_it_lists_the_roles_here_and_links_apps_to_all_of_theirs():
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    assert "markup(`${holderRolesHtml(i.roles)}" in tabs  # short now: only roles on it or inside it, three unfolded
    assert tabs.count('data-app-roles="${esc(JSON.stringify({ id: i.id, app_id: i.app_id, name: i.name }))}"') == 1


def test_the_detectors_note_has_its_own_line_on_the_left_not_in_the_right_aligned_summary():
    html, browse = (TEMPLATES / "index.html").read_text(), (STATIC / "js" / "browse.js").read_text()
    assert html.index('id="pending-note"') > html.index('id="summary"') and html.index('id="pending-note"') < html.index('id="res-title"')
    summary = browse.split("function renderSummary")[1].split("function renderSnapshot")[0]
    assert '$("pending-note").innerHTML = waiting ?' in browse and '$("summary").innerHTML' in summary
    assert "still answering" not in summary


def test_details_sections_fold_and_a_jump_opens_a_folded_one():
    tabs, nodes = (STATIC / "js" / "resource-tabs.js").read_text(), (STATIC / "js" / "aks-nodes.js").read_text()
    assert ".map((s) => detailsSectionHtml(s, node))" in tabs
    jump = nodes[nodes.index('const stop = event.target.closest("[data-jump-to]");'):][:400]
    assert "openForJump(el);" in jump and jump.index("openForJump(el);") < jump.index("scrollUnderPinned(el);")  # below every pinned bar


def test_a_subscription_role_opens_its_page_and_show_lists_share_columns():
    audit = (STATIC / "js" / "audit.js").read_text()
    assert 'data-audit-sub-page="${esc(parts[2].toLowerCase())}"' in audit
    assert 'if (subPage) { showSubscriptionSummary(subPage.dataset.auditSubPage); return; }' in audit
    assert '<table class="data-table audit-items apps">' in audit and '<table class="data-table audit-items people">' in audit
    assert ".audit-items { table-layout: fixed; width: 100%; }" in (STATIC / "style.css").read_text()


def test_app_registrations_list_one_row_per_app_with_its_secrets_under_show():
    js = (STATIC / "js" / "secrets.js").read_text()
    assert '<tr class="hidden" data-attached data-secrets-app-detail="${i}">' in js  # moves and sorts with its app row
    assert 'th class="num">Secrets and certificates</th>' in js and 'data-v="${list.length}"' in js  # sortable by how many
    assert "in ${appsText(new Set(visible.filter(" in js  # the card says how many apps its items belong to


def test_back_from_its_roles_names_the_page_on_screen_not_the_last_resource():
    audit = (STATIC / "js" / "audit.js").read_text()
    assert 'document.querySelector("#view-browse main").classList.contains("showing-group")' in audit
    assert "page && state.subSummary ? subName(state.subSummary)" in audit
    wiring = (STATIC / "js" / "wiring.js").read_text()
    assert wiring.count("state.subSummary = null;") == 2 and "state.subSummary = subId;" in wiring


def test_someone_search_says_how_many_more_and_finds_any_word():
    js = (STATIC / "js" / "user-access.js").read_text()
    assert "${fmt(shown)} of ${fmt(total)} ${what} shown: type another word to narrow." in js
    assert 'userMoreHtml(users.length, data.users_total, "people")' in js and "data.apps_total" in js
    assert "starts with that" not in js and "First 10 of each" not in js
    assert "any word of the name (e.g. tibco)" in (STATIC.parent / "templates" / "index.html").read_text()



def test_an_export_holds_what_the_list_shows_and_says_so():
    audit, secrets = (STATIC / "js" / "audit.js").read_text(), (STATIC / "js" / "secrets.js").read_text()
    assert "const keep = auditEntries().map((e) => [e.id, e.items.map(auditItemKey)]);" in audit
    assert 'tenant ? "api/app-roles/export"' in audit  # the whole tenant exports its own list, not the scope's audit
    assert "keep: shown.rows.map((r) => at.get(r))" in secrets and "state.secretsShown = { rows," in secrets
    assert 'function download(path, params, fallback, body)' in (STATIC / "js" / "sections.js").read_text()
    filters = (STATIC / "js" / "filters.js").read_text()
    assert "Export the ${fmt(shown)} of ${fmt(total)} ${word} shown" in filters and "Export all ${fmt(total)} ${word}" in filters
    assert 'c.id !== "audit-where" || c.value !== "tenant"' in audit  # inherited or both is a filter; whole tenant isn't
    html = (TEMPLATES / "index.html").read_text()
    assert 'id="audit-export-label"' in html and 'id="secrets-export-label"' in html


def test_every_export_says_it_is_running_from_any_view():
    sections = (STATIC / "js" / "sections.js").read_text()
    assert "busy = toast(" in sections and "Making the export file" in sections and 'class="elapsed"' in sections
    assert 'button.textContent = "Preparing…"' in sections and "if (busy) busy.remove();" in sections  # gone on error too
    assert "✓ Exported <strong>${esc(link.download)}</strong>" in sections
    signin = (STATIC / "js" / "signin.js").read_text()
    assert signin.count('box.id = "toasts"') == 1  # one corner notice, shared with a finished job's
    assert 'toast(`${esc(text)} · Open`, { onClick: () => showView(view) });' in signin


def test_secrets_shows_the_kept_lists_age_and_fills_in_while_reading():
    js = (STATIC / "js" / "secrets.js").read_text()
    assert "function secretsKeptHtml(s)" in js and "data-secrets-again" in js and "loadSecrets({ rescan: true })" in js
    assert "...(j.partial ? { result: j.partial } : {})" in js  # the kept list at once, then vaults as they're read
    assert "const exportsOn = !!s.result && !s.scanning;" in js  # no export of a list still being read
    assert 'id="secrets-kept"' in (TEMPLATES / "index.html").read_text()
    assert 'secrets: "general"' in (STATIC / "js" / "settings.js").read_text()
    views = (STATIC / "js" / "views.js").read_text()
    assert "const due = secretsDue();" in views and "if (due) state.secretsTenant = null;" in views
    assert "state.secretsLoaded !== JSON.stringify(currentScope()) || due) loadSecrets();" in views
    assert "kept.refresh_hours, s.at.getTime());" in js  # same tab, same scope: due lists asked again (pastDue)


def test_pages_reopened_in_the_same_tab_ask_again_once_their_kept_data_is_due():
    """Secrets (3 h), whole-tenant app roles (12 h), Cost and Summary (the cost store's 6 h): one rule, no timers."""
    core = (STATIC / "js" / "core.js").read_text()
    assert "function pastDue(at, hours, asked = 0)" in core and "now - asked > 300000" in core
    js = {name: (STATIC / "js" / f"{name}.js").read_text() for name in ("secrets", "audit", "cost", "summary", "views")}
    assert "pastDue(" in js["secrets"] and "pastDue(t.data.at, t.data.refresh_hours, t.asked)" in js["audit"]
    assert 'if (sub === "audit" && auditTenant() && appRolesDue()) loadAppRoles();' in js["audit"]
    assert "|| costDue())) loadCost();" in js["cost"] and "state.costAt = Date.now();" in js["cost"]
    assert "|| summaryDue())) loadSummary();" in js["views"] and "state.summaryFresh = data.fresh_hours" in js["summary"]
    assert "setInterval" not in js["secrets"] + js["cost"] + js["summary"]  # asked when opened, never on a timer


def test_apps_without_a_role_get_one_note_per_list_not_one_per_row():
    js = (STATIC / "js" / "secrets.js").read_text()
    assert js.count("noRoleNoteHtml(") == 1 and "const noRoleNoteHtml = (n, total) =>" in js  # used once: above the list
    assert "doesn't mean" in js and "validate-jwt" in js and "Microsoft Entra admin" in js
    assert '<p class="notice" data-no-role-note>' in js  # a long muted first paragraph is folded behind ⓘ (sectionize)
    assert "${daysText(r.days_left)}" in js and "day(s)` : \"\"}" not in js
    assert js.count("daysCell(") == 2 and "Days left" not in js  # Show's table and the Key Vaults list sort by the number
    assert 'title="No Azure role doesn\'t mean unused: see the note above the list"' in js


def test_subscriptions_fold_with_and_without_a_filter():
    browse, wiring = (STATIC / "js" / "browse.js").read_text(), (STATIC / "js" / "wiring.js").read_text()
    assert "const open = filter ? !state.findSubClosed.has(id) : state.subOpen[id] ??" in browse
    assert "!!filter ||" not in browse  # a typed filter no longer holds every subscription open
    assert 'state.findSubClosed[opening ? "delete" : "add"](id)' in wiring


def test_service_health_sits_under_the_scope_bar_not_in_a_resource_page():
    html = (STATIC.parent / "templates" / "index.html").read_text()
    strip = html.index('id="service-health"')
    assert html.index('class="scopebar"') < strip < html.index('id="view-triage"')  # outside every view
    browse, sn = (STATIC / "js" / "browse.js").read_text(), (STATIC / "js" / "servicenow.js").read_text()
    assert "s.service_health" not in browse and "serviceHealthHtml" not in browse
    assert "loadServiceHealth();" in (STATIC / "js" / "scope.js").read_text()
    assert "Azure Service Health in your subscriptions:" in sn and "not about one resource" in sn



def test_service_health_strip_closes_until_a_new_event():
    sn = (STATIC / "js" / "servicenow.js").read_text()
    assert "data-service-health-close" in sn and 'stored.set("ahc.serviceHealthClosed", serviceHealthKeys(' in sn
    assert 'serviceHealthKeys(events).every((k) => closed.has(k))' in sn  # anything new shows it again
    assert "(!events.length || serviceHealthClosed(events)) && !data.error" in sn


def test_browse_type_tools_are_one_line_and_only_for_bigger_groups():
    browse = (STATIC / "js" / "browse.js").read_text()
    assert "const TYPE_TOOLS_AT = 4;" in browse and "types.length >= TYPE_TOOLS_AT ?" in browse
    assert '${allClosed ? "Open all" : "Fold all"}' in browse  # one button that flips
    assert '<span class="seg" role="group" aria-label="Sort the types">' in browse
    assert "fold all</button> ·" not in browse and '.join(" | ")' not in browse


def test_the_page_runs_only_its_own_script_files_and_cannot_be_framed():
    from flask import Flask

    from healthconsole.core import config, diagram, report
    from healthconsole.web import create_blueprint
    from tests.conftest import FakeClient
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant=None: FakeClient(), config.load("/nonexistent"), authorize=lambda: None))
    response = app.test_client().get("/")
    csp = response.headers["Content-Security-Policy"]
    assert "script-src 'self' " in csp and "'unsafe-inline'" not in csp and "frame-ancestors 'none'" in csp
    # the print tab is a blob: page that inherits this policy, so its one script must be allowed
    assert diagram.script_hash(report.PRINT_JS) in csp and csp.count("'sha256-") == 1
    page = response.get_data(as_text=True)
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page), "an inline script would be blocked"
    handlers = re.compile(r"""<[a-z][^<>]*\son[a-z]+\s*=\s*["']""", re.I)
    assert not handlers.search(page) and not handlers.search(app_js()), "an inline handler would be blocked"


def test_azures_host_events_are_read_only_after_the_nodes_list_and_the_overview_are_drawn():
    """Azure's events about the node VMs are their own read (one Activity Log call per scale set): the Nodes tab asks
    after drawing its list, then re-sorts; the cluster's Overview asks after its list shows, so neither waits."""
    nodes = (STATIC / "js" / "aks-nodes.js").read_text()
    tab = nodes.split("async function tabNodes")[1].split("\nasync function ")[0]
    assert tab.index("  draw();\n") < tab.index('exploreGet("host-events", node)')
    assert "rows.sort((a, b) => nodeRank(a) - nodeRank(b));\n    draw();" in tab
    glance = nodes.split("async function renderClusterAttention")[1].split("\nfunction ")[0]
    assert glance.index("drawClusterAttention(found, data, null);") < glance.index('exploreGet("host-events", node)')
    assert '"aks.host_events_days": "' in (STATIC / "js" / "settings.js").read_text()


def test_classic_list_headers_pin_under_a_tab_s_pinned_toolbar_not_inside_their_own_box():
    css = (STATIC / "style.css").read_text()
    assert ".tab-body:has(> .tab-tools) :is(.table-box, .section-body) { max-height: none; overflow: visible; }" in css
    assert ".tab-body:has(> .tab-tools) table[data-list] > thead th { top: calc(var(--tools-h, 0px) - 10px); }" in css
    sections = (STATIC / "js" / "sections.js").read_text()
    assert 'pinUnder(body.querySelector(".tab-tools"), body, "--tools-h");' in sections  # the toolbar's height, measured


def test_panes_list_headers_pin_under_a_tab_s_pinned_toolbar_not_over_it():
    """Panes pinned Workloads' toolbar and its lists' headers at the same offset: scrolling slid the headers over the
    filters (tested 2026-12-09)."""
    css = (STATIC / "style.css").read_text()
    assert re.search(r"body\.layout-panes #detail \.tab-body:has\(> \.tab-tools\) table thead th \{\s*"
                     r"top: calc\(var\(--head-h, 0px\) \+ var\(--tabs-h, 0px\) \+ var\(--tools-h, 0px\)\); \}", css)


def test_a_link_to_another_tab_is_a_step_in_the_history_so_back_returns_to_it():
    """Open the timeline (1) on Overview replaced the Overview's history entry: Back skipped it (link check 2026-12-07)."""
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    handler = tabs.split('const go = event.target.closest("[data-goto-tab]");')[1].split("\n")[1]
    assert "openSub(go.dataset.gotoTab)" in handler and "showDetail(" not in handler


def test_every_jump_goes_through_the_helpers_that_know_the_pinned_bars():
    """scrollIntoView can't see Panes' pinned header and tabs: titles landed behind them. `block: "start"` needs a CSS scroll margin."""
    allowed = {"browse.js": 1, "aks-capacity-fix.js": 2, "investigate.js": 5}  # the tree's folder (nothing pinned over it); #cap-dx, #cap-path, .inv-step
    found = {f.name: n for f in (STATIC / "js").glob("*.js") if (n := len(re.findall(r'scrollIntoView\(\{[^}]*block: "start"', f.read_text())))}
    assert found == allowed
    css = (STATIC / "style.css").read_text()
    assert "#cap-dx, #cap-path { scroll-margin-top" in css and ".inv-step { scroll-margin-top" in css


def test_the_nodes_list_marks_the_node_you_followed_without_outlining_it_off_screen():
    """Arriving from Overview outlined the last node followed at 1917 px; Back's outline is the router's (link check)."""
    nodes = (STATIC / "js" / "aks-nodes.js").read_text()
    mark = next(line for line in nodes.splitlines() if "markCameFrom(box" in line)
    assert "spot" not in mark and "spotBack" not in nodes


def test_check_now_is_disabled_with_nothing_on_the_watchlist():
    """With an empty Watchlist, Check now did nothing at all (link check 2026-12-07)."""
    watch = (STATIC / "js" / "watchlist.js").read_text().split("function renderWatchlist()")[1].split("if (!items.length)")[0]
    assert '$("watch-check").disabled = !items.length;' in watch and "Add something to the Watchlist first" in watch


def test_how_it_works_sits_under_each_view_s_header_not_at_its_end():
    html = (TEMPLATES / "index.html").read_text()
    for view in re.findall(r'<section id="view-[^"]+".*?</section>', html, re.S):
        if 'class="how-it-works"' in view:
            first = view.index('class="how-it-works"')
            assert first < len(view) // 2, view[:40]  # under the header, folded, as in Cost, Security and Readiness
    summary = re.search(r'<section id="view-summary".*?</section>', html, re.S).group(0)
    assert summary.index("How Summary works") < summary.index('id="summary-cards"')


def test_my_access_opens_with_every_part_folded_and_its_count_as_a_badge():
    html = (TEMPLATES / "index.html").read_text()
    mine = html[html.index('<div id="access-mine">'):html.index("</section>", html.index('<div id="access-mine">'))]
    heads = re.findall(r"<h3([^>]*)>([^<]+)(.*?)</h3>", mine)
    assert [t.strip() for _, t, _ in heads] == ["Azure roles you have now", "Azure roles you can activate", "Groups"]
    assert all("data-fold" in attrs and 'class="badge count"' in rest for attrs, _, rest in heads)


def test_a_card_s_header_band_takes_its_status_colour_and_summary_cards_get_one():
    """Every card's header band was the same blue-grey: a red card read like a green one until you found the edge.
    Only red and yellow are tinted, so colour stays where to look (tested 2026-12-09)."""
    css = (STATIC / "style.css").read_text()
    assert "background: var(--card-head, var(--section-head));" in css.split(".card > h3:first-child {")[1].split("}")[0]
    for tone in ("critical", "warning"):
        assert f".card.{tone} {{ --card-head: color-mix(in srgb, var(--{tone})" in css, tone
    assert "var(--healthy) 12%" not in css  # a green card keeps the plain bar
    summary = (STATIC / "js" / "summary.js").read_text().split("function setSummary")[1].split("\n}\n")[0]
    assert 'box.classList.remove("critical", "warning", "healthy", "unknown");' in summary and "box.classList.add(tone)" in summary


def test_open_with_waits_for_save_like_the_rest_of_its_pane():
    """Open with saved the moment it changed while Save stayed off: it looked unsaved (2026-12-09)."""
    js = (STATIC / "js" / "settings.js").read_text()
    change = js.split('$("settings-body").addEventListener("change"')[1].split("});")[0]
    assert "saveOpenWith" not in change  # picking one only marks a change
    dirty = js.split("function markSettingsDirty")[1].split("\n}\n")[0]
    assert "openWithChange()" in dirty
    save = js.split('$("settings-save").addEventListener("click"')[1].split("\n});")[0]
    assert "await saveOpenWith(openWith)" in save and save.index("openWithChange()") < save.index("saveOpenWith")
    assert "Saved as soon as you change it" not in js


def test_about_sits_in_the_top_bar_with_the_disclaimer():
    page = (TEMPLATES / "index.html").read_text()
    menu = page.split('id="account-panel"', 1)[1].split("</header>", 1)[0]
    topbar = page.split('<header class="topbar">', 1)[1].split('id="account-panel"', 1)[0]
    assert 'id="about-open"' in topbar and 'id="about-open"' not in menu
    about = page.split('<dialog id="about"', 1)[1].split("</dialog>", 1)[0]
    assert "not affiliated with, endorsed by, or sponsored by Microsoft Corporation" in " ".join(about.split())


def test_browse_empty_page_names_the_group_check_button_the_group_page_has():
    empty = re.search(r'<div id="graph" class="graph"><p class="empty">(.*?)</p>', (TEMPLATES / "index.html").read_text(), re.S)
    named = re.findall(r"<strong>([^<]+)</strong>", empty.group(1))
    buttons = app_js()
    assert named and all(re.search(rf'>[^<]*"{re.escape(label)}"[^<]*</button>', buttons) for label in named)  # a real button
