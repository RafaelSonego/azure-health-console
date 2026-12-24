"""Overview's Security card links to Security's list, which holds only the scope: for a resource outside it, the card
says why (its subscription, its resource group, or the tag filter) and offers to add it, instead of a link that can't
show it."""
from html import unescape

import pytest

from tests.page import Page

SUB, OTHER = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def page():
    page = Page()
    page.run(f"""
      state.subscriptions = [{{id: "{SUB}", name: "shop-dev"}}, {{id: "{OTHER}", name: "data-dev"}}];
      state.applied = {{subs: new Set(["{SUB}"]), groupSel: new Set(), tags: {{}},
        groupRows: [{{subscription_id: "{SUB}", name: "shop-rg"}}], allGroups: [], narrowed: false}};""")
    return page


def link(page, sub, rg):
    page.run(f'state.target = {{kind: "resource", id: "/subscriptions/{sub}/resourceGroups/{rg}/providers/x/y/z", name: "z"}};')
    return unescape(page.js("securityLinkHtml()"))


def test_inside_the_scope_the_card_links_to_security(page):
    assert "data-goto-security" in link(page, SUB, "shop-rg")


def test_outside_it_the_card_says_why_and_offers_to_add_the_subscription_or_the_group(page):
    other_sub = link(page, OTHER, "gis-rg")
    assert "its subscription (data-dev) isn't in it" in other_sub and "Add data-dev to the scope" in other_sub
    assert "data-goto-security" not in other_sub
    page.run('state.applied.groupSel = new Set(["x"]); state.applied.narrowed = true;')
    other_group = link(page, SUB, "jobs-rg")
    assert "its resource group (jobs-rg) isn't in it" in other_group and "Add jobs-rg to the scope" in other_group


def test_left_out_by_the_tag_filter_it_says_so_without_a_button(page):
    page.run('state.applied.narrowed = true; state.applied.tags = {env: "prod"};')
    html = link(page, SUB, "jobs-rg")
    assert "the scope's tag filter leaves it out" in html and "data-add-scope" not in html
