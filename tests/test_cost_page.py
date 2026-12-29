"""What the Cost pages say about amounts and changes: pennies stay quiet, and months are compared over full days."""
import json

import pytest

from healthconsole.core import cost
from tests.page import Page


@pytest.fixture(scope="module")
def page():
    return Page()


def group(name, **figures):
    return {"subscription_id": "s1", "name": name, "grouped": True, "month_to_date": 0, "last_month": 0, "month_same_days": 0,
            "last_month_same_days": 0, "last_30_days": 0, "last_7_days": 0, "previous_7_days": 0, "change": 0, "booked": 0,
            "trend": [], "spike": None, **figures}


APP = group("app", month_to_date=35.84, last_month=38.57, month_same_days=35.40, last_month_same_days=34.71, last_30_days=37.12,
            last_7_days=9.18, previous_7_days=9.18)
PENNIES = group("pennies", month_to_date=0.0051, last_month=0.004, month_same_days=0.005, last_month_same_days=0.0037,
                last_30_days=0.0052, last_7_days=0.0012, previous_7_days=0.0009, change=0.0003)
GONE = group("gone", last_month=0.0396, last_month_same_days=0.0396)


def drawn(page, groups, **sub):
    whole = {k: sum(g[k] for g in groups) for k in APP if isinstance(APP[k], (int, float)) and k != "grouped"}
    data = {"subscriptions": [{**whole, "subscription_id": "s1", "currency": "CAD", "same_days_to": "2026-11-27", **sub}],
            "groups": groups, "spikes": [], "currency": "CAD", "currencies": ["CAD"], "refused": [], "failed": [], "queries": [],
            "read": 1, "total": 1, "done": True, "read_at": "", "today": "2026-12-29"}
    page.run(f"""state.cost = {json.dumps(data)}; state.costGroup = "group"; $("cost-sub").value = ""; $("cost-filter").value = "";
        $("cost-sort").value = "last_30_days"; renderCost();""")
    return page.js('$("cost-counters").innerHTML'), page.js('$("cost-body").innerHTML')


def test_a_real_cost_too_small_to_show_is_not_shown_as_nothing(page):
    assert page.call("moneyText", 0.0012, "CAD") == "less than CAD 0.01"
    assert page.call("moneyText", 0.0012) == "less than 0.01"
    assert page.call("moneyText", 0, "CAD") == "CAD 0.00" and page.call("moneyText", 0.0051, "CAD") == "CAD 0.01"
    assert page.call("moneyText", 1e-12) == "0.00"  # what adding and subtracting leaves behind isn't a cost


@pytest.mark.parametrize("now, before, tone, text", [
    (0.0012, 0.0009, "muted", "too small to compare"), (0, 0.0396, "muted", "too small to compare"),
    (35.40, 34.71, "muted", "+2%"), (1.4, 1.0, "muted", "+40%"), (12, 10, "near", "+20%"), (8, 10, "better", "−20%"),
    (5, 0, "muted", "new"), (0, 50, "better", "−100%")])
def test_only_a_change_that_matters_has_a_percentage_and_a_colour(page, now, before, tone, text):
    html = page.call("costDeltaHtml", now, before)
    assert f'class="{tone}"' in html and f">{text}<" in html


def test_nothing_against_nothing_says_nothing(page):
    assert page.call("costDeltaHtml", 0, 0) == "" and page.call("costVsText", 0.001, 0.002, "x") == ""


def test_pennies_are_the_same_amount_on_the_page_as_for_a_spike(page):
    assert page.js("COST_MIN_CHANGE") == cost.MIN_CHANGE


def test_the_table_is_quiet_about_pennies_and_compares_full_days(page):
    counters, body = drawn(page, [APP, PENNIES, GONE])
    assert "+2%</span> vs Nov 1–27" in counters and "+2%</span> vs Nov 1–27" in body
    assert body.count("vs Nov 1–27") == 1  # only the group with a comparison worth reading
    assert "less than CAD 0.01" in body and 'class="near"' not in body and 'class="better"' not in body
    assert "33%" not in body and "100%" not in body


def test_tag_rows_add_up_the_full_days_too(page):
    drawn(page, [APP, {**APP, "name": "app2"}])
    page.run('state.costGroup = "tag"; state.groups = []; renderCost();')
    assert "+2%</span> vs Nov 1–27" in page.js('$("cost-body").innerHTML')


def test_before_a_full_day_is_billed_the_month_is_not_compared(page):
    counters, body = drawn(page, [APP], same_days_to=None)
    assert " vs Nov" not in counters + body
    card = {**APP, "currency": "CAD", "up_to": "2026-12-01", "projected": 1, "services": [], "top": [], "top_total": 0,
            "top_kind": "resource", "budgets": [], "trend": [], "queries": [], "read_at": "", "scope": "/subscriptions/s1"}
    assert "for the same days this month" not in page.call("costSummaryHtml", {**card, "same_days_to": None})
    html = page.call("costSummaryHtml", {**card, "same_days_to": "2026-11-27"})
    assert "Nov 1–27, against CAD 35.40 for the same days this month" in html and ">+2%<" in html  # not +3%, the part day in


def test_summary_compares_the_same_full_days_as_cost(page):
    drawn(page, [APP])
    page.run("""globalThis.__card = null; globalThis.__find = document.querySelector; setSummary = (key, html, text) => { __card = text; };
        document.querySelector = (s) => (s === '[data-summary="cost"]' ? {} : null); summaryBudgets = () => {};
        renderSummaryCost(state.cost); document.querySelector = __find;""")
    assert "+2% vs Nov 1–27" in page.js("__card") and "0% vs the 7 days before" in page.js("__card")
