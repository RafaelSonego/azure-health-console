import hashlib
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tests.test_feature_docs import anchors as heading_anchors
from tools import build_site

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()
REPO = "https://github.com/RafaelSonego/azure-health-console/blob/main/"


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        self.urls += [v for k, v in attrs if k in ("href", "src", "srcset", "data-light", "data-dark") and v]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = build_site.build(tmp_path_factory.mktemp("site") / "_site")
    return out, (out / "index.html").read_text()


def test_the_page_shows_the_released_version(built):
    _, page = built
    assert "@VERSION@" not in page
    assert f"version {(ROOT / 'VERSION').read_text().strip()}<" in page


def test_the_feature_list_is_every_page_in_the_docs_index(built):
    _, page = built
    listed = re.findall(r"^- \[[^\]]+\]\(([\w-]+\.md)\)", (ROOT / "docs/features/README.md").read_text(), re.M)
    assert len(listed) > 10
    assert re.findall(r'docs/features/([\w-]+\.md)"[^>]*><strong>', page) == listed
    assert "<!-- features -->" not in page


def test_every_link_on_the_page_resolves(built):
    out, page = built
    parser = Links()
    parser.feed(page)
    local = [u for u in parser.urls if not re.match(r"(https?:|data:|#)", u)]
    files = {u.split("?v=")[0] for u in local}
    assert {"style.css", "site.js", "theme.js", "img/triage.webp", "img/triage-dark.webp"} <= files
    assert [f for f in files if not (out / f).is_file()] == []
    stale = [u for u in local if u != f"{u.split('?')[0]}?v={hashlib.sha256((out / u.split('?')[0]).read_bytes()).hexdigest()[:10]}"]
    assert stale == [], "every local link carries its file's fingerprint, so browsers never reuse a stale copy"
    repo_files = [u[len(REPO):].split("#")[0] for u in parser.urls if u.startswith(REPO)]
    assert [f for f in repo_files if not (ROOT / f).is_file()] == []
    deep = [u[len(REPO):].split("#") for u in parser.urls if u.startswith(REPO) and "#" in u]
    assert [f"{f}#{a}" for f, a in deep if a not in heading_anchors((ROOT / f).read_text())] == []
    anchors = {u[1:] for u in parser.urls if u.startswith("#")}
    assert [a for a in anchors if f'id="{a}"' not in page] == []


def webp_size(path):
    """A WebP's width and height, from its first chunk (lossy, lossless or extended)."""
    data = path.read_bytes()
    kind = data[12:16]
    if kind == b"VP8 ":
        return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
    if kind == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1


def test_every_screenshot_follows_the_theme_with_its_own_dark_twin():
    page = (ROOT / "site/index.html").read_text()
    shots = re.findall(r'<a href="([^"]+)"[^>]*><img src="([^"]+)" data-light="([^"]+)" data-dark="([^"]+)" '
                       r'width="(\d+)" height="(\d+)"', page)
    assert len(shots) == page.count('<figure class="shot') > 0, "every screenshot swaps with the theme"
    for href, src, light, dark, width, height in shots:
        assert href == src == light and dark == light.replace(".webp", "-dark.webp"), light
        for name in (light, dark):
            assert webp_size(ROOT / "site" / name) == (int(width), int(height)), name


def test_install_commands_and_disclaimer_match_the_readme(built):
    _, page = built
    for pattern in (r"curl -fsSL \S+/install\.sh \| sh", r"irm \S+/install\.ps1 \| iex",
                    r"brew install rafaelsonego/tools/azure-health-console"):
        command = re.search(pattern, README).group(0)
        assert command in page, command
    disclaimer = re.search(r"> \*\*Disclaimer:\*\* (.+?)\n\n", README, re.S).group(1)
    flat = " ".join(page.split())
    at = flat.find(" ".join(disclaimer.replace(">", "").split()))
    assert -1 < at < flat.find('id="features"'), "the disclaimer belongs at the top, as in the README"


def test_build_refuses_a_page_without_its_markers(tmp_path):
    shutil.copytree(ROOT / "site", tmp_path / "site")
    for name in ("VERSION", "docs/features/README.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    page = tmp_path / "site/index.html"
    page.write_text(page.read_text().replace("<!-- features -->", ""))
    with pytest.raises(ValueError, match="features"):
        build_site.build(tmp_path / "_site", root=tmp_path)


# The theme switch: site.js after the console's theme.js, in V8, with the page's buttons and one screenshot.
SITE_PAGE = """
globalThis.__system = { matches: false, fns: [], addEventListener(t, fn) { this.fns.push(fn); } };
globalThis.matchMedia = () => __system;
globalThis.__link = makeElement("a"); __link.matches = (s) => s === "a";
globalThis.__img = makeElement("img"); Object.assign(__img.dataset, { light: "img/l.webp", dark: "img/d.webp" });
__img.parentElement = __link; __img.alt = "The Triage page"; __link.querySelector = () => __img;
globalThis.__viewer = document.getElementById("viewer");
__viewer.showModal = () => { __viewer.open = true; }; __viewer.close = () => { __viewer.open = false; };
globalThis.__buttons = ["light", "system", "dark"].map((v) => { const b = makeElement("button"); b.dataset.themeValue = v; return b; });
const __lists = { "img[data-light]": [__img], "[data-theme-value]": __buttons, ".shot a": [__link] };
document.querySelectorAll = (s) => __lists[s] || [];
globalThis.__click = (v) => __buttons.find((b) => b.dataset.themeValue === v).listeners.click.forEach((fn) => fn());
globalThis.__pressed = () => __buttons.filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.dataset.themeValue);
"""


def site_page(before=""):
    from tests.page import Page
    scripts = [("theme.js", (ROOT / "healthconsole/web/static/theme.js").read_text()),
               ("site.js", (ROOT / "site/site.js").read_text())]
    return Page(SITE_PAGE + before, sources=scripts)


def state(page):
    return page.js("[document.documentElement.getAttribute('data-theme'), localStorage.getItem('ahc.theme'),"
                   " __img.src, __link.href, __pressed()]")


def test_theme_starts_on_auto_and_follows_the_system():
    page = site_page()
    assert state(page) == [None, None, "img/l.webp", "img/l.webp", ["system"]]
    page.run("__system.matches = true; __system.fns.forEach((fn) => fn())")
    assert state(page) == [None, None, "img/d.webp", "img/d.webp", ["system"]]


def test_picking_light_or_dark_is_kept_and_auto_forgets_it():
    page = site_page()
    page.run("__click('dark')")
    assert state(page) == ["dark", "dark", "img/d.webp", "img/d.webp", ["dark"]]
    page.run("__click('light')")
    assert state(page) == ["light", "light", "img/l.webp", "img/l.webp", ["light"]]
    page.run("__click('system')")
    assert state(page) == [None, None, "img/l.webp", "img/l.webp", ["system"]]


def test_a_saved_choice_wins_over_the_system_on_the_next_visit():
    page = site_page("localStorage.setItem('ahc.theme', 'light'); __system.matches = true;")
    assert state(page) == ["light", "light", "img/l.webp", "img/l.webp", ["light"]]


def test_a_screenshot_opens_full_size_over_the_page_and_closes():
    page = site_page()
    page.run("__click('dark'); globalThis.__e = new Event('click'); __link.listeners.click.forEach((fn) => fn(__e))")
    assert page.js("[__e.defaultPrevented, __viewer.open, document.getElementById('viewer-img').src,"
                   " document.getElementById('viewer-img').alt]") == [True, True, "img/d.webp", "The Triage page"]
    page.run("__viewer.listeners.click.forEach((fn) => fn(new Event('click')))")
    assert page.js("__viewer.open") is False


def test_links_off_the_page_open_in_a_new_tab(built):
    out, page = built
    external = re.findall(r'<a [^>]*href="https?:[^>]*>', page)
    assert len(external) > 20
    assert [a for a in external if 'target="_blank" rel="noopener"' not in a] == []
    css = (out / "style.css").read_text()
    assert 'a[target="_blank"]::after' in css and '" ↗" / " (opens in a new tab)"' in css, "new-tab links are marked"


COUNTS = """Object.assign(__answers, { "/pypi/dd/azure-health-console.json": { value: "26/day" },
  "/pypi/dw/azure-health-console.json": { value: "559/week" }, "/pypi/dm/azure-health-console.json": { value: "2.3k/month" } });
document.getElementById("downloads").hidden = true;"""


def downloads(page):
    page.wait("Promise.resolve(1)")
    return page.js("[document.getElementById('downloads').hidden, document.getElementById('downloads').innerHTML]")


def test_the_download_counts_are_read_as_the_page_opens():
    hidden, text = downloads(site_page(COUNTS))
    assert not hidden
    assert re.findall(r"<dt>(.+?)</dt><dd>(.+?)</dd>", text) == [("Last day", "26"), ("Last week", "559"), ("Last month", "2.3k")]


def test_the_total_joins_the_live_counts_and_shows_even_without_them():
    total = 'Object.assign(document.getElementById("downloads").dataset, { label: "Total", total: "3.2k+" });'
    _, text = downloads(site_page(COUNTS + total))
    assert re.findall(r"<dt>(.+?)</dt><dd>(.+?)</dd>", text)[2:] == [("Last month", "2.3k"), ("Total", "3.2k+")]
    hidden, text = downloads(site_page('document.getElementById("downloads").hidden = true;' + total))
    assert not hidden and text.count("<dd>") == 1


@pytest.mark.parametrize("first, count, shown", [("2026-11-17", 3299, ("Total", "3.2k+")), ("2026-11-17", 3010, ("Total", "3k+")),
                                                 ("2026-11-17", 940, ("Total", "940")), ("2027-01-05", 9000, ("Last 6 months", "9k+"))])
def test_the_total_leaves_mirrors_out_and_is_never_more_than_the_truth(first, count, shown):
    days = [{"category": "without_mirrors", "date": first, "downloads": count - 1}, {"category": "without_mirrors", "date": "2027-02-01", "downloads": 1},
            {"category": "with_mirrors", "date": first, "downloads": 50000}]
    assert build_site.total_downloads(days) == shown


def test_the_page_is_built_without_a_total_when_pypistats_does_not_answer(monkeypatch, tmp_path):
    def down(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(build_site.urllib.request, "urlopen", down)
    page = (build_site.build(tmp_path / "s", total=build_site.read_total()) / "index.html").read_text()
    assert 'data-total=""' in page and "@TOTAL" not in page
    assert 'data-label="Total" data-total="3.2k+"' in (build_site.build(tmp_path / "s", total=("Total", "3.2k+")) / "index.html").read_text()


def test_a_download_count_that_did_not_come_is_left_out_and_never_shown_as_text_from_outside():
    odd = COUNTS + """__answers["/pypi/dd/azure-health-console.json"] = { value: "<img src=x>/day" };
      __answers["/pypi/dw/azure-health-console.json"] = { __status: 503, body: { value: "1/week" } };"""
    hidden, text = downloads(site_page(odd))
    assert not hidden and "<dd>2.3k</dd>" in text
    assert "<img" not in text and "Last week" not in text


def test_without_any_download_count_the_box_stays_hidden():
    assert downloads(site_page('document.getElementById("downloads").hidden = true;'))[0] is True
