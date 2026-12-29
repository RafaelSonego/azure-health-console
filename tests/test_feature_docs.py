"""The feature docs (docs/features/) against the code they describe: nothing the console offers goes unlisted."""
import json
import re
from pathlib import Path

from healthconsole.core import config

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/features"
SETTINGS_JS = (ROOT / "healthconsole/web/static/js/settings.js").read_text()


def anchors(markdown):
    """The #anchors a page offers on GitHub: one per heading, plus explicit <a id="…">."""
    slugs = {re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", markdown, re.M)}
    return slugs | set(re.findall(r'id="([\w-]+)"', markdown))


def _labels():
    body = SETTINGS_JS[SETTINGS_JS.index("const SETTING_LABELS = {"):]
    body = body[:body.index("};")]
    return {k: json.loads(f'"{v}"') for k, v in re.findall(r'"?([\w.]+)"?: "((?:[^"\\]|\\.)*)"', body)}


def test_every_setting_is_in_the_settings_doc_by_its_name_on_the_page_its_default_and_its_help():
    rows = {m["key"]: m for m in re.finditer(r"^\| (?P<label>[^|]+) \| (?P<default>[^|]+) \| (?P<help>.*) \| `(?P<key>[\w.]+)` \|$",
                                             (DOCS / "settings.md").read_text(), re.M)}
    rows.update({m["key"]: m for m in re.finditer(r"^\| (?P<label>[^|]+) \| `(?P<key>appinsights\.\w+)` \| (?P<default>\w+) \|(?P<help>)",
                                                  (DOCS / "settings.md").read_text(), re.M)})
    labels, wrong = _labels(), []
    for section, key, kind, help_text in config.SCHEMA:
        name = f"{section}.{key}" if section else key
        default = config.DEFAULTS[section][key] if section else config.DEFAULTS[key]
        row = rows.get(name)
        if not row:
            wrong.append(f"{name}: not in settings.md")
            continue
        if row["label"].strip() != labels.get(name, name):
            wrong.append(f"{name}: settings.md calls it {row['label'].strip()!r}, the page {labels.get(name)!r}")
        if row["help"] and row["help"] != help_text.replace("|", "/"):  # the App Insights table words its own
            wrong.append(f"{name}: settings.md's description isn't the page's help text")
        shown = ("on" if default else "off") if isinstance(default, bool) else str(default) if kind == "int" else None
        if shown is not None and row["default"].strip() != shown:
            wrong.append(f"{name}: settings.md says default {row['default'].strip()!r}, the code {shown!r}")
    assert wrong == []


def test_every_page_of_the_console_has_its_doc():
    views = set(re.findall(r'data-view="([a-z-]+)"', (ROOT / "healthconsole/web/templates/index.html").read_text()))
    assert len(views) > 10
    assert sorted(v for v in views if not (DOCS / f"{v}.md").is_file()) == []


def test_the_tabs_doc_lists_the_menu_in_its_order():
    page = (ROOT / "healthconsole/web/templates/index.html").read_text()
    menu = page[page.index('<div class="views">'):page.index('id="menu-sweeps"')]
    tabs = re.findall(r'data-view="[\w-]+"[^>]*>(\w+)</button>', menu)
    assert tabs[0] == "Triage" and f"**{' · '.join(tabs)} · Sweeps ▾**" in (DOCS / "getting-around.md").read_text()


def test_every_resource_tab_has_its_section_in_the_resource_doc():
    explore = (ROOT / "healthconsole/web/static/js/explore.js").read_text()
    lists = explore[explore.index("const TABS = ["):explore.index("const allTabs")]
    tabs = re.findall(r'\["[\w-]+", "([^"]+)"', lists) + ["ServiceNow"]
    headings = re.findall(r"^### (.+)$", (DOCS / "resource.md").read_text(), re.M)
    assert len(tabs) > 12
    assert [t for t in tabs if not any(h.startswith(t) for h in headings)] == []


def test_the_settings_file_section_names_every_key_and_value_the_file_takes():
    from healthconsole.core import personas
    text = (DOCS / "settings.md").read_text()
    file_part = text[text.index("## The settings file"):text.index("## Thresholds: App Insights")]
    named = set(re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", file_part, flags=re.S)))  # inline code only
    expected = {
        "tenant keys": config._TENANT_KEYS, "saved scope keys": config.SAVED_SCOPE_KEYS,
        "alert rule keys": config.ALERT_RULE_KEYS, "alert signals": set(sum(config.ALERT_SIGNALS_BY_KIND.values(), ())),
        "ServiceNow keys": set(config.SERVICENOW_DEFAULTS), "ServiceNow sign-ins": set(config.SERVICENOW_AUTH),
        "monitor types": set(config.MONITOR_TYPES), "monitor fields": {f for fields in config.MONITOR_FIELDS.values() for f in fields},
        "ignored actions": set(config.DEFAULTS["audit"]["ignore_actions"]),
        "persona fields": set(personas.FIELDS), "built-in personas": set(personas.BUILT_IN),
    }
    assert {what: sorted(keys - named) for what, keys in expected.items() if keys - named} == {}
    for field, values in (("views", personas.VIEWS), ("cards", personas.CARDS), ("tabs", personas.TABS),
                          ("detail", personas.DETAIL), ("summary", personas.SUMMARY)):
        listed = re.search(rf"`{field}` \(([^)]*)\)", file_part).group(1)
        assert set(values) <= set(re.findall(r"`([^`]+)`", listed)), f"personas' {field}"


def test_every_link_in_our_docs_reaches_its_file_and_heading():
    broken = []
    for page in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), *(ROOT / "demo").rglob("*.md")]:
        for target, anchor in re.findall(r"\]\(([\w./-]*\.(?:md|yaml|txt|py|sh|ps1))?(?:#([\w-]+))?\)", page.read_text()):
            dest = (page.parent / target) if target else page
            if not dest.is_file():
                broken.append(f"{page.name} → {target}")
            elif anchor and dest.suffix == ".md" and anchor not in anchors(dest.read_text()):
                broken.append(f"{page.name} → {target}#{anchor}")
    assert broken == []
