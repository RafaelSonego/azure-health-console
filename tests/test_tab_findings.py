"""What a resource's tabs found wrong now, as Overview's Needs attention rows and tab badges: the page's collector
(tab-findings.js) run on what the server really returns, so a colour added to a tab can't go missing from Overview."""
import json
import re

import pytest

from demo import edge, fake_azure, network, scenario
from healthconsole.core.arm import ArmClient
from healthconsole.core.explore import network_path
from tests.page import Page
from tests.test_network_views import NODES, ROUTE_ALL, app, hub_tab
from tests.test_webapp_details import binding, tab as webapp_tab


@pytest.fixture
def page():
    return Page()


def found(page, key, data, signals=()):
    return [(f["status"], f["text"], f["where"]) for f in page.call("tabFindings", key, data, list(signals))]


def details_of(**kw):
    sections, errors = webapp_tab(**kw)
    return {"sections": list(sections.values()), "errors": errors}


def test_details_findings_are_its_red_and_yellow_now_red_first_and_its_settings_left_out(page):
    data = details_of(config={"alwaysOn": False, "healthCheckPath": "/health"}, health={"web0": [100, 40]})
    rows = found(page, "details", data)
    assert [s for s, _, _ in rows] == sorted((s for s, _, _ in rows), key=["critical", "warning"].index)
    texts = [t for _, t, _ in rows]
    assert "Health check, last hour: 1 of 1 instances failed checks, lowest 40% (web0)" in texts
    assert any(t.startswith("pay.contoso.com: certificate for pay.contoso.com") for t in texts)
    assert ("warning", "plain.contoso.com: no certificate: HTTPS to this name shows a browser warning",
            "Custom domains (8)") in rows
    assert not [t for t in texts if t.startswith(("Always On", "Health check path"))]  # how it's set up, not wrong now
    no_path = found(page, "details", details_of(config={"alwaysOn": True}, bindings=[binding("x.azurewebsites.net")]))
    assert no_path == []  # "Health check path: not set" is yellow on Details, a setting for Overview


def test_a_state_overview_already_shows_as_a_signal_is_not_listed_twice(page):
    data = {"sections": [{"title": "App", "facts": [{"label": "State", "value": "Stopped", "status": "warning"},
                                                    {"label": "Usage state", "value": "Exceeded", "status": "critical"}]}]}
    signal = {"source": "state", "status": "warning", "detail": "Stopped", "name": "state"}
    assert found(page, "details", data, [signal]) == [("critical", "Usage state: Exceeded", "App")]
    assert len(found(page, "details", data, [{**signal, "status": "healthy"}])) == 2


def test_key_vault_expiry_is_left_to_overviews_own_card(page):
    data = {"sections": [{"title": "Secrets (3)", "facts": [{"label": "db", "value": "expired", "status": "critical"}]}]}
    assert found(page, "details", data) == []


@pytest.fixture
def demo_network(tmp_path, monkeypatch):
    """The demo's Network tab for a resource, as the page gets it (JSON)."""
    monkeypatch.setattr(fake_azure, "STATE", tmp_path)
    monkeypatch.setattr(fake_azure, "UNKNOWN_LOG", tmp_path / "unknown-calls.log")
    client = ArmClient(fake_azure.FakeTokenProvider(), session=fake_azure.FakeAzureSession())
    return lambda rid: json.loads(json.dumps(network_path.network_path(client, rid, port_settings={
        "risky": [22], "aks": {"kubeconfig_paths": [], "fetch_credentials": False}})))


def test_network_findings_come_from_the_real_tab_and_leave_out_exposure_and_settings(page, demo_network):
    rows = found(page, "network", demo_network(network.STORAGE_ID))
    assert rows[0][0] == "critical" and any("The zone answers 10.40.8.9" in t for _, t, _ in rows)
    assert any(t.startswith("privatelink.file.core.windows.net: Linked to no virtual network") for _, t, _ in rows)
    assert any(t.startswith("to-hub: An address space changed") for _, t, _ in rows)
    assert not [t for _, t, _ in rows if "deny-internet-443" in t]  # NSG rules: Security's exposure, not wrong now
    assert len({t for _, t, _ in rows}) == len(rows)  # a route in several subnets once


def test_overview_rows_show_five_per_tab_then_how_many_more(page):
    many = [{"status": "warning", "text": f"thing {i}", "note": "", "where": "App"} for i in range(7)]
    html = page.call("findingRowsHtml", "details", "Details", many)
    assert html.count('class="attn-row"') == 5 and "2 more on Details ›" in html
    assert html.count('data-goto-tab="details"') == 6


def test_a_tabs_findings_badge_it_in_their_worst_colour(page):
    page.run("state.exploreNode = {id: '/r'};")
    data = {"sections": [{"title": "App", "facts": [{"label": "A", "value": "1", "status": "warning"},
                                                    {"label": "B", "value": "2", "status": "critical"},
                                                    {"label": "C", "value": "3", "status": "warning", "setting": True}]}]}
    page.js(f"badgeFindings({{id: '/r', signals: []}}, 'details', {json.dumps(data)})")
    assert page.js("state.tabBadges['/r'].details")["count"] == 2
    assert page.js("state.tabBadges['/r'].details")["tone"] == "critical"


def test_one_problem_in_two_places_is_listed_once_and_an_unapproved_endpoint_is_named(page):
    route = {"cells": ["old-nva", "192.168.0.0/16"], "status": "warning", "note": "traffic may go nowhere"}
    data = {"subnets": [{"name": "a", "sections": [{"title": "Routes · a", "rows": [route]}]},
                        {"name": "b", "sections": [{"title": "Routes · b", "rows": [route]}]}],
            "endpoints": [{"name": "shop-pe", "state": "Pending", "state_status": "warning", "names": []}]}
    assert found(page, "network", data) == [("warning", "old-nva: traffic may go nowhere", "Routes · a"),
                                            ("warning", "shop-pe: connection Pending", "")]


def test_how_its_set_up_stays_on_the_network_tab(page, demo_network):
    """Yellow on the tab, not wrong now: open ports, a WAF only detecting, a perimeter learning, an empty security
    group, an app skipping the firewall route, a route that could change the answer."""
    aks = found(page, "network", demo_network(scenario.CLUSTER_ID))
    assert not [t for _, t, w in aks if "ports are" in w or " rules · " in w]
    assert any(t.startswith("Default route · aks-nodes") for _, t, _ in aks)  # outbound and route disagree: wrong now
    plan = demo_network(network.PLAN_ID)
    assert any(r["status"] == "warning" for s in plan["sections"] for r in s["rows"])  # still yellow on the tab
    assert not [t for _, t, _ in found(page, "network", plan) if t.startswith("demo-shop-web")]
    for rid in (edge.WAF_ID, edge.NSP_ID, network.WEB_ASG_ID):
        assert [s for s, _, _ in found(page, "network", demo_network(rid))].count("critical") == 0
        assert not found(page, "network", demo_network(rid)), rid
    unread = json.loads(json.dumps(hub_tab(app("api", virtualNetworkSubnetId=NODES, **ROUTE_ALL),
                                           readable=False)))
    assert any(r["status"] == "warning" for r in next(s for s in unread["sections"] if s["kind"] == "plan-egress")["rows"])
    assert not [t for _, t, _ in found(page, "network", unread) if "couldn't be read" in t]


def test_the_header_pill_takes_the_worse_of_its_signals_and_what_the_tabs_found(page):
    page.run("state.exploreNode = {id: '/r'};")
    node = "{id: '/r', status: 'healthy', signals: []}"
    assert 'class="pill healthy"' in page.js(f"resourcePill({node})")
    warn = {"sections": [{"title": "App", "facts": [{"label": "Runtime", "value": "NODE|14", "status": "warning"}]}]}
    page.js(f"badgeFindings({node}, 'details', {json.dumps(warn)})")
    assert 'class="pill warning"' in page.js(f"resourcePill({node})")
    assert 'title="Details: Runtime: NODE|14"' in page.js(f"resourcePill({node})")
    crit = {"zones": [{"name": "z", "status": "critical", "note": "linked to nothing"}]}
    page.js(f"badgeFindings({node}, 'network', {json.dumps(crit)})")
    assert 'title="Network: z: linked to nothing"' in page.js(f"resourcePill({node})")
    assert 'class="pill critical"' in page.js("resourcePill({id: '/r', status: 'critical', signals: []})")
    assert 'class="pill healthy"' in page.js("resourcePill({id: '/other', status: 'healthy', signals: []})")


def test_the_trees_dot_takes_what_the_tabs_found_like_the_pill(page):
    page.run("state.exploreNode = {id: '/r'}; state.snapshot = {nodes: [{id: '/r', status: 'healthy'}, "
             "{id: '/q', status: 'critical'}]};")
    assert page.js("lastStatus('/r')") == "healthy" and page.js("lastStatus('/never')") == ""
    crit = {"sections": [{"title": "Deployments and models", "facts": [
        {"label": "Deployment chat", "value": "gpt-4 0613 was retired", "status": "critical"}]}]}
    page.js(f"badgeFindings({{id: '/r', status: 'healthy', signals: []}}, 'details', {json.dumps(crit)})")
    assert page.js("lastStatus('/r')") == "critical"
    warn = {"sections": [{"title": "S", "facts": [{"label": "x", "value": "y", "status": "warning"}]}]}
    page.js(f"badgeFindings({{id: '/q', status: 'critical', signals: []}}, 'details', {json.dumps(warn)})")
    page.js(f"badgeFindings({{id: '/n', signals: []}}, 'details', {json.dumps(warn)})")
    assert page.js("lastStatus('/q')") == "critical" and page.js("lastStatus('/n')") == "warning"


def test_the_graph_is_drawn_with_what_the_tabs_found(page):
    page.run("state.snapshot = {nodes: [{id: '/r', status: 'healthy', signals: []}, {id: '/q', status: 'critical', signals: []}]};")
    crit = {"sections": [{"title": "Deployments and models", "facts": [
        {"label": "Deployment chat", "value": "gpt-4 0613 was retired", "status": "critical"}]}]}
    page.js(f"badgeFindings({{id: '/r', status: 'healthy', signals: []}}, 'details', {json.dumps(crit)})")
    sent = {n["id"]: n for n in page.js("withShownStatus(state.snapshot)")["nodes"]}
    assert sent["/r"]["status"] == "critical"
    assert sent["/r"]["signals"][0] == {"name": "Details", "source": "tabs", "status": "critical",
                                        "detail": "Deployment chat: gpt-4 0613 was retired"}
    assert sent["/q"] == {"id": "/q", "status": "critical", "signals": []}  # already as bad: left as it was
    assert page.js("state.snapshot.nodes[0].status") == "healthy"  # the check itself is kept
    page.run("state.snapshot.status = 'critical'; state.snapshot.counts = {critical: 1, warning: 0, healthy: 1, unknown: 0};")
    assert page.js("shownSummary(state.snapshot)") == {"status": "critical", "counts": {
        "critical": 2, "warning": 0, "healthy": 0, "unknown": 0}}
    page.run("state.snapshot.nodes[1].status = 'healthy'; state.snapshot.status = 'healthy'; "
             "state.snapshot.counts = {critical: 0, warning: 0, healthy: 2, unknown: 0};")
    assert page.js("shownSummary(state.snapshot)")["status"] == "critical"


def test_a_details_row_repeating_a_red_or_yellow_metric_signal_is_listed_once(page):
    from tests.test_app_gateway_details import tab as gateway_tab
    sections, errors, _ = gateway_tab()
    data = {"sections": list(sections.values()), "errors": errors}
    texts = [t for _, t, _ in found(page, "details", data)]
    assert "api (via api): none of 2 healthy: requests to it get 502 Bad Gateway" in texts  # no signal yet: listed
    signal = {"source": "profile", "name": "UnhealthyHostCount (Maximum)", "status": "warning", "detail": ""}
    deduped = [t for _, t, _ in found(page, "details", data, [signal])]
    assert not [t for t in deduped if "(via " in t]  # the signal row already says a backend is unhealthy
    assert "10.0.1.4 answered 5xx: 30 of 1,000 (3.0%)" in deduped  # other findings stay
    quiet = [t for _, t, _ in found(page, "details", data, [{**signal, "status": "healthy"}])]
    assert "web (via https): 1 of 3 unhealthy" in quiet
    assert not [t for t in texts if t.startswith(("Policy", "Lowest TLS"))]  # how it's set up


# ---- problems first, on every resource's Details and Network

def test_problem_sections_and_rows_come_first_and_the_rest_keep_their_order(page):
    fact = lambda label, status=None, **kw: {"label": label, "value": "v", "status": status, **kw}  # noqa: E731
    sections = [{"title": "Overview", "facts": [fact("Location")]}, {"title": "Requests", "facts": [fact("Total"), fact("Slow", "warning"), fact("Failed", "critical")]},
                {"title": "TLS", "facts": [fact("Old", "warning", setting=True)]}, {"title": "Why it failed", "explains": True, "table": {"columns": [], "rows": []}},
                {"title": "Certificates", "facts": [fact("pay", "warning")]}, {"title": "Disks", "facts": [fact("full", "critical")]}]
    got = page.call("sectionsWorstFirst", sections)
    # The setting (TLS) doesn't move up, and what explains a problem goes with it.
    assert [s["title"] for s in got] == ["Requests", "Why it failed", "Disks", "Certificates", "Overview", "TLS"]
    html = page.call("detailsSectionHtml", sections[1], {"type": "x"})
    assert html.index("Failed") < html.index("Slow") < html.index("Total")
    calm = [{**s, "facts": [fact("a")]} for s in sections]
    assert page.call("sectionsWorstFirst", calm) == calm


def test_a_log_section_says_it_explains_the_problem_above_it():
    from healthconsole.core.explore.details_parts import log_section
    for rows in (([], None), ([1], None), (None, {"label": "Logs"})):
        assert log_section("Why", rows, {}, lambda r: {"table": {}})["explains"] is True


def test_details_and_network_open_on_the_problem(page, demo_network):
    data = demo_network(network.STORAGE_ID)
    html = page.call("networkPartsHtml", data)
    heads = re.findall(r"<h4>(.*?)</h4>", html)
    assert heads[0] == "Private endpoints" and "pill critical" in html[:html.index("</table>")]  # its private name answers a wrong address
    ranks = page.js(f"(({{ facts, sections, endpoints, zones, subnets }}) => [endpoints, zones, facts].map(findingRank))({json.dumps(data)})")
    assert ranks[0] == 0 and heads.index("Private endpoints") < heads.index("Private DNS zones")


def test_a_part_of_the_path_with_a_problem_is_drawn_before_a_healthy_one(page):
    part = lambda title, status: {"kind": "x", "title": title, "columns": ["Name"], "rows": [{"cells": [title], "status": status, "note": ""}]}  # noqa: E731
    data = {"facts": [{"label": "Subnet", "value": "a"}], "sections": [part("Listeners", None), part("Peerings", "warning"), part("Backends", "critical")],
            "endpoints": [], "zones": [], "subnets": [], "firewall": None}
    assert re.findall(r"<h4>(.*?)</h4>", page.call("networkPartsHtml", data)) == ["Backends", "Peerings", "Its network settings", "Listeners"]


def test_the_details_tab_draws_its_problem_first(page):
    data = {"errors": [], "sections": [{"title": "Overview", "facts": [{"label": "Location", "value": "x"}]},
                                       {"title": "Certificates", "facts": [{"label": "pay", "value": "expired", "status": "critical"}]}]}
    page.run(f"""state.exploreNode = {{ id: "/r", signals: [] }}; globalThis.__body = {{ innerHTML: "" }};
      exploreGet = (view) => Promise.resolve(view === "details" ? {json.dumps(data)} : {{ identities: [], roles: [], notes: [] }});
      globalThis.__done = tabDetails({{ id: "/r", type: "x", signals: [] }}, __body);""")
    page.wait("__done")
    html = page.js("__body.innerHTML")
    assert html.index(">Certificates</h4>") < html.index(">Overview</h4>")


def test_rules_and_routes_keep_the_order_they_are_read_in(page):
    rows = [{"cells": ["1"]}, {"cells": ["2"], "status": "critical"}]
    order = lambda **s: [r["cells"][0] for r in page.call("networkRows", {"kind": "x", "columns": ["Name"], "rows": rows, **s})]  # noqa: E731
    assert order() == ["2", "1"] and order(kind="routes") == ["1", "2"] == order(columns=["Priority", "Name"])


def test_capacity_starts_with_what_is_wrong_across_the_cluster(page):
    k = {"available": True, "pools": [], "pool_workloads": {}, "pool_requests_warn": 0.8, "usage_available": True, "top": {"available": False}}
    page.run('topConsumersHtml = () => "";')
    html = page.call("wlCapacitySubHtml", k, [{"problem": "3 pods are Pending", "severity": "HIGH", "namespace": "", "workload": "", "why": ""}])
    assert html.index("3 pods are Pending") < html.index("Node pools")
    assert "✓ No Pending pods" in page.call("wlCapacitySubHtml", k, [])
    assert "✓" not in page.call("wlCapacitySubHtml", {**k, "available": False, "reason": "off VPN"}, []).split("Node pools")[0]
