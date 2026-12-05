"""The page's own functions, run in V8 with the real scripts: what they return and draw, not what their source says."""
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
    assert summary.startswith('<p id="nodes-host"><span class="pill critical"') and "problems with 1 node's virtual machine" in summary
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
