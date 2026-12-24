"""The page's own functions, run in V8 with the real scripts: what they return and draw, not what their source says."""
import json
import re
from pathlib import Path

import pytest

from tests.page import Page

STATIC = Path(__file__).resolve().parents[1] / "healthconsole" / "web" / "static"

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


def test_secrets_draw_the_kept_list_while_vaults_are_still_read(page):
    page.at("2026-12-10T14:05:00Z")
    page.run('''exportLabel = () => {}; filtersOn = () => []; state.view = "secrets"; state.secretsView = "vaults"; state.secretsFilter = "problems";
        state.secrets = { scanning: "Reading vaults", result: { rows: [], errors: [], vaults: 2, critical_days: 7,
          warn_days: 30, kept: { vaults: 2, oldest: "2026-12-10T10:00:00Z", refresh_hours: 3 } } };
        renderSecrets();''')
    assert page.element("secrets-meta")["textContent"].endswith("· reading now")  # no read time until it finishes
    page.run('state.secrets = { ...state.secrets, scanning: null, at: new Date() }; renderSecrets();')
    assert re.search(r"· read \d", page.element("secrets-meta")["textContent"])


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


def test_security_filter_redraws_once_when_typing_pauses(page):
    page.run("""globalThis.drawn = 0; renderSecurity = () => { drawn += 1; }; __timers.length = 0;
      for (const fn of $("sec-filter").listeners.input) { fn(); fn(); fn(); }""")
    assert page.js("drawn") == 0
    page.run("__runTimers();")
    assert page.js("drawn") == 1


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
            "now": {"state": "Unavailable", "summary": "1 out of 1 virtual machines are unavailable.", "since": "2026-12-04T11:50:00Z"},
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
    head = html.split("<h4")[0]
    assert '<span class="pill critical"' in head and "<strong>Unavailable now</strong>" in head and "10 min ago" in head  # what you came for
    assert "1 out of 1 virtual machines are unavailable." in head and "Its health changed" not in head
    assert "<strong>aks-web-vmss000003</strong> (removed since)" in head  # Azure's events about an instance that is gone
    assert html.index("<h4>Instances now</h4>") < html.index("<h4 data-fold>Removed since") < html.index("<h4>Day by day")
    assert "deallocated" in html.split("<h4>Instances now</h4>")[1].split("<h4")[0]
    removed = html.split("<h4 data-fold>Removed since")[1].split("<h4")[0]
    assert "(1 instance replaced in 30 days, 1 after Azure&#39;s own events)" in removed.replace("'", "&#39;")
    assert removed.count("<strong>aks-web-vmss") == 1 and "None raised" not in removed  # one row each, not a block each
    day = html.split("<h4>Day by day")[1]
    assert "Its health changed on 1 of the last 30 days" in day and "60 health events" in day.split("</p>")[0]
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


def test_a_node_named_in_the_cluster_now_opens_that_node_s_page(page):
    page.run('state.exploreNode = { id: "/c/aks" }; globalThis.__shown = []; showDetail = (...a) => __shown.push(a);'
             '__fire(document, "[data-glance]", { glance: JSON.stringify({ tab: "nodes", node: "aks-web-vmss000003" }) });')
    assert page.js("__shown") == [["/c/aks", "nodes", {"push": True, "sub": {"node": "aks-web-vmss000003"}}]]
    page.run('__fire(document, "[data-glance]", { glance: JSON.stringify({ tab: "nodes", problems: true }) });')
    assert page.js("__shown[1]") == ["/c/aks", "nodes", {"push": True, "sub": {}}]  # the tab: nodes to look at come first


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


def test_what_runs_on_a_plan_lists_its_apps_and_a_problem_joins_needs_attention(page):
    app = {"id": "/subscriptions/s1/resourceGroups/rg/providers/Microsoft.Web/sites/shop-jobs", "name": "shop-jobs",
           "type": "microsoft.web/sites", "display_type": "Function App", "group": "rg", "via": "named", "compute": False,
           "health": "Unavailable", "health_summary": "Stopped"}
    data = {"groups": [], "truncated": False, "errors": [], "resources": [app]}
    html = page.call("runsOnHtml", data, False, "hosted")
    assert "What runs on it" in html and "Resource group" in html and "Found in" not in html and "named in its settings" not in html
    assert "where it runs" in html and "Found from" not in html and 'data-list="hosted"' in html
    assert page.call("runsOnAttentionRows", data, "hosted")[0][2] == "Function App running on it · Resource Health: Stopped"
    page.run(f"""
      const node = {{ id: "/s/plan", type: "microsoft.web/serverfarms" }}; state.exploreNode = node; globalThis.__asked = [];
      exploreGet = (view) => {{ __asked.push(view); return Promise.resolve({json.dumps(data)}); }};
      globalThis.__attn = []; $("ov-under").insertAdjacentHTML = (where, html) => __attn.push(html);
      $("ov-hosted").classList.add("hidden"); globalThis.__done = renderHosted(node);""")
    page.wait("__done")
    assert page.js("__asked") == ["hosted"] and not page.js('$("ov-hosted").classList.contains("hidden")')
    assert "shop-jobs is unavailable now" in page.js("__attn[0]") and "What runs on it" in page.js('$("ov-hosted").innerHTML')
    page.run("""state.exploreNode = { id: "/s/web" }; $("ov-hosted").classList.add("hidden");
      exploreGet = () => Promise.resolve({ resources: [], groups: [], errors: [] }); globalThis.__done = renderHosted(state.exploreNode);""")
    page.wait("__done")
    assert page.js('$("ov-hosted").classList.contains("hidden")')  # hosts nothing: no card


def test_overview_asks_what_runs_on_a_readable_resource(page):
    page.run("""globalThis.__hosted = []; renderHosted = (node) => __hosted.push(node.id);
      exploreGet = () => new Promise(() => {}); api = () => new Promise(() => {});
      const node = { id: "/s/plan", name: "plan", type: "microsoft.web/serverfarms", readable: true, signals: [] };
      state.exploreNode = node; tabOverview(node, $("tab-body"));""")
    assert page.js("__hosted") == ["/s/plan"] and 'id="ov-hosted"' in page.js('$("tab-body").innerHTML')


def test_overview_of_a_deleted_resource_says_so_and_offers_no_pim(page):
    page.run("""exploreGet = () => new Promise(() => {}); api = () => new Promise(() => {});
      const gone = { id: "/s/vm", name: "vm", type: "microsoft.compute/virtualmachines", readable: false,
        signals: [{ source: "access", name: "deleted", status: "unknown", detail: "This resource no longer exists: gone." }] };
      state.exploreNode = gone; tabOverview(gone, $("tab-body"));""")
    html = page.js('$("tab-body").innerHTML')
    assert "This resource no longer exists: gone." in html and "may no longer exist" not in html and "pim-hints" not in html
    page.run("""const hidden = { id: "/s/vm", name: "vm", type: "microsoft.compute/virtualmachines", readable: false,
        signals: [{ source: "access", name: "readable", status: "unknown", detail: "No access to x: needs Reader." }] };
      state.exploreNode = hidden; tabOverview(hidden, $("tab-body"));""")
    html = page.js('$("tab-body").innerHTML')
    assert "may no longer exist" in html and "pim-hints" in html


def test_the_scaling_tab_draws_each_item_s_rules_under_the_table(page):
    item = {"kind": "autoscale", "name": "shop-autoscale", "current": 2, "min": "1", "max": "4", "status": "healthy", "detail": "",
            "profiles": [{"name": "Nights", "when": "Always, when no scheduled profile applies", "min": "1", "default": "1", "max": "1",
                          "rules": []}]}
    page.run(f"""exploreGet = () => Promise.resolve({json.dumps({"items": [item], "note": "", "errors": []})});
      globalThis.__done = tabScaling({{ id: "/s/plan" }}, $("tab-body"));""")
    page.wait("__done")
    html = page.js('$("tab-body").innerHTML')
    assert "autoscale: shop-autoscale" in html and "Nights" in html and "No rules: it stays at the default count" in html


def test_the_scaling_tab_spells_out_each_profile_s_rules_and_a_resource_s_own_settings(page):
    rule = {"metric": "CpuPercentage", "of": "", "of_id": "", "condition": "average over 10 min > 70", "then": "add 2 instances",
            "cooldown": "5 min"}
    queue = {**rule, "metric": "ActiveMessages", "of": "orders", "of_id": "/subscriptions/s1/x/orders"}
    item = {"kind": "autoscale", "name": "shop-autoscale", "profiles": [
        {"name": "Business hours", "when": "Every Mon from 08:00 (UTC)", "min": "2", "default": "3", "max": "10", "rules": [rule, queue]},
        {"name": "Nights", "when": "Always, when no scheduled profile applies", "min": "1", "default": "1", "max": "1", "rules": []}]}
    html = page.call("scaleRulesHtml", item)
    assert "autoscale: shop-autoscale" in html and "Every Mon from 08:00 (UTC) · 2 to 10 instances, 3 when the metrics" in html
    assert "this resource" in html and "orders" in html and "average over 10 min &gt; 70" in html and "add 2 instances" in html
    assert "No rules: it stays at the default count" in html
    own = page.call("scaleRulesHtml", {"kind": "cluster autoscaler", "name": "shop", "settings": [["Which pool it grows first", "random"]]})
    assert "<th>Setting</th>" in own and "Which pool it grows first" in own
    assert "<th>Rule</th>" in page.call("scaleRulesHtml", {"kind": "replicas", "name": "api", "settings": [["web", "http"]]})
    assert page.call("scaleRulesHtml", {"kind": "node pool", "name": "user"}) == ""


def test_a_resource_underneath_opens_in_its_own_check_on_the_right_tab(page):
    page.run('globalThis.__started = []; startSnapshot = (v) => __started.push(v);'
             f'__fire(document, "[data-open-under]", {{ openUnder: JSON.stringify({{ id: "{UNDER_SET}", tab: "instances" }}) }});')
    assert page.js("state.pendingDetail") == {"node": UNDER_SET.lower(), "tab": "instances", "sub": {}}
    assert page.js("__started") == [{"kind": "resource", "id": UNDER_SET, "name": "pool-vmss"}]
    page.run(f'showKeptCheck = (t) => t.id === "{UNDER_SET}"; __started.length = 0;'  # checked minutes ago: shown, not checked
             f'__fire(document, "[data-open-under]", {{ openUnder: JSON.stringify({{ id: "{UNDER_SET}", tab: "instances" }}) }});')
    assert page.js("__started") == []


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


AKS_PAGE = (f'{{ id: "{UNDER_AKS}", name: "shop-aks", readable: true, status: "healthy", type: AKS_TYPE,'
            ' display_type: "Kubernetes service", resource_group: "rg", location: "x" }')


def resource_page(page, node=AKS_PAGE, root=UNDER_AKS):
    """A resource's page drawn without its tabs' reads (their own tests cover those), opened from Triage."""
    page.run(f"""renderTab = () => {{}}; checkDiagnostics = () => {{}}; $("detail").querySelector = () => ({{ addEventListener() {{}} }});
      state.target = {{ kind: "resource", id: "{root}", name: "shop-aks", depth: 0 }};
      state.snapshot = {{ tenant_id: "t", root_id: "{root}", nodes: [{node}] }};
      showView("triage"); showView("browse"); showDetail("{root}", "overview");""")


def test_every_page_has_an_address_that_opens_it_again(page):
    route = {"view": "browse", "id": UNDER_AKS, "tab": "nodes", "sub": {"pool": "web"}}
    address = page.call("routeHash", route)
    assert address == f"#/resource?id={UNDER_AKS}&tab=nodes&pool=web"  # the ID reads as it is
    assert page.call("parseRoute", address) == route
    group = {"view": "browse", "rg": "s1/shop-rg", "open": UNDER_AKS, "tab": "overview", "sub": {}}
    assert page.call("parseRoute", page.call("routeHash", group)) == group
    assert page.call("parseRoute", "#/cost") == {"view": "cost"}
    assert "depth" not in page.call("parseRoute", f"#/resource?id={UNDER_AKS}&depth=9&evil=1")  # out of range: dropped
    for wrong in ["#/resource?id=javascript:alert(1)", "#/group?rg=no-subscription", "#key=" + "k" * 40, "", "#/../x",
                  "#/resource-group?rg=x", "#/subscription?id=<b>"]:
        assert page.call("parseRoute", wrong) is None


def test_a_view_s_sub_tab_is_in_its_address_and_back_goes_tab_by_tab(page):
    assert page.call("parseRoute", "#/security?part=audit") == {"view": "security", "part": "audit"}
    assert page.call("parseRoute", "#/security?part=nope") == {"view": "security"}  # not one of its sub-tabs: the view
    page.run('showView("cost"); showCostSub("waste");')
    assert page.js("location.hash") == "#/cost?part=waste"
    page.run('showCostSub("spend"); history.back();')
    assert page.js("state.costSub") == "waste" and page.js("location.hash") == "#/cost?part=waste"


def test_a_group_s_and_a_subscription_s_page_have_their_own_address(page):
    sub = "3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c"
    group = {"view": "browse", "page": "group", "rg": f"{sub}/shop-rg"}
    assert page.call("routeHash", group) == f"#/resource-group?rg={sub}/shop-rg"
    assert page.call("parseRoute", page.call("routeHash", group)) == group
    subscription = {"view": "browse", "page": "subscription", "subscription": sub}
    assert page.call("parseRoute", page.call("routeHash", subscription)) == subscription
    page.run(f'state.view = "browse"; state.groupSummary = "{sub}/shop-rg";')
    assert page.js("currentRoute()") == group and page.js("pageTitle().resource") == "shop-rg"
    page.run(f'state.groupSummary = null; state.subSummary = "{sub}";')
    assert page.js("currentRoute()") == subscription


def test_app_registrations_list_one_row_per_app_and_key_vaults_one_per_item(page):
    item = {"app_id": "a1", "vault": "shop-app", "kind": "secret", "subscription_id": "s1", "note": "", "expires": "2026-12-12"}
    rows = [{**item, "name": "one", "status": "critical", "days_left": 3}, {**item, "name": "two", "status": "warning", "days_left": 20}]
    page.run(f"""exportLabel = () => {{}}; filtersOn = () => []; state.secretsFilter = "problems"; state.secretsView = "apps";
      renderSecretsList({{ rows: [], errors: [] }}, {json.dumps(rows)}, "Needs action", {{ text: "", hidden: 0 }});""")
    apps = page.js('$("secrets-body").innerHTML')
    assert apps.count("data-secrets-app=") == 1 and "2 secret(s) and certificate(s)" in apps  # both under the one app
    page.run(f"""state.secretsView = "vaults";
      renderSecretsList({{ rows: [], errors: [] }}, {json.dumps(rows)}, "Needs action", {{ text: "", hidden: 4 }});""")
    vaults = page.js('$("secrets-body").innerHTML')
    assert "data-secrets-app=" not in vaults and vaults.count("<tr") == 3  # header and one row per item
    page.run('renderSecretsList({ rows: [], errors: [] }, [], "Needs action", { text: "", hidden: 4 });')
    assert "4 expired more than 90 days ago and are hidden" in page.js('$("secrets-body").innerHTML')


def test_the_checked_resource_s_name_and_actions_are_the_page_s_header_once(page):
    resource_page(page)
    assert "shop-aks" in page.js('$("res-title").innerHTML') and "Kubernetes service · x" in page.js('$("res-title").innerHTML')
    assert not any(page.js(f'$("{i}").classList.contains("hidden")') for i in ("res-title", "res-refresh", "res-portal"))
    assert page.js('$("res-portal").href') == f"https://portal.azure.com/#@t/resource{UNDER_AKS}"  # in its own directory
    detail = page.js('$("detail").innerHTML')
    assert "explore-head" not in detail and "data-watch" not in detail  # Watch only in the action row
    page.run('renderPlace(state.target);')
    assert "← Back to triage" in page.js('$("crumbs").innerHTML')  # Back leads the breadcrumb


def test_a_resource_opened_in_a_group_s_check_keeps_its_own_header(page):
    resource_page(page)
    page.run('state.target = { kind: "group", group: "s1/rg", name: "rg" }; showDetail(state.snapshot.root_id, "overview");')
    assert page.js('$("res-title").classList.contains("hidden")') and page.js('$("res-portal").classList.contains("hidden")')
    detail = page.js('$("detail").innerHTML')
    assert "explore-head" in detail and "data-watch" in detail and "Check from here" in detail


def test_refresh_this_tab_reads_only_the_open_resource_again(page):
    resource_page(page)
    page.run(f"""exploreCache.set("{UNDER_AKS}|details|{{}}", 1); exploreCache.set("/other|details|{{}}", 2);
      globalThis.__drawn = []; renderTab = (n, tab) => __drawn.push([n.name, tab, state.fresh]);""")
    page.run('__fire(document, "[data-tab-refresh]");')
    assert page.js("__drawn") == [["shop-aks", "overview", 1]]  # asked of Azure, not the server's cache
    assert page.js("[...exploreCache.keys()]") == ["/other|details|{}"]


def test_back_leaves_the_resource_for_the_page_you_came_from_never_another_tab(page):
    resource_page(page)
    assert "← Back to triage" in page.js("backLinkHtml()")  # opened from Triage
    page.run('showDetail(state.snapshot.root_id, "timeline", { push: true });')
    page.run('openSub("nodes", { pool: "web" }); setSubTitle("Pool - web"); openSub("nodes", { node: "n1" }); setSubTitle("n1");')
    assert page.js("location.hash").endswith("&tab=nodes&node=n1")
    assert "← Back to triage" in page.js("backLinkHtml()")  # tabs and pages inside the resource are skipped
    page.run('__fire(document, "[data-nav-back]");')
    assert page.js("location.hash") == "#/triage"  # one click, past every tab visited
    page.run("history.forward();")  # the browser's own Back and Forward still step through them
    assert page.js("location.hash").endswith("/shop-aks")
    page.run("history.forward();")
    assert page.js("location.hash").endswith("&tab=timeline")
    assert "← Back to triage" in page.js("backLinkHtml()")


def test_a_resource_checked_minutes_ago_opens_from_that_check_and_an_older_one_is_checked_again(page):
    resource_page(page)
    page.run(f"""keepCheck(state.target, state.snapshot); globalThis.__started = []; startSnapshot = (t, o) => __started.push([t.id, o]);
      renderSnapshot = () => {{ const p = state.pendingDetail, n = state.snapshot.nodes.find((x) => sameId(x.id, p.node)); showDetail(n.id, p.tab, {{ sub: p.sub }}); }};
      renderPlace = () => {{}}; renderResources = () => {{}}; refreshWatchButtons = () => {{}}; state.target = {{ kind: "resource", id: "{UNDER_SET}" }};""")
    route = {"view": "browse", "id": UNDER_AKS.upper(), "tab": "nodes", "sub": {"pool": "web"}}
    page.call("openRoute", route)
    assert page.js("__started") == []  # no new check
    assert page.js("[state.target.id, state.detailTab, state.subPage]") == [UNDER_AKS, "nodes", {"pool": "web"}]
    page.run(f'state.keptChecks.get(checkKey({{ kind: "resource", id: "{UNDER_AKS}" }})).at -= (KEPT_CHECK_MINUTES + 1) * 60000;'
             f'state.target = {{ kind: "resource", id: "{UNDER_SET}" }};')
    page.call("openRoute", route)
    assert page.js("__started") == [[UNDER_AKS.upper(), {"depth": 0}]]
    assert page.js("state.pendingDetail") == {"node": UNDER_AKS.upper(), "tab": "nodes", "sub": {"pool": "web"}}


NODES = {"available": True, "pool_requests_warn": 0.8, "pools": [{"pool": "web", "nodes": 2, "mode": "User"}],
         "nodes": [{"name": f"web-{i}", "pool": "web", "status": "healthy", "ready": True, "problems": [], "events": [],
                    "pods": {"placed": 5, "not_ready": 2 if i == 1 else 0}} for i in (0, 1)]}


@pytest.mark.parametrize("sub, has, lacks", [
    ({}, ["Nodes to look at (1)", "web-1", "All 2 nodes ›", "2 pods on it not ready"], ["web-0", "Where you are in Nodes"]),
    ({"list": "all"}, ["All 2 nodes", "web-0", "web-1", "nodes-filter"], ["Nodes to look at"]),
    ({"pool": "web"}, ["Pool - web", "Its nodes", "web-0"], ["Nodes to look at"]),
    ({"node": "web-1"}, ["Pool - web", "web-1", "detail of web-1"], ["web-0"]),
    ({"node": "gone-7"}, ["isn't in this cluster now"], ["web-0", "web-1"]),
])
def test_nodes_opens_on_the_nodes_to_look_at_and_drills_into_pools_and_nodes(page, sub, has, lacks):
    page.run(f"""exploreGet = (view) => Promise.resolve(view === "nodes" ? {json.dumps(NODES)} : {{ available: true, nodes: {{}} }});
      nodeDetailHtml = (r) => "detail of " + r.name; state.subPage = {json.dumps(sub)}; state.exploreNode = {{ id: "/c/aks" }};
      globalThis.__body = {{ innerHTML: "", querySelector: () => ({{}}), querySelectorAll: () => [] }};
      setSubTitle = (t) => {{ state.subTitle = t; }};
      globalThis.__done = tabNodes({{ id: "/c/aks" }}, __body);""")
    page.wait("__done")
    shown = page.js('__body.innerHTML + $("nodes-table").innerHTML + $("node-page").innerHTML')
    if "node" in sub and sub["node"].startswith("web"):  # back on a list, the node opened is marked
        page.run('state.subPage = { list: "all" }; globalThis.__done = tabNodes({ id: "/c/aks" }, __body);')
        page.wait("__done")
        assert page.js('$("nodes-table").innerHTML').count("✓ followed") == 1
    for text in has:
        assert text in shown
    for text in lacks:
        assert text not in shown


def test_a_workload_page_has_an_address_and_its_back_link_is_the_browser_s_back_when_the_list_came_before(page):
    assert page.call("parseWorkloadKey", "shop|Deployment|web") == {"namespace": "shop", "kind": "Deployment", "workload": "web"}
    assert page.call("parseWorkloadKey", "shop|web") is None and page.call("parseWorkloadKey", None) is None
    page.run("""closeWorkloadPage = () => { globalThis.__closed = (globalThis.__closed || 0) + 1; }; globalThis.__backs = 0;
      history.back = () => __backs++;
      const here = { view: "browse", id: "/subscriptions/s/x", tab: "workloads", sub: { wl: "shop|Deployment|web" } };
      currentRoute = () => state.subPage.wl ? here : { ...here, sub: {} }; state.subPage = here.sub;
      history.replaceState({ hash: routeHash(here), back: { hash: routeHash({ ...here, sub: {} }), title: { tab: "Workloads" } } }, "");
      leaveWorkloadPage({});""")
    assert page.js("[__backs, globalThis.__closed || 0]") == [1, 0]  # the list was the page before: Back
    page.run("""history.replaceState({ hash: routeHash({ view: "browse", id: "/subscriptions/s/x", tab: "workloads", sub: { wl: "shop|Deployment|web" } }),
      back: { hash: "#/triage", title: { view: "Triage" } } }, ""); leaveWorkloadPage({});""")
    assert page.js("[__backs, __closed, state.subPage]") == [1, 1, {}]  # opened from Triage: back to its lists, a new page
    assert page.js("location.hash") == "#/resource?id=/subscriptions/s/x&tab=workloads"


def test_oom_kills_on_workloads_are_one_line_per_workload_with_its_kills_under_it(page):
    kill = lambda pod, at, node: {"namespace": "shop", "owner": "ReplicaSet image-resizer-5d9f8c7b6", "workload": "Deployment/image-resizer",
                                  "pod": pod, "container": "c", "node": node, "killed_at": at}
    rows = [kill("a", "2026-12-06T12:00:00Z", "n1"), {**kill("x", "2026-12-06T11:00:00Z", "n1"), "workload": "Job/nightly"},
            kill("b", "2026-12-06T10:00:00Z", "n2")]
    html = page.call("oomByWorkloadHtml", rows)
    assert html.count('<details class="oom-group">') == 2
    first, second = html.split('<details class="oom-group">')[1:]
    assert "2 OOM kills" in first and "on 2 nodes" in first and ">image-resizer<" in first and '&quot;kind&quot;:&quot;Deployment&quot;' in first
    assert "1 OOM kill<" in second and "nightly" in second


def test_spotlight_outlines_what_a_click_led_to_for_a_moment_and_again_on_a_second_click(page):
    page.run("""globalThis.__el = { classList: { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); },
      contains(c) { return this.set.has(c); } }, offsetWidth: 0 }; __timers = []; spotlight(__el); spotlight(__el); spotlight(null);""")
    assert page.js('[__el.classList.contains("spotlight"), __timers.length]') == [True, 1]  # a second click: one outline
    page.run("__runTimers()")
    assert page.js('__el.classList.contains("spotlight")') is False


def test_a_tab_s_page_opened_from_a_link_lands_on_its_trail_with_its_first_card_outlined(page):
    page.run("""globalThis.__did = []; scrollUnderPinned = (el) => __did.push(["scroll", el.id]); spotlight = (el) => __did.push(["spot", el.id]);
      globalThis.__body = { querySelector: (s) => s === ".trail" ? { id: "trail" } : s === ".section" ? { id: "card" } : null };
      state.subLanding = true; __timers = []; landOnSub(__body); landOnSub(__body); __runTimers();""")
    assert page.js("__did") == [["scroll", "trail"], ["spot", "card"]]  # once: a redraw after it stays put
    page.run("__did = []; state.subLanding = false; landOnSub(__body); __runTimers();")
    assert page.js("__did") == []  # Back or a redraw: no jump


def test_back_to_a_resource_finds_the_link_it_was_left_by_exactly_not_a_resource_under_it(page):
    page.run("""const el = (dataset, tag = "BUTTON") => ({ tagName: tag, dataset });
      globalThis.__root = { querySelectorAll: () => [el({ openUnder: JSON.stringify({ id: "/S/x/vmss/a/virtualMachines/0" }) }),
        el({ openUnder: JSON.stringify({ id: "/S/x/vmss/a", tab: "instances" }) }), el({ id: "/s/x/vmss/b" })] };""")
    assert page.js('JSON.parse(linkTo(__root, "/s/x/vmss/a").dataset.openUnder).tab') == "instances"  # JSON field, any case
    assert page.js('linkTo(__root, "/s/x/vmss/b").dataset.id') == "/s/x/vmss/b"
    assert page.js('linkTo(__root, "/s/x/vmss/c")') is None


def test_every_view_opens_resources_and_groups_the_same_way_and_back_outlines_the_row(page):
    page.run("""globalThis.__started = []; startSnapshot = (t) => __started.push(t); showKeptCheck = () => false;
      history.replaceState({ hash: "#/cost", route: { view: "cost" } }, "");
      openResource({ kind: "group", group: "s1/shop-rg", name: "shop-rg" });""")
    assert page.js("history.state.leftTo") == "s1/shop-rg" and page.js("__started[0].group") == "s1/shop-rg"
    assert page.js("state.pendingDetail") is None  # a group opens on its own page, not a tab of one of its resources
    page.run("""openResource({ kind: "resource", id: "/s/x/vault", name: "vault" }, { tab: "timeline" });""")
    assert page.js("state.pendingDetail") == {"node": "/s/x/vault", "tab": "timeline", "sub": {}}
    page.run("""globalThis.__did = []; markCameFrom = (t, row) => __did.push(["row", row.name]); spotlight = (el) => __did.push(["spot", el.name]);
      const row = { name: "vault-row", offsetParent: {}, matches: (s) => s === "tr", closest: (s) => (s === "table" ? {} : row), scrollIntoView() {} };
      const link = { dataset: { open: JSON.stringify({ kind: "resource", id: "/S/x/vault" }) }, closest: () => row };
      $("view-cost").querySelectorAll = () => [link]; __timers = [];
      landInView("cost", "/s/x/vault"); landInView("cost", "/s/x/gone", 0, 2); __runTimers();""")
    assert page.js("__did") == [["row", "vault-row"]]  # the row it was opened from, once; a gone row is let go


def test_back_outlines_the_row_that_was_clicked_when_several_open_the_same_resource(page):
    """Readiness lists one cluster on several rows: Back went to the first of them, off screen from the one clicked."""
    page.run("""globalThis.__started = []; startSnapshot = (t) => __started.push(t); showKeptCheck = () => false;
      history.replaceState({ hash: "#/readiness", route: { view: "readiness" } }, "");
      const view = { querySelectorAll: () => __rows };
      const mk = (name) => { const r = { name, isConnected: true, offsetParent: {}, dataset: { open: JSON.stringify({ kind: "resource", id: "/s/x/aks" }) },
        matches: (s) => s === "tr", scrollIntoView() {}, contains: (el) => el === r }; r.closest = (s) => (s === "table" ? {} : s === "#tab-body, section.view" ? view : r); return r; };
      globalThis.__rows = [mk("first"), mk("second")];
      lastControl = __rows[1];
      openResource({ kind: "resource", id: "/s/x/aks", name: "aks" });""")
    assert page.js("history.state.leftAt") == 1
    page.run("""globalThis.__did = []; markCameFrom = (t, row) => __did.push(row.name);
      $("view-readiness").querySelectorAll = () => __rows; __timers = [];
      landInView("readiness", "/s/x/aks", history.state.leftAt); __runTimers();""")
    assert page.js("__did") == ["second"]

def test_investigate_s_pod_step_links_to_its_workload_and_node_pages(page):
    found = {"cluster_id": "/s/x/aks", "cluster_name": "aks", "namespace": "shop", "controller_kind": "ReplicaSet",
             "controller": "web-7d4b9c8f6", "node": "aks-web-0"}
    html = page.call("invPodPagesHtml", found)
    assert "Its workload, Deployment/web ›" in html and "Its node, aks-web-0 ›" in html
    page.run(f"""globalThis.__opened = []; openResource = (t, d) => __opened.push([t.id, d]);
      const b = {{ dataset: {{ invPage: {json.dumps(json.dumps({"cluster": {"kind": "resource", "id": "/s/x/aks"}, "tab": "workloads", "sub": {"wl": "shop|Deployment|web"}}))} }} }};
      __fire($("view-investigate"), "[data-inv-page]", b.dataset);""")
    assert page.js("__opened") == [["/s/x/aks", {"tab": "workloads", "sub": {"wl": "shop|Deployment|web"}}]]
    assert page.call("invPodPagesHtml", {**found, "controller_kind": "", "node": ""}) == ""  # nothing known: no links


def test_the_overview_counts_pending_pods_no_node_holds_yet(page):
    pod = lambda name, phase, ready=1: {"pod": name, "phase": phase, "ready": ready, "containers": 1, "leftover": False}
    data = {"available": True, "source": "kubernetes", "nodes": [{"name": "a", "ready": True, "pods": {"not_ready": 1},
            "pod_list": [pod("ok", "Running"), pod("bad", "Running", 0)]}], "unplaced": [pod("waiting", "Pending", 0)]}
    texts = [r[0] for r in page.call("aksCriticalRows", data)]
    assert "2 of 3 pods not ready" in texts and "1 pod Pending (not placed or not started)" in texts


def test_investigate_s_steps_have_an_address_and_back_closes_the_deeper_one_without_reading_again(page):
    app = "/subscriptions/s1/resourceGroups/rg/providers/microsoft.insights/components/shop"
    route = {"view": "investigate", "inv": {"app": app, "op": {"operation": "GET /cart", "role": "web"},
                                            "req": {"trace": "abc", "at": "2026-12-06T10:00:00Z", "instance": "web-1"}}}
    address = page.call("routeHash", route)
    assert address.startswith(f"#/investigate?app={app}&op=") and page.call("parseRoute", address) == route
    assert page.call("parseRoute", "#/investigate?app=javascript:x") is None
    assert page.call("parseRoute", f"#/investigate?app={app}&op=[1]&req=nope") == {"view": "investigate", "inv": {"app": app}}
    page.run(f"""globalThis.__read = []; loadInvestigate = async () => __read.push("apps"); loadInvOperations = async () => __read.push("ops");
      loadInvSamples = async () => __read.push("samples"); loadInvRequest = async () => __read.push("request");
      loadInvPod = async () => __read.push("pod"); showInvSub = () => {{}};
      inv.component = "{app}"; inv.op = {json.dumps(route["inv"]["op"])}; inv.request = {json.dumps(route["inv"]["req"])}; inv.pod = {{ instance: "web-1" }};
      for (const id of ["inv-ops", "inv-samples", "inv-request", "inv-pod"]) $(id).classList.remove("hidden");""")
    page.wait(f"restoreInvestigate({json.dumps(route['inv'])})")  # Back from the pod to the request
    assert page.js("__read") == [] and page.js('$("inv-pod").classList.contains("hidden")')
    assert not page.js('$("inv-request").classList.contains("hidden")')
    page.wait(f"restoreInvestigate({json.dumps({**route['inv'], 'pod': {'instance': 'web-1'}})})")  # Forward: the pod read again
    assert page.js("__read") == ["pod"]


def test_settings_opened_from_a_rule_link_says_where_back_goes(page):
    page.run("""history.replaceState({ hash: "#/cost", route: { view: "cost" } }, "");
      openSetting("summary.budget_warn_percent");""")
    assert page.js("history.state.back") is not None and "← Back to" in page.js('$("settings-back").innerHTML')
    page.run('showView("triage");')
    assert page.js('$("settings-back").innerHTML') == ""  # only on the visit a rule link opened




def test_a_landed_card_stays_under_the_header_while_cards_above_it_fill_until_the_person_scrolls(page):
    page.run("""globalThis.__aims = []; scrollUnderPinned = (el, gap, how) => __aims.push(how || "smooth");
      globalThis.__ro = null; globalThis.ResizeObserver = class { constructor(cb) { this.cb = cb; }
        observe() { __ro = this.cb; } disconnect() { __ro = null; } };
      globalThis.__on = {}; addEventListener = (e, f) => { __on[e] = f; }; removeEventListener = (e) => { delete __on[e]; };
      const el = { isConnected: true }; __timers = [];
      holdUnderPinned(el, { isConnected: true }); __timers = __timers.filter((t) => t.ms < 8000); __runTimers();
      __ro(); __ro();""")  # the glance card grows twice
    assert page.js("__aims") == ["auto", "auto"]
    page.run('__on.wheel(); if (__ro) __ro();')
    assert page.js("__aims") == ["auto", "auto"] and page.js("__ro") is None  # the person scrolled: left where they are


def test_a_click_inside_a_workloads_panel_is_not_taken_for_a_page_link(page):
    page.run("""globalThis.__opened = []; openSub = (...a) => __opened.push(a); globalThis.__errs = [];
      const panel = { dataset: { sub: "problems" } }, link = { dataset: { sub: JSON.stringify({ tab: "nodes", sub: { pool: "web" } }) } };
      const click = (hit) => { const event = new Event("click", { target: { closest: (s) => hit(s), matches: () => false, dataset: {} } });
        for (const fn of document.listeners.click || []) { try { fn(event); } catch (e) { if (/JSON/.test(e.message)) __errs.push(e.message); } }
        return event.defaultPrevented; };
      globalThis.__panel = click((s) => (s.includes("[data-sub]") && !s.startsWith("button") ? panel : null));
      globalThis.__link = click((s) => (s.includes("data-sub") ? link : null));""")
    assert page.js("__errs") == [] and page.js("__panel") is False  # a filter inside the panel still works
    assert page.js("__opened") == [["nodes", {"pool": "web"}]]


def test_back_from_a_tab_s_own_page_lands_on_the_link_it_was_opened_by(page):
    page.run("""history.replaceState({ hash: "#/resource?id=/s/aks&tab=nodes", route: { view: "browse", id: "/s/aks", tab: "nodes" } }, "");
      state.exploreNode = { id: "/s/aks" }; showDetail = () => {};
      const pool = JSON.stringify({ tab: "nodes", sub: { pool: "catalog" } });
      lastControl = { isConnected: true, dataset: { sub: pool }, closest: (s) => (s === "#tab-body" ? {} : null) };
      openSub("nodes", { pool: "catalog" }); globalThis.__pool = pool;""")
    assert page.js("history.state.leftTo") == page.js("__pool")  # Back to Nodes outlines that link, in view
    page.run("""lastControl = { isConnected: true, dataset: { x: "1" }, closest: () => null };
      history.replaceState({ hash: "#/x", route: { view: "browse" } }, ""); openSub("nodes", {});""")
    assert page.js("history.state.leftTo") is None  # a control outside the tab isn't a link to land on



def test_on_a_pool_s_page_its_nodes_link_shows_its_list_instead_of_opening_the_same_page(page):
    page.run(f"""exploreGet = (view) => Promise.resolve(view === "nodes" ? {json.dumps(NODES)} : {{ available: true, nodes: {{}} }});
      state.subPage = {{ pool: "web" }}; state.exploreNode = {{ id: "/c/aks" }}; setSubTitle = () => {{}};
      globalThis.__page = {{}}; globalThis.__opened = []; openSub = (...a) => __opened.push(a);
      globalThis.__body = {{ innerHTML: "", querySelector: () => __page, querySelectorAll: () => [] }};
      globalThis.__done = tabNodes({{ id: "/c/aks" }}, __body);""")
    page.wait("__done")
    link = lambda pick: ('__page.onclick({ target: { closest: (s) => s === "[data-goto-nodes]" ? { dataset: { gotoNodes: '
                         f'{json.dumps(json.dumps(pick))} }} }} : null }} }});')
    page.run(link({"pool": "web", "problems": True}))
    assert page.js("__opened") == [] and page.js('$("nodes-problems").checked') is True  # its own list, problems only
    assert page.js('$("nodes-table").innerHTML').count("data-node-name") == 1
    assert page.js('(() => { const h = $("pool-nodes"); return (h.closest("section, .card") || h).classList.contains("spotlight"); })()')
    page.run(link({"pool": "api"}))
    assert page.js("__opened") == [["nodes", {"pool": "api"}]]  # another pool: its page


def test_a_duration_past_two_days_reads_in_days_not_hours(page):
    assert page.call("duration", 25 * 60) == "25 min"
    assert page.call("duration", 5 * 3600 + 20 * 60) == "5 h 20 min"
    assert page.call("duration", 239 * 3600 + 53 * 60) == "about 10 days"
    assert page.call("duration", 50 * 3600) == "about 2 days"


def test_triage_s_line_says_pods_were_not_checked_until_the_pod_check_ran(page):
    page.run("""state.triageData = { subscriptions: 1, cards: [{ key: "aks", items: [], status: null, clusters: 2 }, { key: "alerts", items: [] }] };
      state.aksSweep = null; renderTriageSummary();""")
    line = page.js('$("triage-summary").textContent')
    assert "No problems in 1 subscription(s) across 2 areas that were read" in line
    assert "Pods in 2 AKS cluster(s) aren't checked yet" in line
    page.run("""state.aksSweep = { result: { rows: [{ status: "critical" }, { status: "healthy" }] } }; renderTriageSummary();""")
    line = page.js('$("triage-summary").textContent')
    assert "that were read" not in line and "The pod check found problems in 1 of 2 cluster(s)" in line
    page.run("""state.triageData.cards[0].clusters = 0; state.aksSweep = null; renderTriageSummary();""")
    assert "Pods" not in page.js('$("triage-summary").textContent')  # no cluster in scope: nothing to say


def test_triage_s_aks_card_is_grey_until_the_pod_check_runs_then_takes_its_colour(page):
    aks = {"key": "aks", "title": "AKS clusters", "description": "", "items": [], "status": None, "clusters": 2}
    page.run(f"""state.triageData = {{ subscriptions: 1, cards: [{json.dumps(aks)}] }}; state.aksSweep = null;
      const classes = new Set(["card", "unknown"]), line = {{ innerHTML: "" }};
      globalThis.__card = {{ classList: {{ add: (c) => classes.add(c), remove: (...cs) => cs.forEach((c) => classes.delete(c)) }},
        querySelector: (s) => (s === ".aks-state" ? line : null), classes, line }};
      document.querySelector = (s) => (s === '[data-card="aks"]' ? __card : null);""")
    html = page.call("renderCard", aks)
    assert html.startswith('<div class="card unknown ') and "aren't checked yet" in html and "Nothing found" not in html
    assert 'id="aks-sweep-run" class="primary"' in html  # the next step stands out
    assert page.call("triageRank", aks) < page.call("triageRank", {"key": "alerts", "items": []})
    page.run("""state.aksSweep = { result: { clusters: 2, counts: {}, rows: [{ status: "warning", problems: ["x"] }, { status: "healthy" }] } }; renderAksSweep();""")
    assert page.js("[...__card.classes].sort()") == ["card", "warning"] and "checked yet" not in page.js("__card.line.innerHTML")
    page.run("""state.aksSweep = { result: { clusters: 2, counts: {}, rows: [{ status: "healthy" }] } }; renderAksSweep();""")
    assert page.js("[...__card.classes].sort()") == ["card", "clear"] and "No problem in the clusters" in page.js("__card.line.innerHTML")
    assert "Nothing found" in page.call("renderCard", {**aks, "clusters": 0})  # no cluster in scope: a plain card


def test_triage_s_aks_count_and_chip_count_the_clusters_the_pod_check_flags(page):
    one = {"id": "/s/a/clusters/one", "name": "one", "status": "warning"}
    aks = {"key": "aks", "title": "AKS clusters", "description": "", "items": [one], "status": "warning", "clusters": 3}
    page.run(f"""state.triageData = {{ subscriptions: 1, cards: [{json.dumps(aks)}] }}; state.aksSweep = null;
      const count = {{ textContent: "" }}, h3 = {{ childNodes: [{{ nodeType: 3, textContent: "AKS clusters" }}] }};
      globalThis.__card = document.createElement("div"); __card.classList.add("card"); __card.dataset.card = "aks";
      __card.querySelector = (s) => (s === "h3 .count" ? count : s === "h3" ? h3 : null);
      document.querySelector = (s) => (s === '[data-card="aks"]' ? __card : null);
      $("triage-cards").children = [__card];""")
    assert '<span class="count">1</span>' in page.call("renderCard", aks)  # settings only, before the pod check
    rows = [{"id": "/s/a/CLUSTERS/One", "status": "warning"}, {"id": "/s/b/clusters/two", "status": "critical"},
            {"id": "/s/c/clusters/three", "status": "unknown"}, {"id": "/s/d/clusters/four", "status": "healthy"}]
    rows = [{"name": r["id"].rsplit("/", 1)[1], "problems": ["x"], **r} for r in rows]
    page.run(f"""state.aksSweep = {{ result: {{ clusters: 4, counts: {{}}, rows: {json.dumps(rows)} }}, at: Date.now() }};
      renderAksSweep(); triageChips();""")
    assert page.js('__card.querySelector("h3 .count").textContent') == 2  # one (both ways, once) and two
    assert '<span class="chip-n">2</span>' in page.js('$("triage-chips").innerHTML')
    assert '<span class="count">2</span>' in page.call("renderCard", aks)  # a redraw keeps it


def _triage_with_aks(page, pod_check):
    page.run(f"""state.triagePodCheck = {json.dumps(pod_check)}; globalThis.__sweeps = 0;
      currentScope = () => ({{ subscriptions: ["s1"], label: "one" }}); scopeNotices = () => "";
      loadServiceNowCards = loadMonitorCards = loadAppInsightsCard = loadAiModelsCard = () => {{}};
      runAksSweep = () => {{ __sweeps++; }};
      api = async () => ({{ subscriptions: 1, cards: [{{ key: "aks", title: "AKS clusters", description: "", items: [], status: null, clusters: 2 }}] }});""")


def test_the_pod_check_setting_runs_it_each_time_triage_reads_its_cards(page):
    _triage_with_aks(page, True)
    page.wait("loadTriage()")
    assert page.js("__sweeps") == 1
    page.wait("loadTriage({ inPlace: true })")  # Refresh and auto-refresh check pods again: a new problem shows up
    assert page.js("__sweeps") == 2
    page.run('state.aksSweep = { running: "Reading pods" };')
    page.wait("loadTriage({ inPlace: true })")  # never a second check on top of one still running
    assert page.js("__sweeps") == 2


def test_without_the_setting_refresh_keeps_the_pod_check_dated_and_never_all_clear(page):
    _triage_with_aks(page, False)
    page.wait("loadTriage()")
    assert page.js("__sweeps") == 0
    page.run("""state.aksSweep = { result: { clusters: 2, counts: {}, rows: [{ status: "healthy" }] }, at: Date.now() - 600000 };""")
    page.wait("loadTriage({ inPlace: true })")  # the cards are newer than the check now
    assert page.js("!!state.aksSweep.result")  # same scope: kept, not thrown away
    aks = page.js("state.triageData.cards[0]")
    assert page.js(f"aksCardState({json.dumps(aks)}).tone") == "unknown"  # grey, not green
    assert "may have changed since" in page.js(f"aksCardState({json.dumps(aks)}).line")
    assert "may have changed since: Check again" in page.js('$("triage-summary").textContent')
    page.run("""state.aksSweep.result.rows = [{ status: "critical" }];""")
    assert page.js(f"aksCardState({json.dumps(aks)}).tone") == "critical"  # a problem it found still counts
    assert "Pods as checked at" in page.js(f"aksCardState({json.dumps(aks)}).line")
    page.run("""state.aksSweep.at = Date.now() + 1000;""")
    assert page.js(f"aksCardState({json.dumps(aks)}).line") == "<p class=\"ok\">✓ No problem in the clusters' settings</p>"
    page.run("""currentScope = () => ({ subscriptions: ["s2"], label: "two" });""")
    page.wait("loadTriage()")
    assert page.js("state.aksSweep") is None  # another scope: the old check says nothing about it


def test_a_running_pod_check_keeps_the_last_result_on_the_card(page):
    page.run("""state.triageLast = { at: Date.now() - 1000 };
      state.aksSweep = { running: "Reading pods", last: { result: { rows: [{ status: "warning" }] }, at: Date.now() } };""")
    assert page.call("aksCardState", {"key": "aks", "items": [], "status": None, "clusters": 1})["tone"] == "warning"


def test_top_consumers_say_what_each_share_is_and_flag_cpu_reserved_and_unused(page):
    top = {"available": True, "cpu_idle": 0.3, "cpu_idle_rule": {"basis": "threshold", "setting": "aks.cpu_idle_percent", "value": "under 30% of the request"},
           "by_cpu": [{"namespace": "orders", "workload": "Deployment/order-service", "pod_count": 20, "pools": ["orders"], "pods": [],
                       "cpu": 6600, "cpu_request": 160000, "memory": 96.3 * 1024, "memory_request": 80 * 1024}]}
    pools = [{"alloc_cpu": 1144000, "alloc_mem": 2939 * 1024}]
    html = page.call("topConsumersHtml", top, pools, "cpu")
    assert "reserves 14% of the cluster's CPU for pods · uses under 1%" in html  # not "1%" under a 160-core reservation
    assert "reserves 3% of the cluster's memory for pods · uses 3%" in html
    assert "uses 4% of what it reserves: 153 cores reserved and unused" in html
    assert "uses more than it reserves: 120%" in html and "under 30% of the request" in html


# ------------------------------------------------------------------ Azure's diagnostics: what happened vs settings

DIAG_RESULTS = [
    {"name": "crash", "title": "Startup issues", "status": "critical", "times": ["2026-12-07T08:40:00Z"],
     "insights": [{"status": "critical", "text": "App crashed", "details": []}]},
    {"name": "trigger", "title": "Not triggering", "status": "critical",
     "times": ["2026-12-07T08:35:00Z", "2026-12-07T08:42:00Z"], "insights": []},
    {"name": "dup", "title": "Duplicate connection", "status": "critical", "times": [],
     "insights": [{"status": "critical", "text": "Duplicate connections", "details": []}]},
    {"name": "hc", "title": "Health Check", "status": "warning", "times": [], "insights": []},
    {"name": "nodata", "title": "CPU usage", "status": "warning", "insights": []},
    {"name": "fine", "title": "Fine one", "status": "healthy", "times": [], "insights": []},
]


def test_the_diagnostics_count_leaves_out_warnings_without_a_time(page):
    page.run("globalThis.__badge = null; setTabBadge = (key, count, tone, o) => { __badge = { key, count, tone, title: o.title }; };")
    page.call("diagnosticsBadge", "/r", DIAG_RESULTS)
    badge = page.js("__badge")
    assert (badge["count"], badge["tone"]) == (3, "critical")  # 2 that happened + 1 critical without a time
    assert "2 of Azure's detectors found something that happened" in badge["title"]
    assert "1 a critical finding without a time" in badge["title"] and "not counted: 2 warning(s)" in badge["title"]


def test_triage_runs_one_alerting_resource_s_diagnostics_on_click_and_shows_what_happened_newest_first(page):
    alert = {"id": "/R", "name": "func", "status": "critical", "detail": "Sev1 fired"}
    page.run(f"""state.diagQuick = {{}}; globalThis.__reads = [];
      exploreGet = async (view, node, params) => {{ __reads.push(params);
        return params.plan ? {{ supported: true, detectors: {json.dumps([{"name": r["name"]} for r in DIAG_RESULTS])} }}
          : {json.dumps(DIAG_RESULTS)}.find((r) => r.name === params.detector); }};""")
    card = page.call("renderCard", {"key": "alerts", "title": "Fired alerts", "description": "", "items": [alert], "status": "critical"})
    assert "data-diag-quick" in card and page.js("__reads.length") == 0  # nothing runs until it's clicked
    other = page.call("renderCard", {"key": "failed", "title": "Failed", "description": "", "items": [alert], "status": "warning"})
    assert "data-diag-quick" not in other
    page.wait('runDiagQuick({ id: "/R", name: "func" })')
    html = page.call("diagQuickHtml", "/r")
    assert html.index("Not triggering") < html.index("Startup issues") < html.index("Duplicate connection")
    assert "Azure gave no time" in html and "+2 warning(s) without a time" in html and "Fine one" not in html
    assert "Azure's diagnostics for <strong>func</strong>" in html  # says which resource it checked
    assert "data-diag-open" in html and page.js('state.diagChecked.has("/R")')  # the resource's tab won't read them again


def test_a_tool_s_alerting_entity_offers_diagnostics_for_its_resource_not_its_group(page):
    group = {"id": "/subscriptions/s/resourceGroups/rg", "name": "rg", "display_type": "Resource group"}
    site = {"id": "/S", "name": "func", "display_type": "Function App"}
    assert page.call("diagQuickFor", [group])["button"] == ""
    both = page.call("diagQuickFor", [group, site])
    assert "Run Azure&#39;s diagnostics</button>" in both["button"] and "▶" not in both["button"] and "diag-pick" not in both["button"]  # one: no picker
    assert 'data-diag-for="/s"' in both["box"] and "func" in both["button"]  # named in its title


def test_a_type_without_detectors_hides_its_diagnostics_button_after_the_first_click(page):
    vm = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vm1"
    other_vm = vm.replace("vm1", "vm2")
    slot = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/sites/app/slots/stage"
    assert page.call("diagTypeOf", slot) == "microsoft.web/sites/slots"
    assert "data-diag-quick" in page.call("diagQuickButton", other_vm, "vm2")
    page.run("""state.diagQuick = {}; state.diagNoTypes = new Set();
      exploreGet = async () => ({ supported: false, detectors: [] });""")
    page.wait(f'runDiagQuick({{ id: "{vm}", name: "vm1" }})')
    assert page.call("diagQuickButton", other_vm, "vm2") == ""  # the same type: hidden
    assert "data-diag-quick" in page.call("diagQuickButton", slot, "stage")  # another type keeps it
    assert "<strong>vm1</strong>: none, Azure has no diagnostics for this resource type (microsoft.compute/virtualmachines)" in page.call("diagQuickHtml", vm.lower())
    page.run("""state.diagNoTypes = new Set(); exploreGet = async () => ({ supported: false, unavailable: "it answered 401", detectors: [] });""")
    page.wait(f'runDiagQuick({{ id: "{vm}", name: "vm1" }})')
    assert "data-diag-quick" in page.call("diagQuickButton", other_vm, "vm2")  # a refusal isn't remembered


def test_a_new_check_keeps_detector_answers_under_ten_minutes_old_and_reads_the_rest_again(page):
    page.run("""globalThis.__asked = []; api = async (path, o) => { __asked.push(path + JSON.stringify(o.params)); return {}; };
      exploreCache.clear();""")
    page.wait('exploreGet("diagnostics", { id: "/R/Site" }, { detector: "crash" })')
    page.wait('exploreGet("details", { id: "/R/Site" })')
    page.wait('exploreGet("diagnostics", { id: "/r/site" }, { detector: "crash" })')
    assert page.js("__asked.length") == 2  # Triage's spelling of the ID and the check's share one answer
    page.run("clearExploreCache();")
    page.wait('exploreGet("diagnostics", { id: "/r/site" }, { detector: "crash" })')
    page.wait('exploreGet("details", { id: "/r/site" })')
    assert page.js("__asked.length") == 3  # only the details were read again
    page.run("""for (const key of exploreAt.keys()) exploreAt.set(key, Date.now() - 11 * 60000); clearExploreCache();""")
    page.wait('exploreGet("diagnostics", { id: "/r/site" }, { detector: "crash" })')
    assert page.js("__asked.length") == 4  # older than the server's copy: asked again


def test_an_entity_offers_one_diagnostics_button_per_exact_match_up_to_three(page):
    group = {"id": "/subscriptions/s/resourceGroups/rg", "name": "rg", "display_type": "Resource group", "confidence": "name"}
    funcs = [{"id": f"/F{i}", "name": f"func{i}", "display_type": "Function App", "confidence": "exact"} for i in range(5)]
    by_name = {"id": "/N", "name": "named", "display_type": "Function App", "confidence": "name"}
    two = page.call("diagQuickFor", [funcs[0], funcs[1], group])
    assert "diag-pick" in two["button"] and "Run Azure's diagnostics on… (2)" in two["button"]  # one action, then pick
    assert two["button"].count("data-diag-quick") == 2 and "func0</button>" in two["button"] and "func1</button>" in two["button"]
    assert 'data-diag-for="/f0"' in two["box"] and 'data-diag-for="/f1"' in two["box"]  # each its own results
    many = page.call("diagQuickFor", [*funcs, by_name])["button"]
    assert many.count("data-diag-quick") == 3 and "(5)" in many and "+2 more" in many and "named</button>" not in many
    only_named = page.call("diagQuickFor", [group, by_name])["button"]
    assert only_named.count("data-diag-quick") == 1 and "diag-pick" not in only_named  # no green chip: the name match


def test_a_triage_card_shows_its_worst_five_then_show_all_and_never_scrolls_inside(page):
    items = [{"id": f"/R{i}", "name": f"r{i}", "status": "critical", "detail": "Sev1"} for i in range(7)]
    card = page.call("renderCard", {"key": "failed", "title": "Failed", "description": "", "items": items, "status": "critical"})
    assert 'class="card-list"' in card and card.count("<li ") == 7  # all drawn; style.css hides past the fifth
    assert "Show all 7" in card and "past-card" in card
    four = page.call("renderCard", {"key": "failed", "title": "Failed", "description": "", "items": items[:4], "status": "critical"})
    assert "Show all 4" in four and "past-card" not in four  # only a summary-level persona folds four
    assert "Show all" not in page.call("renderCard", {"key": "failed", "title": "F", "description": "", "items": items[:3], "status": "critical"})
    css = (STATIC / "style.css").read_text()
    shown, summary = page.js("[CARD_ITEMS, SUMMARY_ITEMS]")
    assert f".card-list > li:nth-child(n+{shown + 1}) {{ display: none; }}" in css
    assert f".persona-summary .card-list > li:nth-child(n+{summary + 1}) {{ display: none; }}" in css
    assert re.search(r"\.card ul\.card-list \{ max-height: none; overflow: visible;", css)
    row, gap = page.js("[CARD_ROW, CARD_GAP]")
    assert f".packed {{ grid-auto-rows: {row}px; row-gap: 0; align-items: start; }}" in css  # packCards' units match the grid
    assert f".packed > * {{ margin-bottom: {gap}px; }}" in css
    page_html = (STATIC.parent / "templates" / "index.html").read_text()
    packed_at = css.index(".packed { grid-auto-rows")
    for grid in ("triage-cards", "vuln-platform", "summary-cards"):  # Triage, Security's platform cards, Summary
        classes = re.search(rf'id="{grid}" class="([^"]*)"', page_html).group(1).split()
        assert "packed" in classes, grid
        for cls in classes:  # a later gap on the grid's own class would give every 4 px row a gap
            for rule in re.finditer(rf"\n\.{re.escape(cls)} \{{[^}}]*\bgap:", css):
                assert rule.start() < packed_at, (grid, cls)
    assert page.js("[cardSpan(0), cardSpan(100), cardSpan(101)]") == [1, 28, 29]  # (100 + 12) / 4, rounded up


def test_a_triage_row_keeps_its_actions_on_one_line_and_folds_alert_names(page):
    alert = {"id": "/R", "name": "agw", "status": "critical", "detail": "26 alerts · worst Sev1", "names": ["a", "b", "c"]}
    card = page.call("renderCard", {"key": "alerts", "title": "Fired alerts", "description": "", "items": [alert], "status": "critical"})
    actions = re.search(r'<div class="row-actions">(.*?)</div>', card, re.S).group(1)
    for control in ("data-go", "data-diag-quick", "data-watch"):
        assert control in actions, control
    assert actions.count("data-go") == 1 and "Timeline" not in actions  # one way to the page
    assert "data-focus" not in card and "Timeline" not in card and ">Open</button>" in actions  # one label everywhere
    assert "<summary>Show 3 alert names</summary>" in card and "26 alerts · worst Sev1" in card
    one = page.call("alertNamesHtml", ["cpu"])
    assert "Alert: cpu" in one and "<details" not in one


def test_a_resource_opened_from_another_view_starts_at_its_top_on_the_named_tab_with_nothing_outlined(page):
    page.run("""globalThis.__did = []; scrollUnderPinned = () => {}; spotlight = (el) => __did.push(el.name);
      showKeptCheck = () => true; const scroller = { scrollTop: 480 }; scrollerOf = () => scroller; globalThis.__scroller = scroller;
      const card = { name: "attention", classList: { contains: () => false }, parentElement: { closest: () => null },
        querySelector: (s) => (s === ".pill.critical" ? {} : null), closest: () => null };
      globalThis.__body = { isConnected: true, querySelectorAll: () => [card] };
      state.view = "summary"; __timers = [];
      openResource({ kind: "resource", id: "/s/x", name: "x" }, { tab: "vulnerabilities" });""")
    assert page.js("state.pendingDetail.tab") == "vulnerabilities" and page.js("state.tabLanding") == {"id": "/s/x"}
    page.run("landOnTab({ id: '/S/X' }, __body); __runTimers();")
    assert page.js("__scroller.scrollTop") == 0 and page.js("__did") == []  # its top; the worst card isn't outlined
    page.run("state.view = 'browse'; state.tabLanding = null; openResource({ kind: 'resource', id: '/s/y', name: 'y' });")
    assert page.js("state.tabLanding") is None  # within Browse, a link to another resource sets no landing


def test_back_to_a_resource_still_outlines_the_link_it_was_left_by(page):
    page.run("""globalThis.__did = []; scrollUnderPinned = () => {}; spotlight = (el) => __did.push(el.name); holdUnderPinned = () => {};
      const link = { name: "to-z", dataset: { open: JSON.stringify({ id: "/s/z" }) }, closest: () => null };
      globalThis.__body = { isConnected: true, querySelectorAll: () => [link] }; __timers = [];
      state.tabLanding = { id: "/s/x", left: "/s/z", at: 0 }; landOnTab({ id: "/s/x" }, __body); __runTimers();""")
    assert page.js("__did") == ["to-z"]


def test_a_tab_badge_is_red_only_when_something_it_counts_is_critical(page):
    page.run("""globalThis.__badges = {}; setTabBadge = (key, count, tone, o = {}) => { __badges[key] = { count, tone, title: o.title || "" }; };
      state.exploreNode = { id: "/r" };
      timelineData = async () => ({ all: [{ status: "warning" }, { status: "warning" }, { status: "healthy" }],
        results: [{ kind: "servicenow", raw: { incidents: [{ number: "INC1", title: "t", priority: 4 }] } },
          { kind: "newrelic", name: "New Relic", raw: { issues: [{ id: "i", title: "a", priority: "critical" }], entities: [] } }] });""")
    page.wait('renderOverviewEvents({ id: "/r", signals: [] })')
    timeline = page.js("__badges.timeline")
    assert (timeline["count"], timeline["tone"]) == (2, "warning") and "none critical" in timeline["title"]
    assert page.js("__badges.servicenow.tone") == "warning"  # a P4 incident isn't red
    assert page.js("__badges['tool-newrelic']") == {"count": 1, "tone": "critical", "title": ""}


def test_a_saved_scope_without_connections_shows_changed_while_connections_are_picked(page):
    page.run("""state.subscriptions = [{ id: "s1", name: "prod-1" }]; state.connDraft = { servicenow: "ServiceNow PROD" };
      state.savedScopes = [{ name: "PROD", subscriptions: ["prod-1"], resource_groups: [], tag_filters: {}, connections: {} }];
      renderConnectionPickers = () => {}; renderSubscriptions = () => {}; loadGroups = async () => {}; applyScope = () => {};
      renderSavedButton = () => {};""")
    page.wait("applySavedScope(state.savedScopes[0])")
    assert page.js("state.connDraft.servicenow") == "ServiceNow PROD"  # the views keep using the pick
    assert page.js("activeChanged()")  # but the saved scope doesn't hold it: Update is offered
    page.run('state.savedScopes[0].connections = { servicenow: "ServiceNow PROD" };')
    page.wait("applySavedScope(state.savedScopes[0])")
    assert not page.js("activeChanged()")


def test_what_changed_names_its_baseline_like_the_rest_of_the_console(page):
    page.run("""globalThis.__set = {}; setSummary = (key, html) => { __set[key] = html; };
      const yesterday = new Date(Date.now() - 86400000); yesterday.setHours(11, 58, 50, 0);
      state.summaryChanges = { expected: ["problems"], answered: new Set(["problems"]), missing: [], unread: [],
        since: yesterday.toISOString(), areas: { problems: { new: [], resolved: [] } } };
      renderSummaryChanges();""")
    html = page.js("__set.changes")
    assert "Compared with yesterday 11:58" in html and "nothing new or resolved" in html  # not "2026-12-07, 11:58:50 AM"
    assert ":50" not in html and "ago)" not in html
    assert page.js('midSentence("Today 09:00")') == "today 09:00" and page.js('midSentence("Mon, Dec 7 09:00")') == "Mon, Dec 7 09:00"


def test_every_summary_card_title_says_what_it_holds_on_hover(page):
    keys = page.js("Object.keys(SUMMARY_TITLES)")
    assert page.js("SUMMARY_TITLES.changes[0]") == "New and resolved"
    for key in keys:
        html = page.js(f'summaryCard("{key}", "")')
        assert 'class="title-tip" title="' in html, key  # each card, not only one
    page.run("state.summaryCfg = { compare_hours: 48 };")
    assert "at least 48 h old" in page.js('summaryCard("changes", "")')  # says the window it really uses


@pytest.mark.parametrize("deep", [True, False])
def test_a_readiness_section_that_did_not_run_is_unknown_and_says_how_to_add_it(page, deep):
    section = {"key": "hpas", "title": "HPAs", "description": "d", "items": [], "unchecked": [], "skipped": True}
    result = {"sections": [section], "counts": {"critical": 0, "warning": 0, "healthy": 0}, "peak_end": "2026-12-20",
              "days_to_peak_end": 12, "subscriptions": 1, "generated_at": "2026-12-08T10:00:00Z"}
    page.run(f'$("readiness-deep").checked = {json.dumps(deep)}; state.readiness = {{ result: {json.dumps(result)}, '
             'scopeKey: JSON.stringify(currentScope()) }; renderReadiness();')
    body = page.js('$("readiness-body").innerHTML')
    assert 'class="card unknown"' in body and '<span class="count">–</span>' in body and "✓" not in body
    assert ("Press Run again to add Kubernetes" in body) == deep and ("tick &quot;Kubernetes" in body or "tick \"Kubernetes" in body) != deep


def test_the_panes_height_ends_below_the_service_health_banner(page):
    # Each top bar ends lower down; the banner is the lowest, so the scroll area must start under it.
    page.run("""globalThis.__top = null; globalThis.scrollY = 0;
      document.documentElement.style.getPropertyValue = () => __top;
      document.documentElement.style.setProperty = (k, v) => { __top = v; };
      [".topbar", ".viewbar", ".scopebar"].forEach((q, i) => Object.assign(document.querySelector(q),
        { offsetParent: document.body, getBoundingClientRect: () => ({ bottom: 40 * (i + 1) }) }));
      Object.assign($("service-health"), { offsetParent: document.body, getBoundingClientRect: () => ({ bottom: 186 }) });
      fitTopChrome();""")
    assert page.js("__top") == "186px"


def test_a_section_marked_data_fold_opens_folded_and_its_header_toggles_it(page):
    page.run("""globalThis.__box = document.createElement("section"); const head = document.createElement("h3");
      head.setAttribute("data-fold", ""); buildSection(__box, head, []); globalThis.__head = head;
      globalThis.__header = { parentElement: __box, querySelector: (q) => (q.includes("[data-fold]") ? head : null) };
      globalThis.__press = (control) => toggleSectionFold({ target: { closest: (q) =>
        (q.startsWith(".section.foldable") ? __header : control && q.includes("button") ? {} : null) } });""")
    assert page.js('__box.classList.contains("folded") && __box.classList.contains("foldable")')
    assert page.js("__press(true)") is False and page.js('__box.classList.contains("folded")')  # a button inside the header
    assert page.js("__press(false)") is True and not page.js('__box.classList.contains("folded")')
    assert page.js('__head.getAttribute("aria-expanded")') == "true"  # the heading is the control, not the whole header
    assert page.js('__head.getAttribute("role")') == "button" and page.js("__head.tabIndex") == 0


def test_a_details_section_starts_open_stays_folded_by_hand_but_reopens_on_red_or_yellow(page):
    page.run("""globalThis.__make = () => { const box = document.createElement("section"); const head = document.createElement("h4");
        head.setAttribute("data-fold", "open"); head.setAttribute("data-fold-key", "details:storage");
        head.childNodes = [{ nodeType: 3, textContent: "Requests" }];
        buildSection(box, head, []); return box; };
      globalThis.__fold = (box) => toggleSectionFold({ target: { closest: (q) => (q.startsWith(".section.foldable")
        ? { parentElement: box, querySelector: () => null } : null) } });
      stored.set("ahc.folds", null);""")
    assert page.js('(() => { const b = __make(); return b.classList.contains("foldable") && !b.classList.contains("folded"); })()')
    assert page.js('__fold(__make())') is True and page.js('stored.json("ahc.folds", [])') == ["details:storage|Requests"]
    assert page.js('__make().classList.contains("folded")')  # the next storage account opens it folded
    page.run('globalThis.__tone = sectionTone; sectionTone = (box) => box.classList.add("tone-warning");')
    assert not page.js('__make().classList.contains("folded")')  # yellow now: shown however it was left
    page.run('sectionTone = __tone;')
    assert page.js('__fold(__make())') is True and page.js('stored.json("ahc.folds", [])') == []  # opened again: forgotten


def test_a_details_section_folds_by_its_heading_remembered_per_resource_type(page):
    html = page.js('detailsSectionHtml({ title: "Requests", note: "From Azure Monitor.", facts: [] }, '
                   '{ type: "microsoft.storage/storageaccounts" })')
    assert html.startswith('<h4 data-fold="open" data-fold-key="details:microsoft.storage/storageaccounts">Requests</h4>')


def test_a_jump_to_a_folded_section_opens_it(page):
    page.run("""globalThis.__box = document.createElement("section"); __box.classList.add("section", "folded");
      __box.matches = (q) => q === ".section.folded" && __box.classList.contains("folded"); openForJump(__box);""")
    assert not page.js('__box.classList.contains("folded")')


def test_a_section_without_data_fold_does_not_fold(page):
    page.run('globalThis.__box = document.createElement("section"); buildSection(__box, document.createElement("h3"), []);')
    assert not page.js('__box.classList.contains("foldable") || __box.classList.contains("folded")')


def test_scope_folds_show_their_count_as_a_badge(page):
    rows = [{"scope": "/subscriptions/a"}, {"scope": "/subscriptions/a"}, {"scope": "/subscriptions/b"}]
    html = page.js(f'groupedHtml("t", {json.dumps(rows)}, {{ groupOf: (r) => ({{ key: r.scope, label: r.scope, rank: 0 }}), body: () => "" }})')
    assert '<span class="badge count">2</span>' in html and '<span class="badge count">1</span>' in html


def _triage_cards(page):
    page.run("""globalThis.__card = (key, tone, title, count, byId) => {
        const c = document.createElement("div"); c.classList.add("card"); if (tone) c.classList.add(tone);
        if (byId) c.id = key; else c.dataset.card = key;
        const h3 = { childNodes: [{ nodeType: 3, textContent: title }] };
        c.querySelector = (q) => (q === "h3" ? h3 : q === "h3 .count" && count != null ? { textContent: count } : null);
        return c; };
      const loading = document.createElement("div"); loading.classList.add("card");  // a card still loading: no key yet
      $("triage-cards").children = [__card("alerts", "critical", "Fired alerts", "4"), __card("aks", "clear", "AKS clusters", "0"),
        __card("public_access", "", "Exposed to the internet", "15"), loading, __card("card-servicenow", "warning", "ServiceNow: open incidents", null, true)];
      triageChips();""")
    return page.js('$("triage-chips").innerHTML')


def test_triage_has_a_chip_per_card_in_page_order_with_its_colour_and_count(page):
    html = _triage_cards(page)
    keys = re.findall(r'data-card-jump="([^"]+)"', html)
    assert keys == ["alerts", "aks", "public_access", "card-servicenow"]  # the loading card joins once it has a key
    tones = re.findall(r'class="status-chip ([a-z]*)"', html)
    assert tones == ["critical", "healthy", "info", "warning"]
    assert '>Fired alerts <span class="chip-n">4</span>' in html and "ServiceNow: open incidents</button>" in html


def test_a_triage_chip_shows_its_card_and_stays_marked(page):
    _triage_cards(page)
    page.run("""globalThis.__spot = null; spotlightCard = (card, bar, key) => { __spot = [cardKey(card), key]; };
      const chip = { dataset: { cardJump: "aks" } };
      $("triage-chips").listeners.click[0]({ target: { closest: () => chip } }); triageChips();""")
    assert page.js("__spot") == ["aks", "aks"] and page.js("state.triageSpot") == "aks"
    assert re.search(r'data-card-jump="aks" aria-pressed="true"', page.js('$("triage-chips").innerHTML'))


def test_summary_status_chips_use_the_same_helper(page):
    page.run('state.summaryTones = { problems: "critical" }; state.summaryCards = ["problems"]; state.persona = null; renderSummaryStatus();')
    html = page.js('$("summary-status").innerHTML')
    assert 'class="status-chip critical"' in html and 'data-card-jump="problems"' in html and "red: show its card" in html


def test_a_pinned_bar_is_measured_by_its_border_box_so_layout_padding_counts(page):
    page.run("globalThis.__seen = null; pinHeights.observe = (el, options) => { __seen = options; }; pinUnder(document.createElement('div'), $('x'), '--h');")
    assert page.js("__seen") == {"box": "border-box"}


@pytest.mark.parametrize("bar_bottom,card_top,scrolls", [(-300, -200, True), (120, 100, True), (120, 200, False), (120, 700, True)])
def test_a_chip_scrolls_to_its_card_unless_it_is_already_in_view(page, bar_bottom, card_top, scrolls):
    page.run(f"""globalThis.__scrolled = false; globalThis.innerHeight = 900;
      const card = document.createElement("div"); card.getBoundingClientRect = () => ({{ top: {card_top} }});
      card.scrollIntoView = () => {{ __scrolled = true; }};
      const bar = document.createElement("div"); bar.getBoundingClientRect = () => ({{ bottom: {bar_bottom} }});
      spotlightCard(card, bar, "k");""")
    assert page.js("__scrolled") is scrolls


def test_a_group_check_names_another_group_only_on_the_rows_from_it(page):
    node = {"status": "healthy", "display_type": "Key Vault", "signals": [], "readable": True}
    nodes = [{**node, "id": "/x/home-kv", "name": "home-kv", "resource_group": "Shop-RG"},
             {**node, "id": "/x/dns", "name": "privatelink.vaultcore", "resource_group": "hub-dns-rg"}]
    page.run(f"""exportLabel = () => {{}}; filtersOn = () => [];
        renderGroupTable({{ kind: "group", root_id: "/subscriptions/s1/resourceGroups/shop-rg", nodes: {json.dumps(nodes)} }});""")
    html = page.js('$("graph").innerHTML')
    assert "<th>Resource group</th>" not in html
    assert "in hub-dns-rg" in html and "in Shop-RG" not in html  # the checked group, whatever its case, says nothing


def test_a_group_checks_why_is_the_signals_own_words(page):
    signal = {"name": "DeadletteredMessages (Average)", "status": "warning", "detail": "", "why": "DeadletteredMessages: 37 (yellow above 0)"}
    assert page.call("nodeWhy", {"signals": [signal], "readable": True}) == "DeadletteredMessages: 37 (yellow above 0)"
    del signal["why"]  # a check kept from before: never "name: " with nothing after it
    assert page.call("nodeWhy", {"signals": [signal], "readable": True}) == "DeadletteredMessages (Average)"


def test_facts_of_several_kinds_name_each_ones_kind_first(page):
    facts = [{"label": "orders", "value": "40 waiting", "status": "warning", "kind": "Queue"},
             {"label": "events / billing", "value": "3 dead-lettered", "status": "warning", "kind": "Subscription"}]
    html = page.call("factsHtml", {"facts": facts})
    assert html.count("<th>") == 0 and '<span class="muted">Subscription</span></td><td><span class="fact-label">events / billing</span></td>' in html
    plain = page.call("factsHtml", {"facts": [{"label": "SKU", "value": "Standard", "status": None}]})
    assert "muted" not in plain and plain.count("<td") == 3  # facts without a kind keep their three columns


def test_show_all_opens_a_card_on_any_page_not_only_triage(page):
    items = [{"id": f"/R{i}", "name": f"r{i}", "status": "critical", "detail": "old"} for i in range(8)]
    card_html = page.call("renderCard", {"key": "eol", "title": "End of life", "description": "", "items": items, "status": "critical"})
    assert "data-card-all>Show all 8</button>" in card_html
    page.run('''const card = document.createElement("div"), button = document.createElement("button");
        button.closest = (s) => (s === ".card" ? card : null); button.remove = () => { button.gone = true; };
        const target = { closest: (s) => (s === "[data-card-all]" ? button : null), matches: () => false, dataset: {} };
        for (const fn of document.listeners.click || []) fn(new Event("click", { target }));  // a Security card: no #triage-cards
        globalThis.__opened = card.classList.contains("show-all") && button.gone === true;''')
    assert page.js("__opened") is True


# ------------------------------------------------------------------ network tab

def test_the_network_tab_shows_only_when_the_server_says_it_has_a_network_path(page):
    assert page.js("TABS.find(([k]) => k === 'network')[2]({ network: true })") is True
    assert page.js("TABS.find(([k]) => k === 'network')[2]({ network: false })") is False


def test_a_dns_answer_that_differs_from_the_endpoint_is_drawn_red_and_escaped(page):
    endpoint = {"id": "/subscriptions/s/x/privateEndpoints/pe", "name": "pe<b>", "state": "Approved", "state_status": "healthy",
                "group": "blob", "zones": [], "names": [
                    {"fqdn": "st.blob.core.windows.net", "ip": "10.1.2.5", "dns_ips": ["10.1.2.9"], "zone": "privatelink.blob",
                     "status": "critical", "note": "The zone answers 10.1.2.9"},
                    {"fqdn": "st.file.core.windows.net", "ip": "10.1.2.6", "dns_ips": ["10.1.2.6"], "zone": "privatelink.file",
                     "status": "healthy", "note": ""}]}
    html = page.call("networkEndpointsHtml", [endpoint], True)
    rows = re.findall(r"<tr>(.*?)</tr>", html.split("<tbody>")[1])
    assert "critical" in rows[0] and "10.1.2.9" in rows[0] and "critical" not in rows[1]
    assert "pe&lt;b&gt;" in html and "pe<b>" not in html


def test_private_endpoints_none_shows_only_where_there_is_a_firewall(page):
    assert "public endpoint only" in page.call("networkEndpointsHtml", [], True)
    assert page.call("networkEndpointsHtml", [], False) == ""


def test_each_address_gets_its_commands_to_copy_for_both_systems(page):
    names = ["app.azurewebsites.net", "app.scm.azurewebsites.net"]
    html = page.call("networkCommandsHtml", [
        {"names": names, "address": "", "expect": "10.1.2.5", "port": 443,
         "unix": [f"nslookup {n}" for n in names] + [f"nc -vz {names[0]} 443"],
         "windows": [f"Resolve-DnsName {n}" for n in names] + [f"Test-NetConnection {names[0]} -Port 443"]},
        {"names": [], "address": "10.2.8.100", "expect": "10.2.8.100", "port": 80, "unix": ["nc -vz 10.2.8.100 80"],
         "windows": ["Test-NetConnection 10.2.8.100 -Port 80"]}])
    assert html.count("data-copy=") == 8 and html.count("<h5>") == 2
    assert "app.azurewebsites.net, app.scm.azurewebsites.net <span class=\"muted\">should answer 10.1.2.5 · port 443" in html
    assert "10.2.8.100 <span class=\"muted\">port 80</span>" in html  # an address alone: nothing to resolve
    assert html.index("nslookup") < html.index("Windows (PowerShell)") < html.index("Resolve-DnsName")


def test_a_network_section_puts_a_status_and_its_meaning_beside_each_row_and_escapes(page):
    rows = [{"cells": ["deny<b>", "10.0.0.4"], "status": "warning", "id": "/subscriptions/s/x", "note": "Nothing holds it"},
            {"cells": ["ok", "10.0.0.5"], "status": None, "id": None, "note": ""}]
    html = page.call("networkSectionHtml", {"kind": "routes", "title": "Routes", "note": "", "columns": ["Route", "Next hop"],
                                            "rows": rows})
    assert "<th>What it means</th>" in html and "Nothing holds it" in html and "deny&lt;b&gt;" in html
    plain = page.call("networkSectionHtml", {"kind": "x", "title": "T", "note": "", "columns": ["A"],
                                             "rows": [{"cells": ["a"], "status": None, "id": None, "note": ""}]})
    assert "What it means" not in plain
    assert page.call("networkSectionHtml", {"kind": "x", "title": "T", "note": "", "columns": ["A"], "rows": []}) == ""
    assert "applies nowhere" in page.call("networkSectionHtml", {"kind": "x", "title": "T", "note": "applies nowhere",
                                                                 "columns": ["A"], "rows": []})


def test_facts_show_what_a_red_value_means_beside_it(page):
    html = page.call("factsHtml", {"facts": [{"label": "Default route", "value": "none", "status": "critical",
                                              "note": "nodes can't reach the internet"}]})
    assert "nodes can&#39;t reach the internet" in html or "nodes can't reach the internet" in html
    assert html.count("<td") == 4  # label, value, status, what it means
    assert page.call("factsHtml", {"facts": [{"label": "A", "value": "b", "status": None}]}).count("<td") == 3


def test_network_changes_name_where_each_one_happened(page):
    html = page.call("networkChangesHtml", [{"at": "2026-12-15T10:00:00Z", "on": "endpoints-nsg", "type": "Update",
                                             "by": "someone", "changes": {"properties.securityRules": {}}}], "24")
    assert "endpoints-nsg: Update by someone" in html and 'id="net-window"' in html
    assert "No changes on the path in the last 24 h" in page.call("networkChangesHtml", [], "24")


def test_port_names_are_edited_one_per_line_and_compared_by_content(page):
    assert page.call("portNames", " 9449 = Payments API\n\n19100-19899=Vendor = agents\nbad line") == {
        "9449": "Payments API", "19100-19899": "Vendor = agents", "bad line": ""}  # the server refuses "bad line"
    box = page.call("fieldInput", {"name": "network.port_names", "type": "names", "value": {"9449": "Pay <api>"}})
    assert box.startswith("<textarea") and "9449 = Pay &lt;api&gt;</textarea>" in box
    assert page.js('sameSetting({"9449": "a"}, {"9449": "a"}) && sameSetting([22], [22]) && sameSetting(3, 3)')
    assert not page.js('sameSetting({"9449": "a"}, {"9449": "b"}) || sameSetting({}, null) || sameSetting([22], [23])')
    assert "Default: none." in page.call("settingRows", [{"name": "network.port_names", "type": "names", "value": {},
                                                          "default": {}, "help": "h"}])


def test_a_network_row_that_opens_another_resource_opens_its_tab_in_the_console(page):
    app = "/subscriptions/s/resourceGroups/app/providers/Microsoft.Web/sites/web<1>"
    html = page.call("networkSectionHtml", {"kind": "plan-apps", "title": "Apps", "note": "", "columns": ["App"], "rows": [
        {"cells": ["web<1>"], "status": None, "id": None, "note": "", "open": {"id": app, "tab": "network"}}]})
    assert 'data-net-open="{&quot;id&quot;:&quot;/subscriptions/s/resourceGroups/app/providers/Microsoft.Web/sites/web&lt;1&gt;' in html
    assert ">web&lt;1&gt;</button>" in html and "Open its network tab" in html


def test_who_can_act_on_a_resource_points_to_the_audit_for_roles_above_it(page):
    none = page.call("roleHoldersHtml", {"identities": [], "above": 2, "target": "resource"})
    assert "holds a role on this resource itself" in none and "2 more hold a role above it" in none
    assert 'data-goto-audit="people"' in none and "no person, group, app or managed identity" in none
    here = {"scope_kind": "this resource"}
    one = page.call("roleHoldersHtml", {"identities": [
        {"id": "o1", "name": "vm-1", "kind": "managed_identity_system", "kind_label": "Managed identity", "deleted": False,
         "roles": [{"role": "Reader", "level": "reads", **here}]},
        {"id": "u1", "name": "Ana", "kind": "person", "kind_label": "Person", "upn": "ana@contoso.example", "deleted": False,
         "enabled": False, "roles": [{"role": "Owner", "level": "manage_access", **here},
                                     {"role": "Reader", "level": "reads", "scope_kind": "inside", "scope_label": "secret db"}]}],
        "above": 3, "target": "resource"})
    assert "this resource itself or on something inside it" in one and "3 more hold a role above it" in one
    assert "Every person, group, app and managed identity" in one and "PIM aren't listed" in one
    person = one[one.index("<strong>Ana</strong>"):]
    assert "ana@contoso.example" in person and "disabled" in person and "Owner</div>" in person
    assert "Reader <span class=\"muted\">on secret db</span>" in person and "data-app-roles" not in person.split("</tr>")[0]
    assert one.count("data-app-roles") == 1  # the managed identity's All its roles; a person has none
    group = page.call("roleHoldersHtml", {"identities": [], "above": 0, "target": "resource group"})
    assert "more hold a role above it" not in group and "holds a role here" in group


def test_details_tables_get_a_filter_box_past_the_scroll_box_size():
    tabs = (STATIC / "js" / "resource-tabs.js").read_text()
    lists = (STATIC / "js" / "lists.js").read_text()
    assert 'r.map((cell) => markup(fmt(cell)))), undefined,\n    { filter: true })' in tabs  # every Details section's table
    assert '"filter" in table.dataset && count > TABLE_BOX_ROWS' in lists


def test_a_card_row_lists_its_own_lines_each_with_its_colour(page):
    card = {"key": "ai_models", "title": "AI model retirements", "description": "", "status": "critical", "items": [
        {"id": "/a", "name": "a", "status": "critical", "detail": "1 deployment failing now",
         "lines": [{"status": "critical", "text": "old: <retired>"}, {"status": "warning", "text": "ptu: retires soon"}]}]}
    html = page.call("renderCard", card)
    assert '<ul class="item-lines"><li><span class="pill critical"' in html and "old: &lt;retired&gt;" in html
    assert html.index("1 deployment failing now") < html.index("item-lines") and 'class="pill warning"' in html
    assert "model_retirement_warning_days" in html  # its rule, one click to Settings
    assert "item-lines" not in page.call("renderCard", {**card, "items": [{**card["items"][0], "lines": None}]})


def test_portal_links_follow_the_cloud_the_server_names():
    gov = Page(before='document.documentElement.dataset = { portal: "https://portal.azure.us" };')
    gov.run('state.tenant = "t1";')
    assert gov.call("tenantPortal", "https://portal.azure.com/#view/pim") == "https://portal.azure.us/#@t1/view/pim"
    assert gov.call("tenantPortal", "https://portal.azure.us/#@t2/view/pim") == "https://portal.azure.us/#@t2/view/pim"
    assert gov.call("tenantPortal", "https://learn.microsoft.com/x") == "https://learn.microsoft.com/x"
    public = Page()
    public.run('state.tenant = "t1";')
    assert public.call("tenantPortal", "https://portal.azure.com/#view/pim") == "https://portal.azure.com/#@t1/view/pim"


def test_browse_rows_are_keyboard_buttons_not_a_tree_without_arrow_keys(page):
    rows = [{"id": f"/subscriptions/s/resourceGroups/g/providers/x/y/r{i}", "name": f"r{i}", "display_type": t}
            for i, t in enumerate(["Disk", "Disk", "VM", "Web App", "NSG"])]
    html = page.call("treeResources", rows, "res:s/g", False, [])
    assert "treeitem" not in html and 'role="tree' not in html
    assert html.count('<button type="button" class="res-name">') == 5  # every resource opens from the keyboard
    assert 'role="button" tabindex="0" aria-expanded="true" data-type-toggle="Disk"' in html
    template = (STATIC.parent / "templates" / "index.html").read_text()
    assert '<nav id="rgs" class="list tree" aria-label="Resource groups and resources">' in template
