"""The big-scope notice under the scope bar: one count of the scope in use, judged against the two Settings sizes."""
from html import unescape

import pytest
from flask import Flask

from healthconsole.core import config, inventory, triage
from healthconsole.core.arm import ArmError
from healthconsole.web import create_blueprint
from tests.conftest import SUB, FakeClient
from tests.page import Page
from tests.test_report_web_config import WebClient


def counted(*batches):
    return FakeClient(query_handlers=[("summarize n=count()", lambda q: [{"n": n} for n in batches])])


def test_the_count_adds_every_batch_and_keeps_to_the_tag_filtered_groups():
    client = counted(3000, 2500)
    size = inventory.scope_size(client, [SUB, "b"], [f"{SUB}/rg-shop"], 30, 5000)
    assert size == {"subscriptions": 2, "resources": 5500, "big": True}
    assert f"'{SUB}/rg-shop'" in client.queries[0] or f'"{SUB}/rg-shop"' in client.queries[0]


@pytest.mark.parametrize("subs, resources, big", [(30, 5000, False), (31, 10, True), (2, 5001, True)])
def test_big_is_past_either_size_never_at_it(subs, resources, big):
    size = inventory.scope_size(counted(resources), [f"s{i}" for i in range(subs)], None, 30, 5000)
    assert size["big"] is big


def web(tmp_path, client, **triage):
    settings = config.load(tmp_path / "none.yaml")
    settings["triage"].update(triage)
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: client, settings, config_file=tmp_path / "c.yaml",
                                            authorize=lambda: None))
    return app.test_client()


def test_the_route_uses_the_settings_and_a_failed_count_shows_nothing(tmp_path):
    client = WebClient(query_handlers=[("summarize n=count()", lambda q: [{"n": 900}])])
    assert web(tmp_path, client).get(f"/api/scope-size?subscription={SUB}").get_json()["big"] is False
    assert web(tmp_path, client, big_scope_resources=800).get(f"/api/scope-size?subscription={SUB}").get_json() == \
        {"subscriptions": 1, "resources": 900, "big": True, "per_card": triage.MAX_ITEMS}

    def refuse(q):
        raise ArmError("Throttled\nmore")
    failed = web(tmp_path, WebClient(query_handlers=[("summarize n=count()", refuse)]))
    assert failed.get(f"/api/scope-size?subscription={SUB}").get_json() == {"big": False, "error": "Throttled"}


def test_the_notice_names_the_size_what_it_means_and_how_to_narrow_it():
    page = Page()
    text = page.call("scopeSizeHtml", {"subscriptions": 120, "resources": 30000, "big": True, "per_card": 100})
    assert "120 subscriptions · 30,000 resources" in text
    assert "up to 100 on each card, worst first" in text and "pick fewer subscriptions" in text and "data-scope-size-close" in text
    assert "1 subscription · " in page.call("scopeSizeHtml", {"subscriptions": 1, "resources": 6000, "big": True})
    assert page.call("scopeSizeHtml", {"subscriptions": 120, "resources": 30000, "big": False}) == ""
    assert page.call("scopeSizeHtml", None) == ""



def test_every_apply_reads_the_size_again():
    page = Page()
    page.run('globalThis.calls = 0; loadScopeSize = () => { calls += 1; }; loadServiceHealth = () => {};'
             'state.view = "settings"; reloadAfterScope(); __runTimers();')
    assert page.js("calls") == 1


class Store:
    def __init__(self, kept=(), refused=(), outdated=()):
        self.kept, self.no, self.old = set(kept), set(refused), set(outdated)

    def has_recent(self, sub):
        return sub in self.kept

    def refused(self, sub):
        return sub in self.no

    def entry(self, sub):  # saved: shown only while its days reach yesterday (has_recent)
        return {"recent_read": "2026-12-10T08:00:00+00:00"} if sub in self.kept | self.old else None


def subs(n):
    return [f"S{i}" for i in range(n)]


def test_costs_past_the_size_wait_for_read_costs_unless_the_store_holds_them_all():
    from healthconsole.core import cost
    assert cost.ask_first(Store(), subs(30), 30) is None  # at the size: read now
    assert cost.ask_first(Store(), subs(31), 30) == \
        {"too_many": 31, "unread": 31, "outdated": 0, "limit": 30, "minutes": 2}
    kept = Store(kept=[f"s{i}" for i in range(20)], refused=["s20"], outdated=["s21", "s22"])  # by lowercased id
    assert cost.ask_first(kept, subs(31), 30) == {"too_many": 31, "unread": 8, "outdated": 2, "limit": 30, "minutes": 1}
    assert cost.ask_first(Store(kept=[f"s{i}" for i in range(40)]), subs(40), 30) is None
    weekend = Store(outdated=[f"s{i}" for i in range(50)])  # rereads count toward the time, as an upper bound
    assert cost.ask_first(weekend, subs(51), 30) == {"too_many": 51, "unread": 1, "outdated": 50, "limit": 30, "minutes": 3}
    assert cost.ask_first(Store(), subs(25) * 2, 30) is None  # the same subscription twice counts once
    assert cost.ask_first(Store(), subs(140), 30)["minutes"] == 6


def test_the_cost_route_asks_first_and_reads_when_forced(tmp_path):
    client = WebClient()
    test = web(tmp_path, client, big_scope_subscriptions=1)
    many = {"subscriptions": [SUB, "00000000-0000-0000-0000-000000000002"]}
    assert test.post("/api/cost", json=many).get_json() == \
        {"too_many": 2, "unread": 2, "outdated": 0, "limit": 1, "minutes": 1}
    assert test.post("/api/cost", json={**many, "force": True}).get_json()["job_id"]
    assert test.post("/api/cost", json={"subscriptions": [SUB]}).get_json()["job_id"]


def test_read_costs_shows_where_costs_go_and_its_button_reads_them():
    page = Page()
    ask = {"too_many": 140, "unread": 120, "outdated": 0, "limit": 30, "minutes": 5}
    text = unescape(page.call("costAskHtml", ask))
    assert "Costs for 120 of 140 subscriptions aren't saved on this machine yet. Azure" in text
    assert "up to about\n    5 minutes" in text and "data-cost-read" in text and "more than\n    30 subscriptions" in text
    assert "Costs for all 140 subscriptions aren't saved" in unescape(page.call("costAskHtml", {**ask, "unread": 140}))
    both = unescape(page.call("costAskHtml", {**ask, "unread": 20, "outdated": 100}))
    assert "Costs for 20 of 140 subscriptions aren't saved on this machine yet, and 100 were saved more than a day ago" in both
    after_weekend = unescape(page.call("costAskHtml", {**ask, "unread": 0, "outdated": 140}))
    assert "Costs for all 140 subscriptions were saved more than a day ago and need their last days read again." in after_weekend
    assert "aren't saved" not in after_weekend
    page.run('globalThis.forced = []; loadCost = (o) => forced.push(o); state.view = "cost";'
             '__fire(document, "[data-cost-read]");')
    assert page.js("forced") == [{"force": True}]
    page.run('document.querySelector(\'[data-summary="cost"]\').querySelector = () => ({ outerHTML: "<h3>Cost</h3>" });'
             'Object.assign(state, { summaryParts: {}, summaryTones: {} }); state.view = "summary"; showCostAsk({too_many: 31, unread: 31, limit: 30, minutes: 2});')
    assert "data-cost-read" in page.js('document.querySelector(\'[data-summary="cost"]\').innerHTML')
    assert "data-cost-read" in page.js('$("cost-body").innerHTML')


def test_loading_costs_shows_the_servers_ask_and_read_costs_sends_force():
    page = Page()
    page.run('globalThis.posted = []; currentScope = () => ({ subscriptions: ["a", "b"], label: "x" });'
             'api = async (path, o) => { posted.push(o.body); return { too_many: 2, unread: 2, limit: 1, minutes: 1 }; };'
             'pollJob = async () => { throw new Error("no job should start"); };')
    page.wait("loadCost()")
    assert page.js("posted") == [{"subscriptions": ["a", "b"]}]
    assert "data-cost-read" in page.js('$("cost-body").innerHTML')
    page.wait("loadCost({ force: true })")
    assert page.js("posted[1]") == {"subscriptions": ["a", "b"], "force": True}
