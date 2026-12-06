"""The page's own functions, run in V8 with the real scripts: what they return and draw, not what their source says."""
import json

import pytest

from tests.page import Page

KEY = "k" * 40


@pytest.fixture
def page():
    return Page()


# ------------------------------------------------------------------ escaping and links

def test_esc_makes_text_safe_in_html_and_in_quoted_attributes(page):
    assert page.call("esc", "<img src=x onerror=\"a('b')\">&") == "&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt;&amp;"
    assert page.call("esc", None) == "" and page.call("esc", 0) == "0"


@pytest.mark.parametrize("url", ["javascript:alert(1)", " JaVaScRiPt:alert(1)", "java\tscript:alert(1)",
                                 "\njavascript:alert(1)", "data:text/html,<script>x</script>", "vbscript:x", "file:///etc/passwd"])
def test_safe_href_refuses_every_link_that_is_not_http(page, url):
    assert page.call("safeHref", url) == ""


def test_safe_href_keeps_web_links_escaped(page):
    assert page.call("safeHref", "https://x.example/a?b=1&c=\"2\"") == "https://x.example/a?b=1&amp;c=&quot;2&quot;"
    assert page.call("safeHref", "HTTP://x.example/") == "HTTP://x.example/"
    assert page.call("safeHref", None) == "http://127.0.0.1:8765/"[:0]  # nothing given: no link


def test_a_shown_shell_command_quotes_any_name_that_needs_it(page):
    assert page.call("shellArg", "demo-shop-rg") == "demo-shop-rg"
    assert page.call("shellArg", "web (prod)") == "'web (prod)'"
    assert page.call("shellArg", "it's $(x)") == "'it'\\''s $(x)'"


def test_a_scale_sets_commands_quote_its_group_and_its_urls(page):
    sid = "/subscriptions/s1/resourceGroups/web (prod)/providers/Microsoft.Compute/virtualMachineScaleSets/vmss"
    cmd = page.call("scaleSetHow", sid)["cmd"]
    assert "-g 'web (prod)' -n vmss" in cmd and f"--resource-id '{sid}'" in cmd
    assert "--url 'https://management.azure.com/subscriptions/s1/resourceGroups/web (prod)/" in cmd


def test_fmt_escapes_text_and_formats_numbers(page):
    assert page.call("fmt", "<b>") == "&lt;b&gt;"
    assert page.call("fmt", 1234567) == "1,234,567" and page.call("fmt", 2.3456) == "2.35"
    assert page.call("fmt", None) == "–" and page.call("fmt", "") == "–" and page.call("fmt", 0) == "0"


def test_a_metric_value_is_escaped_once_not_twice(page):
    assert page.call("metricValue", "a&b", "<u>") == "a&b <u>"  # plain text: its callers escape it
    assert page.call("esc", page.call("metricValue", "a&b", "<u>")) == "a&amp;b &lt;u&gt;"
    assert page.call("metricValue", 0.4, "Percent") == "0.4%" and page.call("metricValue", None, "Count") == "–"


def test_a_jump_into_the_access_audit_offers_the_way_back(page):
    page.run('state.view = "browse"; state.exploreNode = { name: "<shop>" }; '
             '__fire(document, "[data-goto-audit]", { gotoAudit: "apps" });')
    assert page.js('state.view') == "security" and not page.js('$("audit-return").classList.contains("hidden")')
    assert "← Back to &lt;shop&gt;" in page.js('$("audit-return").innerHTML')
    page.run('__fire($("audit-return"), "[data-audit-return]", { auditReturn: "browse" });')
    assert page.js('state.view') == "browse" and page.js('$("audit-return").classList.contains("hidden")')
    page.run('__fire(document, "[data-goto-audit]", { gotoAudit: "people" }); showView("cost");')
    assert page.js('$("audit-return").classList.contains("hidden")')  # left another way: no stale link


def problems_bar(page, problems):
    page.run(f"""
      const button = document.createElement("button"), toggle = {{ toggle() {{}} }};
      const nodes = Array.from({{ length: {problems} }}, (_, i) => ({{ dataset: {{ id: "n" + i }}, classList: toggle, matches: () => true }}));
      const svg = {{ classList: toggle, querySelectorAll: (s) => (s.includes(".dg-node") ? nodes : []) }};
      $("graph").querySelector = (s) => (s === ".dg-problems" ? button : s === ".diagram svg" || s === "svg.dg" ? svg : null);
      globalThis.__button = button; globalThis.__said = [];
      showMessage = (text) => __said.push(text);""")


def test_problems_says_how_many_and_looks_pressed_while_on(page):
    problems_bar(page, 3)
    page.run("renderProblemsButton();")
    assert page.js("__button.textContent") == "⚠ Problems (3)" and page.js('__button.classList.contains("has-problems")')
    assert page.js('__button.getAttribute("aria-pressed")') == "false"
    page.run('__fire($("graph"), "[data-dz]", { dz: "problems" });')
    assert page.js('__button.getAttribute("aria-pressed")') == "true" and page.js("__said") == []
    page.run('__fire($("graph"), "[data-dz]", { dz: "problems" });')  # pressed again: off, and no "nothing" message
    assert page.js('__button.getAttribute("aria-pressed")') == "false" and page.js("__said") == []


def test_no_problems_shows_green_and_a_press_explains_instead_of_sticking(page):
    problems_bar(page, 0)
    page.run('renderProblemsButton(); __fire($("graph"), "[data-dz]", { dz: "problems" });')
    assert page.js("__button.textContent") == "✓ No problems" and page.js('__button.classList.contains("no-problems")')
    assert page.js('__button.getAttribute("aria-pressed")') == "false" and len(page.js("__said")) == 1


def test_a_box_pinned_in_one_graph_doesnt_fade_the_next_graph(page):
    page.run("""
      const classes = () => { const c = new Set(); return { c, toggle: (x, on) => (on ? c.add(x) : c.delete(x)), contains: (x) => c.has(x) }; };
      const draw = globalThis.__draw = (ids) => { const svg = { classList: classes(), nodes: ids.map((id) => ({ dataset: { id }, classList: classes() })) };
        svg.querySelectorAll = (s) => (s.includes(".dg-node") ? svg.nodes : []); return svg; };
      const box = { listeners: {}, addEventListener(type, fn) { this.listeners[type] = fn; } };
      globalThis.__focus = diagramFocus(box); globalThis.__box = box;
      box.svg = draw(["aks", "vmss"]); box.querySelector = () => box.svg;
      box.listeners.click({ target: { closest: (s) => (s === ".dg-node" ? box.svg.nodes[0] : null) } });""")
    assert page.js('__focus.focus()') == "aks" and page.js('__box.svg.classList.contains("focusing")')
    page.run('__box.svg = __draw(["other"]); __focus.refresh();')  # another resource's graph, without that box
    assert not page.js('__box.svg.classList.contains("focusing")') and page.js('__focus.focus()') is None


def test_a_table_escapes_its_headers_and_cells_unless_marked_as_markup(page):
    html = page.js('table(["Name", "<h>"], [["<x>", markup("<b>ok</b>")], ["a&b", 3]])')
    assert html == ('<table data-list="Name|&lt;h&gt;"><thead><tr><th>Name</th><th>&lt;h&gt;</th></tr></thead><tbody>'
                    "<tr><td>&lt;x&gt;</td><td><b>ok</b></td></tr><tr><td>a&amp;b</td><td>3</td></tr></tbody></table>")
    assert page.js("table(['A'], [])") == '<p class="muted">Nothing to show.</p>'


# ------------------------------------------------------------------ the launch key

def test_the_key_is_taken_from_the_fragment_and_the_address_cleaned():
    page = Page(before=f'location.hash = "#key={KEY}"; globalThis.__addresses = [];'
                       'history.replaceState = (s, t, url) => { __addresses.push(String(url)); };')
    assert page.js(f"localStorage.getItem({LAUNCH_ITEM!r})") == KEY
    assert page.js("__addresses[0]") == "/"  # the first thing the page does: the key leaves the address bar


@pytest.mark.parametrize("bad", ["short", "k" * 129, "bad key with spaces " + "k" * 30, "<script>" + "k" * 32])
def test_a_key_of_the_wrong_shape_is_never_kept(bad):
    page = Page(before=f'location.hash = "#key=" + encodeURIComponent({bad!r});')
    assert page.js(f"localStorage.getItem({LAUNCH_ITEM!r})") is None


def test_a_key_in_the_query_is_ignored_because_the_server_would_see_it():
    page = Page(before=f'location.search = "?key={KEY}";')
    assert page.js(f"localStorage.getItem({LAUNCH_ITEM!r})") is None


def test_the_key_goes_only_to_this_console():
    page = Page(before=f'localStorage.setItem({LAUNCH_ITEM!r}, {KEY!r}); __answers["/api/x"] = {{}};')
    page.run("__sent.length = 0;")  # what the page asked for while loading
    page.wait('fetch("api/x")')
    page.wait('fetch("https://elsewhere.example/api/x").catch(() => 0)')
    assert [(s["path"], s["key"]) for s in page.js("__sent")] == [("/api/x", KEY), ("/api/x", None)]
    assert all(s["key"] == KEY for s in page.js("__sent") if s["path"] != "/api/x")


LAUNCH_ITEM = "ahc-launch-key"


# ------------------------------------------------------------------ days and staleness

@pytest.mark.parametrize("days,text", [(-424, "expired 424 days ago"), (-1, "expired 1 day ago"), (0, "expires today"),
                                       (1, "in 1 day"), (12, "in 12 days")])
def test_days_never_read_as_a_negative_number(page, days, text):
    assert page.call("daysText", days) == text


def test_a_days_cell_sorts_by_the_number_and_shows_the_words(page):
    assert page.call("daysCell", -3) == '<span data-v="-3">expired 3 days ago</span>'
    assert page.call("daysCell", None) == "–"


def test_past_due_needs_the_hours_passed_and_five_quiet_minutes(page):
    page.at("2026-12-03T12:00:00Z")
    asked_long_ago = 0
    assert page.call("pastDue", "2026-12-03T08:59:00Z", 3, asked_long_ago) is True   # 3 h 1 min old
    assert page.call("pastDue", "2026-12-03T09:00:00Z", 3, asked_long_ago) is False  # exactly 3 h: not yet
    four_minutes_ago = page.js('new Date("2026-12-03T11:56:00Z").getTime()')
    assert page.call("pastDue", "2026-12-03T01:00:00Z", 3, four_minutes_ago) is False  # asked moments ago, nothing newer
    six_minutes_ago = page.js('new Date("2026-12-03T11:54:00Z").getTime()')
    assert page.call("pastDue", "2026-12-03T01:00:00Z", 3, six_minutes_ago) is True
    assert page.call("pastDue", None, 3) is False and page.call("pastDue", "2026-12-01T00:00:00Z", 0) is False


def test_secrets_ask_again_from_the_oldest_kept_vault(page):
    page.at("2026-12-03T12:00:00Z")
    page.run('''state.secrets = { at: new Date("2026-12-03T11:00:00Z"), scanning: false,
        result: { kept: { oldest: "2026-12-03T08:00:00Z", refresh_hours: 3 } } };''')
    assert page.js("secretsDue()") is True   # the oldest vault list is 4 h old, though the page read 1 h ago
    page.run('state.secrets.result.kept.oldest = "2026-12-03T10:00:00Z";')
    assert page.js("secretsDue()") is False
    page.run('state.secrets.result.kept.oldest = "2026-12-03T01:00:00Z"; state.secrets.scanning = "Reading";')
    assert page.js("secretsDue()") is False  # never while a read is running


# ------------------------------------------------------------------ exports follow the filters

def test_the_export_label_counts_what_the_file_will_hold(page):
    page.run('globalThis.label = document.createElement("span");')
    page.js('exportLabel(label, false, 120, 120, "roles")')
    assert page.js("[label.textContent, label.title]") == ["Export all 120 roles", ""]
    page.js('exportLabel(label, false, 5, 120, "roles")')
    assert page.js("label.textContent") == "Export the 5 of 120 roles shown" and "only what the list shows" in page.js("label.title")
    page.js('exportLabel(label, true, 120, 120, "roles")')  # a filter that hides nothing still says the file follows it
    assert page.js("label.textContent") == "Export the 120 of 120 roles shown"


def test_an_audit_item_is_keyed_by_role_scope_and_how_it_is_held(page):
    assert page.js('auditItemKey({ role_id: "r1", scope: "/subscriptions/s", via: "group g" })') == "r1|/subscriptions/s|group g"
    assert page.js('auditItemKey({ scope: "/subscriptions/s" })') == "|/subscriptions/s|"


# ------------------------------------------------------------------ a tenant with no subscription

def test_a_tenant_with_no_subscription_offers_the_ones_that_have_some_saved_scopes_first(page):
    page.run('''Object.assign(state, { subscriptions: [], tenant: "t0", tenantName: "", signinAvailable: true,
        scopedTenants: ["work.example"],
        cliTenants: [{ id: "t0", name: "t0", domain: "", subscriptions: 0 },
                     { id: "big", name: "Big", domain: "big.example", subscriptions: 300 },
                     { id: "work", name: "Work <b>", domain: "work.example", subscriptions: 144 },
                     { id: "none", name: "Empty", domain: "", subscriptions: 0 }] });''')
    html = page.call("pickScopeHtml", "Summary reads the subscriptions in scope.")
    assert "No subscriptions in this tenant" in html and "<strong>t0</strong>" in html
    order = [part.split('"')[0] for part in html.split('data-switch-tenant="')[1:]]
    assert order == ["work", "big"]  # saved scopes first, then by subscriptions; never the one in use or an empty one
    assert "Work &lt;b&gt; · 144 subscriptions · your saved scopes" in html and "Pick what to look at" not in html


def test_with_no_other_tenant_it_says_how_to_sign_in_to_one(page):
    page.run('Object.assign(state, { subscriptions: [], tenant: "t0", cliTenants: [], signinAvailable: true });')
    assert "Switch account or tenant" in page.js("otherTenantsHtml()")
    page.run("state.signinAvailable = false;")
    assert "Pick another tenant in <strong>Tenant</strong>" in page.js("otherTenantsHtml()")


def test_with_subscriptions_the_hint_offers_saved_scopes(page):
    page.run('Object.assign(state, { subscriptions: [{ id: "s" }], savedScopes: [{ name: "Prod" }, { name: "<x>" }] });')
    html = page.call("pickScopeHtml", "Triage checks.")
    assert "Pick what to look at" in html and 'data-start-saved="0">Prod<' in html and "&lt;x&gt;" in html


# ------------------------------------------------------------------ Nodes: Azure's events about each node's VM

HOST_EVENT = {"title": "Degraded performance detected", "count": 4, "first": "2026-10-31T12:14:54Z", "last": "2026-11-28T13:46:10Z",
              "health": "Degraded", "details": "…redeploy your VM before 11/30/2026 12:14 PM UTC…",
              "deadline": "2026-11-30T12:14:00Z", "deadline_passed": False}


def host_row(name, host=(), status="healthy"):
    return {"name": name, "problems": [], "status": status, "pods": {"not_ready": 0}, "events": [], "host": list(host)}


def test_a_node_azure_will_move_comes_first_and_says_by_when(page):
    page.at("2026-11-29T12:00:00Z")
    moved, fine = host_row("aks-user-vmss000003", [HOST_EVENT]), host_row("aks-user-vmss000002")
    later = host_row("aks-user-vmss000004", [{**HOST_EVENT, "deadline": None}])  # an event with no date: to look at, not first
    assert page.call("nodeRank", moved) == 0 and page.call("nodeRank", later) == 1.2 and page.call("nodeRank", fine) == 2
    assert page.call("nodeAttention", moved) and page.call("nodeAttention", later) and not page.call("nodeAttention", fine)
    state = page.call("hostStateHtml", moved)
    assert 'class="txt-critical"' in state and "Azure: Degraded performance detected" in state
    assert "Azure moves it to another server by" in state and "(in " in state  # the date, then how far off
    assert page.call("hostStateHtml", fine) == ""
    summary = page.call("hostSummaryHtml", {"available": True, "days": 30, "read": 3, "failed": 0, "nodes": {}}, [moved, fine])
    assert summary.startswith('<div id="nodes-host"><p><span class="pill critical"') and "problems with 1 node's virtual machine" in summary
    assert "Azure asks for <strong>aks-user-vmss000003</strong> to be moved off its server by" in summary
    assert "not from anyone on your team" in summary and 'data-kube-how="nodes-host"' in summary


def test_a_date_already_past_is_history_not_an_alarm(page):
    page.at("2026-12-04T12:00:00Z")
    past = host_row("n1", [{**HOST_EVENT, "deadline_passed": True}])
    assert page.call("nodeRank", past) == 1.2 and "Azure moves it" not in page.call("hostStateHtml", past)
    summary = page.call("hostSummaryHtml", {"available": True, "days": 30, "read": 1, "failed": 0}, [past])
    assert '<span class="pill warning"' in summary.split("Azure reported")[0]
    assert "to be moved off" not in summary
    detail = page.call("nodeHostHtml", past["host"], {"days": 30})
    assert '<span class="muted">' in detail.split("Degraded performance detected")[1]  # the old date greyed, not red


def test_a_node_gone_now_still_shows_what_azure_said_and_isnt_all_clear(page):
    page.at("2026-12-04T12:00:00Z")
    host = {"available": True, "days": 30, "read": 2, "failed": 0,
            "nodes": {"aks-web-vmss000003": {"gone": True, "events": [{**HOST_EVENT, "deadline_passed": True}]}},
            "scale_sets": [{"id": "/s/quiet-vmss", "name": "quiet-vmss", "pool": "quiet", "events": 0, "azure": 0},
                           {"id": "/s/busy-vmss", "name": "busy-vmss", "pool": "busy", "events": 2000, "azure": 1},
                           {"id": "/s/web-vmss", "name": "web-vmss", "pool": "web", "events": 962, "azure": 844}]}
    summary = page.call("hostSummaryHtml", host, [host_row("n1"), host_row("n2")])
    assert "✓" not in summary and "only with nodes that are gone now" in summary
    assert "1 node that is gone now" in summary and "<strong>aks-web-vmss000003</strong>" in summary
    assert "Degraded performance detected" in summary  # its events, under the fold
    pools = summary.split("Each pool's health")[1]
    order = [pools.index(f'data-scale-set="/s/{p}-vmss"') for p in ("web", "busy", "quiet")]
    assert order == sorted(order)  # the most from Azure first, then the most events
    assert "962 events, 844 from Azure" in pools and "0 events" in pools


SCALE_SET = "/subscriptions/s1/resourceGroups/MC_rg/providers/Microsoft.Compute/virtualMachineScaleSets/aks-web-vmss"


def scale_set_data(history=True):
    gone = {"instance": "3", "name": "aks-web-vmss000003", "events": 52, "azure": [{**HOST_EVENT, "deadline_passed": True}]}
    return {"days": 30, "partial": False, "errors": [], "gone": [gone] if history else [],
            "instances": [{"instance": "0", "name": "aks-web-vmss000000", "power": "running", "health": "Available", "events": 6, "azure": []},
                          {"instance": "1", "name": "aks-web-vmss000001", "power": "deallocated", "health": "Unavailable", "events": 2, "azure": []}],
            "history": [{"day": "2026-11-30", "count": 60, "worst": "critical",
                         "messages": [{"text": "1 out of 8 virtual machines are unavailable.", "count": 29}],
                         "instances": [{"instance": "3", "name": "aks-web-vmss000003", "gone": True, "events": [
                             {"title": "Redeploying due to host failure", "cause": "PlatformInitiated", "count": 1, "first": "2026-11-30T12:18:01Z",
                              "last": "2026-11-30T12:18:01Z", "details": "<host>"}]},
                                       {"instance": "", "name": "", "gone": False, "events": [
                                           {"title": "Degraded", "cause": "PlatformInitiated", "count": 14, "first": "2026-11-30T01:00:00Z",
                                            "last": "2026-11-30T17:00:00Z", "details": ""}]}]},
                        {"day": "2026-11-29", "count": 0, "worst": "", "messages": [], "instances": []}] if history else []}


def test_a_scale_set_says_how_many_days_it_was_unwell_and_names_the_removed_instance(page):
    page.at("2026-12-04T12:00:00Z")
    html = page.call("scaleSetHealthHtml", scale_set_data(), SCALE_SET)
    head = html.split("<h4>")[0]
    assert '<span class="pill critical"' in head and "Its health changed on 1 of the last 30 days" in head and "60 health events" in head
    assert "<strong>aks-web-vmss000003</strong> (removed since)" in head  # Azure's events about an instance that is gone
    assert html.index("<h4>Removed since</h4>") < html.index("<h4>Instances now</h4>") < html.index("<h4>Day by day</h4>")
    assert "deallocated" in html.split("<h4>Instances now</h4>")[1].split("<h4>")[0]
    day = html.split("<h4>Day by day</h4>")[1]
    assert "60 health events, worst unhealthy" in day and "aks-web-vmss000003" in day.split("</summary>")[0]
    assert "The scale set as a whole" in day and "&lt;host&gt;" in day and "<host>" not in day  # Azure's words, escaped
    assert "Raised by" in day and ">Azure<" in day and "the scale set itself stayed the same; events about an instance" in day
    assert 'data-kube-how="scale-set"' in html and f"--resource-id {SCALE_SET} " in html  # its own names in the commands


def test_a_pools_button_shows_its_scale_set_below_and_a_second_click_closes_it(page):
    page.run(f"""
      const attrs = (el) => {{ el.attrs = {{}}; el.setAttribute = (k, v) => {{ el.attrs[k] = v; }}; return el; }};
      const slot = {{ dataset: {{}}, innerHTML: "" }}, button = attrs({{ dataset: {{ scaleSet: {json.dumps(SCALE_SET)} }}, textContent: "web" }});
      const box = {{ querySelector: () => slot, querySelectorAll: () => [button] }};
      button.closest = (s) => (s === ".scale-sets" ? box : null);
      globalThis.__slot = slot; globalThis.__button = button; globalThis.__asked = [];
      exploreGet = (view, node) => {{ __asked.push([view, node.id]); return Promise.resolve({json.dumps(scale_set_data())}); }};
      globalThis.__click = () => Promise.all(document.listeners.click.map((fn) =>
        fn(new Event("click", {{ target: {{ closest: (s) => (s === "[data-scale-set]" ? button : null) }} }}))));""")
    page.wait("__click()")
    assert page.js("__asked") == [["scale-set", SCALE_SET]] and page.js('__button.attrs["aria-expanded"]') == "true"
    assert page.js("__slot.innerHTML").startswith("<h4>web <span class=\"muted\">· aks-web-vmss</span></h4>")
    assert "Day by day" in page.js("__slot.innerHTML")
    page.wait("__click()")
    assert page.js("__slot.innerHTML") == "" and page.js('__button.attrs["aria-expanded"]') == "false"


def test_only_a_scale_set_has_the_instances_tab(page):
    tabs = 'TABS.filter(([, , when]) => !when || when({ type: %s })).map(([key]) => key)'
    assert "instances" in page.js(tabs % "SCALE_SET_TYPE")
    assert "instances" not in page.js(tabs % "AKS_TYPE") and "instances" not in page.js(tabs % '"microsoft.compute/virtualmachines"')


def test_a_quiet_scale_set_is_all_clear(page):
    html = page.call("scaleSetHealthHtml", scale_set_data(history=False), SCALE_SET)
    assert "✓ No health problem in the last 30 days" in html and "Removed since" not in html and "Nothing in the last 30 days" in html


def test_the_cluster_now_names_the_node_azure_will_move_and_the_ones_it_replaced(page):
    page.at("2026-11-29T12:00:00Z")
    host = {"available": True, "days": 30, "failed": 0, "nodes": {
        "aks-web-vmss000003": {"gone": False, "events": [HOST_EVENT]},
        "aks-web-vmss000004": {"gone": False, "events": [{**HOST_EVENT, "deadline": None}]},
        "aks-web-vmss00000m": {"gone": True, "events": [HOST_EVENT]}}}  # gone: its date no longer matters
    row = page.call("hostGlanceHtml", host)
    assert row.startswith('<div class="glance-row" id="aks-glance-host">') and '<span class="pill critical"' in row
    assert "Azure moves <strong>aks-web-vmss000003</strong> off a failing server by" in row
    assert "1 node Azure reported problems with" in row and "1 node replaced after Azure's events" in row
    assert '"node":"aks-web-vmss000003"' in row.replace("&quot;", '"')  # opens Nodes on that node
    assert page.call("hostCriticalRows", host) == [["Azure will move aks-web-vmss000003 off a failing server",
                                                    "Azure's own events about the node's virtual machine",
                                                    {"tab": "nodes", "node": "aks-web-vmss000003"}]]
    quiet = page.call("hostGlanceHtml", {"available": True, "days": 30, "failed": 0, "nodes": {}})
    assert "✓ Azure reported no problem with any node's virtual machine" in quiet and "pill healthy" in quiet
    gap = page.call("hostGlanceHtml", {"available": True, "days": 30, "failed": 2, "nodes": {}})
    assert "✓" not in gap and "2 nodes couldn't be read" in gap and "pill unknown" in gap and "pill healthy" not in gap
    down = page.call("hostGlanceHtml", {"available": False, "reason": "no <access>"})
    assert "couldn't be read: no &lt;access&gt;" in down and "pill unknown" in down


def test_the_cluster_now_fills_the_node_vms_row_after_its_strip_and_raises_a_pending_move(page):
    page.at("2026-11-29T12:00:00Z")
    host = {"available": True, "days": 30, "failed": 0, "nodes": {"aks-web-vmss000003": {"gone": False, "events": [HOST_EVENT]}}}
    page.run(f"""
      const node = {{ id: "/c/aks", type: AKS_TYPE }}; state.exploreNode = node; globalThis.__asked = [];
      exploreGet = (view) => {{ __asked.push(view); return Promise.resolve(view === "nodes" ? {{ available: false, reason: "off VPN" }} : {json.dumps(host)}); }};
      globalThis.__attn = []; $("ov-cluster").insertAdjacentHTML = (where, html) => __attn.push(html);
      globalThis.__done = renderAksGlance(node);""")
    page.wait("__done")
    assert page.js("__asked") == ["nodes", "host-events"]  # the strip first, then Azure's events
    assert "Azure moves <strong>aks-web-vmss000003</strong>" in page.js('$("aks-glance-host").outerHTML')
    assert len(page.js("__attn")) == 1 and "Azure will move aks-web-vmss000003 off a failing server" in page.js("__attn[0]")


def test_a_node_named_in_the_cluster_now_opens_nodes_on_that_node(page):
    page.run('state.exploreNode = { id: "/c/aks" }; globalThis.__shown = []; showDetail = (...a) => __shown.push(a);'
             '__fire(document, "[data-glance]", { glance: JSON.stringify({ tab: "nodes", node: "aks-web-vmss000003" }) });')
    assert page.js("state.nodesPreset") == {"cluster": "/c/aks", "problems": False, "node": "aks-web-vmss000003", "back": "overview"}
    assert page.js("__shown") == [["/c/aks", "nodes", {"push": True}]]


def test_the_cluster_now_keeps_a_place_for_azures_node_events_even_without_kubernetes(page):
    assert 'id="aks-glance-host"' in page.call("aksGlanceHtml", {"available": False, "reason": "off VPN"})
    assert 'id="aks-glance-host"' in page.call("aksGlanceHtml", {"available": True, "source": "container_insights", "nodes": [], "pools": []})


UNDER_SET = "/subscriptions/s1/resourceGroups/mc/providers/Microsoft.Compute/virtualMachineScaleSets/pool-vmss"
UNDER = {"groups": ["mc"], "truncated": False, "errors": [], "resources": [
    {"id": UNDER_SET, "name": "pool-vmss", "type": "microsoft.compute/virtualmachinescalesets", "display_type": "VM Scale Set",
     "group": "mc", "via": "managed", "compute": True, "health": "Degraded", "health_summary": "1 of 8 <down>"},
    {"id": "/subscriptions/s1/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan", "name": "plan", "type": "microsoft.web/serverfarms",
     "display_type": "App Service plan", "group": "rg", "via": "named", "compute": False, "health": "", "health_summary": ""}]}


def test_what_it_runs_on_says_what_has_a_problem_and_where_it_was_found(page):
    html = page.call("runsOnHtml", UNDER, True)
    assert "What it runs on" in html and "2 resources" in html and "1 with a problem now" in html
    assert "the resource group Azure manages for it (mc) and its own settings" in html
    assert "managed group mc" in html and "named in its settings" in html and "not reported" in html
    assert 'id="ov-runs-on-events"' in html and 'id="ov-runs-on-events"' not in page.call("runsOnHtml", UNDER, False)
    target = json.loads(html.split('data-open-under="')[1].split('"')[0].replace("&quot;", '"'))
    assert target == {"id": UNDER_SET, "tab": "instances"}  # a scale set opens on its instances
    rows = page.call("runsOnAttentionRows", UNDER)
    assert rows == [["warning", "pool-vmss is degraded now", "VM Scale Set it runs on · Resource Health: 1 of 8 <down>",
                     {"id": UNDER_SET, "tab": "instances"}]]
    quiet = {**UNDER, "resources": [{**r, "health": "Available"} for r in UNDER["resources"]]}
    assert "✓ No problem reported now for what it runs on" in page.call("runsOnHtml", quiet, False)
    many = {**UNDER, "resources": [{**UNDER["resources"][1], "name": f"p{i}"} for i in range(15)]}
    assert "Show 3 more" in page.call("runsOnHtml", many, False)


def test_azures_events_underneath_name_the_vm_to_move_and_open_its_scale_set(page):
    page.at("2026-11-29T12:00:00Z")
    host = {"available": True, "days": 30, "read": 9, "failed": 0, "nodes": {
        "pool-vmss000003": {"gone": False, "vm_id": UNDER_SET + "/virtualMachines/3", "events": [HOST_EVENT]},
        "pool-vmss00000m": {"gone": True, "vm_id": UNDER_SET + "/virtualMachines/22", "events": [{**HOST_EVENT, "deadline": None}]}},
            "scale_sets": [{"id": UNDER_SET, "name": "pool-vmss", "events": 40, "azure": 12}, {"id": "/x", "name": "quiet", "events": 0}]}
    html = page.call("runsOnEventsHtml", host)
    assert "Azure reported problems with 2 virtual machines" in html and "Azure moves <strong>pool-vmss000003</strong>" in html
    assert "removed since" in html and "40 events, 12 from Azure" in html and "quiet" not in html
    assert page.call("vmTarget", UNDER_SET + "/virtualMachines/3") == {"id": UNDER_SET, "tab": "instances"}
    plain = "/subscriptions/s1/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/jump"
    assert page.call("vmTarget", plain) == {"id": plain, "tab": "overview"}
    clear = page.call("runsOnEventsHtml", {"available": True, "days": 30, "read": 4, "failed": 0, "nodes": {}})
    assert "✓ Azure reported no problem with any of the 4 virtual machines" in clear
    gap = page.call("runsOnEventsHtml", {"available": True, "days": 30, "read": 4, "failed": 1, "nodes": {}, "errors": ["throttled"]})
    assert "✓" not in gap and "1 couldn't be read: throttled" in gap


def test_the_overview_card_fills_after_it_draws_and_problems_join_needs_attention(page):
    page.at("2026-11-29T12:00:00Z")
    host = {"available": True, "days": 30, "read": 1, "failed": 0, "nodes": {
        "pool-vmss000003": {"gone": False, "vm_id": UNDER_SET + "/virtualMachines/3", "events": [HOST_EVENT]}}}
    page.run(f"""
      const node = {{ id: "/s/web", type: "microsoft.web/sites" }}; state.exploreNode = node; globalThis.__asked = [];
      exploreGet = (view) => {{ __asked.push(view); return Promise.resolve(view === "runs-on" ? {json.dumps(UNDER)} : {json.dumps(host)}); }};
      globalThis.__attn = []; $("ov-under").insertAdjacentHTML = (where, html) => __attn.push(html);
      $("ov-runs-on").classList.add("hidden"); $("ov-runs-on-events").innerHTML = "";
      globalThis.__done = renderRunsOn(node);""")
    page.wait("__done")
    assert page.js("__asked") == ["runs-on", "runs-on-events"] and not page.js('$("ov-runs-on").classList.contains("hidden")')
    assert "pool-vmss is degraded now" in page.js("__attn[0]") and "Azure will move pool-vmss000003 off a failing server" in page.js("__attn[1]")
    assert "Azure moves <strong>pool-vmss000003</strong>" in page.js('$("ov-runs-on-events").innerHTML')
    page.run(f"""globalThis.__asked = []; state.exploreNode = {{ id: "/c/aks", type: AKS_TYPE }};
      globalThis.__done = renderRunsOn(state.exploreNode);""")
    page.wait("__done")
    assert page.js("__asked") == ["runs-on"]  # a cluster's VMs are in The cluster now: not read twice
    page.run(f"""globalThis.__asked = []; state.exploreNode = {{ id: "/s/empty" }}; $("ov-runs-on").classList.add("hidden");
      exploreGet = (view) => {{ __asked.push(view); return Promise.resolve({{ resources: [], groups: [], errors: [] }}); }};
      globalThis.__done = renderRunsOn(state.exploreNode);""")
    page.wait("__done")
    assert page.js('$("ov-runs-on").classList.contains("hidden")')  # nothing underneath: no card


def test_a_resource_underneath_opens_in_its_own_check_on_the_right_tab(page):
    page.run('globalThis.__started = []; startSnapshot = (v) => __started.push(v);'
             f'__fire(document, "[data-open-under]", {{ openUnder: JSON.stringify({{ id: "{UNDER_SET}", tab: "instances" }}) }});')
    assert page.js("state.pendingDetail") == {"node": UNDER_SET.lower(), "tab": "instances"}
    assert page.js("__started") == [{"kind": "resource", "id": UNDER_SET, "name": "pool-vmss"}]


def test_nodes_that_couldnt_be_read_never_read_as_all_clear(page):
    rows = [host_row("n1"), host_row("n2")]
    clear = page.call("hostSummaryHtml", {"available": True, "days": 30, "read": 2, "failed": 0, "nodes": {}}, rows)
    assert "✓ Azure reported no problem with any node" in clear
    gap = page.call("hostSummaryHtml", {"available": True, "days": 30, "read": 2, "failed": 1, "errors": ["Azure is throttling"], "nodes": {}}, rows)
    assert "✓" not in gap and "no problem for the 1 node read" in gap and "1 node couldn't be read: Azure is throttling" in gap
    refused = page.call("hostSummaryHtml", {"available": False, "reason": "Azure returned 403", "days": 30}, rows)
    assert "✓" not in refused and "couldn't be read: Azure returned 403" in refused


def test_a_long_azure_message_is_capped_with_the_rest_on_hover(page):
    long = {**HOST_EVENT, "details": "x" * 200 + "<b>"}
    detail = page.call("nodeHostHtml", [long, {**HOST_EVENT, "details": ""}], {"days": 30})
    assert f'<span title="{"x" * 200}&lt;b&gt;">{"x" * 160}…</span>' in detail and "<b>" not in detail
    assert "+1 more from Azure" in page.call("hostStateHtml", host_row("n", [HOST_EVENT, {**HOST_EVENT, "title": "Other"}]))


# ------------------------------------------------------------------ a monitoring tool's rows on Pods & events

SYSTEM = "(r) => !['kube-system'].includes(r.namespace ?? r.Namespace)"


def test_a_tool_s_warning_events_count_only_what_the_list_shows(page):
    """A tool's row in a hidden system namespace is named apart, not counted as "in the list above"; the "Needs …" line
    goes once the tool answered."""
    page.run("""__answers["/api/explore/warning-events-monitor"] = {available: true, found: true, label: "New Relic",
        hours: 1, queries: [], rows: [{Reason: "BackOff", Namespace: "kube-system", Object: "coredns-1", Count: 3}]};""")
    page.run('$("events-list").innerHTML = "<p>Needs Container Insights</p>";')
    out = page.wait(f'loadEventsMonitor({{id: "/c"}}, "newrelic", [], {SYSTEM}, "Kubernetes API", "ev-events-api")')
    assert out["extra"] == 0 and out["rows"] == [] and out["hiddenNamespaces"] == ["kube-system"]
    assert page.element("events-list")["innerHTML"] == '<p class="muted">None outside the system namespaces.</p>'
    status = page.element("events-monitor")["innerHTML"]
    assert "New Relic: none outside the system namespaces · 1 more in system namespaces (kube-system)" in status
    assert "in the list above" not in status

    page.run("""__answers["/api/explore/warning-events-monitor"].rows.push(
        {Reason: "Unhealthy", Namespace: "shop", Object: "web-1", Count: 9});""")
    out = page.wait(f'loadEventsMonitor({{id: "/c"}}, "newrelic", [], {SYSTEM}, "Kubernetes API", "ev-events-api")')
    assert out["extra"] == 1 and "web-1" in page.element("events-list")["innerHTML"]
    assert "New Relic: 1 reason and object pair in" in page.element("events-monitor")["innerHTML"]


def test_a_tool_s_oom_kills_count_only_what_the_list_shows(page):
    page.run("""__answers["/api/explore/oom-kills-monitor"] = {available: true, found: true, label: "New Relic", hours: 24,
        queries: [], total: 2, rows: [{namespace: "kube-system", pod: "agent-1", container: "agent", killed_at: "2026-12-04T10:00:00Z"},
        {namespace: "shop", pod: "web-1", container: "web", killed_at: "2026-12-04T11:00:00Z"}]};""")
    out = page.wait(f'loadOomMonitor({{id: "/c"}}, "newrelic", [], {SYSTEM})')
    assert out["extra"] == 1 and out["hiddenNamespaces"] == ["kube-system"]
    status = page.element("oom-monitor")["innerHTML"]
    assert "New Relic: 1 OOM kill in" in status and "1 more in system namespaces (kube-system)" in status


def test_a_workloads_view_count_is_red_only_when_something_is_critical(page):
    """Two warnings show an amber 2, not a red one."""
    assert page.call("worstTone", [{"severity": "MEDIUM"}, {"severity": "MEDIUM"}]) == "warning"
    assert page.call("worstTone", [{"severity": "MEDIUM"}, {"severity": "HIGH"}]) == "critical"
    assert page.call("worstTone", []) is None


def test_why_pools_are_flagged_is_one_closed_section_with_each_workload_once(page):
    """A DaemonSet over its memory request in every pool is one row naming the pools, and the explanation is said once."""
    agent = {"namespace": "security", "workload": "DaemonSet/agent", "memory": 0.4, "memory_request": 0.25}
    by_pool = {"web": {"over_memory": [agent]}, "jobs": {"over_memory": [agent]},
               "orders": {"over_memory": [{"namespace": "orders", "workload": "Deployment/api", "memory": 96, "memory_request": 80}]}}
    rows = page.call("overMemoryRows", by_pool)
    assert [(r["workload"], r["pools"]) for r in rows] == [("DaemonSet/agent", ["web", "jobs"]), ("Deployment/api", ["orders"])]
    assert rows[0]["memory"] == 0.8 and rows[0]["memory_request"] == 0.5
    html = page.call("poolWhyHtml", [{"pool": "web", "req_cpu": 90, "alloc_cpu": 100, "req_mem": 1, "alloc_mem": 100}], by_pool, 0.8)
    assert html.startswith('<details class="aks-part pool-why-part">') and "<details open" not in html
    assert "1 pool over 80% reserved · 2 workloads using more memory than they reserve" in html
    assert html.count("holds that room") == 1
    assert page.call("poolWhyHtml", [], {}, 0.8) == ""


def test_what_s_wrong_now_is_red_when_a_workload_is_critical_and_names_three_rollouts(page):
    groups = [{"severity": "MEDIUM", "namespace": "a", "workload": "Deployment/x", "signals": []},
              {"severity": "HIGH", "namespace": "a", "workload": "Deployment/y", "signals": []}]
    red, amber = (page.call("aksPart", "problems", "One row per workload", 2, tone, "") for tone in ("critical", True))
    assert 'data-tone="critical"' in red and '<span class="pill critical"' in red
    assert "data-tone" not in amber and '<span class="pill warning"' in amber
    assert page.call("worstTone", groups) == "critical"
    verdict = {"only_counts": False, "critical": 1, "cluster": [], "leftover": 0, "rolling": [], "missing": [], "read": [],
               "rolled_out": [f"ns/Deployment/w{i}" for i in range(26)]}
    html = page.call("verdictHtml", verdict, {}, 2)
    assert "rolled out in the last 24 h: ns/Deployment/w0, ns/Deployment/w1, ns/Deployment/w2" in html
    assert "and 23 more" in html and "ns/Deployment/w25" not in html.split('title="')[0]


def scope_page():
    page = Page()
    page.run("""state.subscriptions = [{ id: "s1", name: "Sub", state: "Enabled" }];
        state.scope.subs = new Set(["s1"]);
        state.groups = ["a-rg", "b-rg", "c-rg"].map((name) => ({ name, subscription_id: "s1", tags: {} }));
        state.groupsFor = subsKey(state.scope.subs);
        state.applied = { subs: new Set(["s1"]), groupSel: new Set(), tags: {}, groupRows: state.groups,
          allGroups: state.groups, narrowed: false };
        globalThis.key = (name) => groupKey(state.groups.find((g) => g.name === name));
        globalThis.tick = (name, checked) => $("rg-picks").listeners.change[0]({ target: { dataset: { key: key(name) }, checked } });
        renderGroupPicks(); renderScopeBar();""")
    return page


def picks(page):
    return {"state": page.element("rg-picks-state")["textContent"], "apply_disabled": page.element("scope-apply")["disabled"],
            "pending": page.element("scope-pending-text")["textContent"], "button": page.element("rgs-button")["textContent"],
            "ticked": page.js('$("rg-picks").innerHTML.split("checked").length - 1'),
            "groups": sorted(page.js("[...state.scope.groups]"))}


def test_clear_unticks_every_resource_group_and_apply_waits_for_one():
    page = scope_page()
    assert picks(page)["ticked"] == 3 and not picks(page)["apply_disabled"]
    page.run('$("rgs-none").listeners.click[0]()')
    now = picks(page)
    assert now["ticked"] == 0 and now["state"].startswith("No group ticked") and now["button"] == "None ticked"
    assert now["apply_disabled"] and "no resource group ticked" in now["pending"]
    applied = page.js("state.applied")
    page.wait('$("scope-apply").listeners.click[0]()')
    assert page.js("state.applied") == applied  # nothing applied, least of all "all"

    page.run('tick("b-rg", true)')
    now = picks(page)
    assert now["groups"] == [page.js('key("b-rg")')] and now["ticked"] == 1 and not now["apply_disabled"]
    page.run('tick("b-rg", false)')  # the last one: none again, no longer refused
    assert picks(page)["apply_disabled"] and picks(page)["ticked"] == 0
    page.run('$("rgs-all").listeners.click[0]()')
    now = picks(page)
    assert now["ticked"] == 3 and now["groups"] == [] and not now["apply_disabled"]
    page.run('tick("a-rg", false); tick("b-rg", false); tick("c-rg", false);')  # one by one from "all"
    assert picks(page)["ticked"] == 0 and picks(page)["apply_disabled"]  # none, never read back as "all"


def test_clear_shown_unticks_only_what_the_search_shows():
    page = scope_page()
    page.run('$("rg-pick-filter").value = "a-"; renderGroupPicks();')
    assert page.element("rgs-none")["textContent"] == "Clear shown (1)"
    page.run('$("rgs-none").listeners.click[0]()')
    assert picks(page)["groups"] == sorted([page.js('key("b-rg")'), page.js('key("c-rg")')])
    assert not picks(page)["apply_disabled"]


UNDER_AKS = "/subscriptions/s1/resourcegroups/rg/providers/microsoft.containerservice/managedclusters/shop-aks"


def test_a_resource_opened_from_another_resource_has_a_way_back_to_the_tab_you_were_on(page):
    page.run(f"""state.view = "browse"; state.target = {{ kind: "resource", id: "{UNDER_AKS}", name: "shop-aks" }};
      state.snapshot = {{ tenant_id: "t", root_id: "{UNDER_AKS}", nodes: [{{ id: "{UNDER_AKS}", name: "shop-aks" }}] }};
      state.detailNode = "{UNDER_AKS}"; state.detailTab = "nodes"; state.wayBack = [];
      rememberWayBack({{ kind: "resource", id: "{UNDER_SET}" }}, false);
      rememberWayBack({{ kind: "resource", id: "{UNDER_AKS.upper()}" }}, false);""")  # checking the same one again adds nothing
    assert page.js("state.wayBack.length") == 1 and "← Back to shop-aks" in page.js("wayBackHtml()")
    page.run(f"""globalThis.__started = []; startSnapshot = (v, o) => __started.push([v, o]);
      __fire(document, "[data-way-back]");""")
    assert page.js("state.pendingDetail") == {"node": UNDER_AKS, "tab": "nodes"}
    assert page.js("__started") == [[{"kind": "resource", "id": UNDER_AKS, "name": "shop-aks"}, {"back": True}]]
    page.run(f'rememberWayBack({{ kind: "resource", id: "{UNDER_AKS}" }}, true);')  # arriving back drops that step
    assert page.js("state.wayBack") == [] and page.js("wayBackHtml()") == ""
    page.run(f"""rememberWayBack({{ kind: "resource", id: "{UNDER_SET}" }}, false); state.view = "triage";
      rememberWayBack({{ kind: "resource", id: "{UNDER_SET}" }}, false);""")
    assert page.js("state.wayBack") == []  # opened from Triage: no way back to a resource page


def test_the_way_back_is_in_the_resource_header(page):
    page.run(f"""state.view = "browse"; state.wayBack = [{{ target: {{ kind: "resource", id: "{UNDER_AKS}" }}, node: "{UNDER_AKS}", tab: "overview", name: "shop-aks" }}];
      state.snapshot = {{ tenant_id: "t", root_id: "{UNDER_SET}", nodes: [{{ id: "{UNDER_SET}", name: "pool-vmss", readable: true,
        status: "healthy", type: SCALE_SET_TYPE, display_type: "VM Scale Set", resource_group: "mc", location: "x" }}] }};
      try {{ showDetail("{UNDER_SET}", "overview"); }} catch (e) {{ /* the fake page has no header buttons to wire */ }}""")
    assert "← Back to shop-aks" in page.js('$("detail").innerHTML')
