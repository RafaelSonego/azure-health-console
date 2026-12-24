"""Accessibility check: axe (WCAG 2 A and AA) over the demo's main pages, light and dark, in headless Chrome.

Run by hand before a release, with the demo running (`python -m demo.run`), in a venv that has Playwright and axe:

    pip install playwright axe-playwright-python && playwright install chromium
    python tools/a11y_check.py 'http://127.0.0.1:8799/#key=…'      # the address the demo prints

It lists each problem with where it is, and exits 1 on any serious or critical one. Reads only the local demo.
"""
import argparse
import sys

RG = "/subscriptions/3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c/resourceGroups/demo-shop-rg"
PAGES = {"summary": "#/summary", "triage": "#/triage", "security": "#/security", "cost": "#/cost", "secrets": "#/secrets",
         "browse": "#/browse", "access": "#/access", "settings": "#/settings",
         "details": f"#/resource?id={RG}/providers/Microsoft.Web/sites/demo-shop-jobs&tab=details",
         "overview": f"#/resource?id={RG}/providers/Microsoft.Storage/storageAccounts/demoshopst&tab=overview",
         "capacity": f"#/resource?id={RG}/providers/Microsoft.ContainerService/managedClusters/demo-shop-aks&tab=capacity"}
FAILING = ("serious", "critical")


def scan(url, wait_ms, channel=None):
    """{(rule, impact): {help, pages, targets}} over every page and theme."""
    from axe_playwright_python.sync_playwright import Axe
    from playwright.sync_api import sync_playwright
    base, axe, found = url.split("#")[0], Axe(), {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        for theme in ("light", "dark"):
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, color_scheme=theme)
            ctx.add_init_script(f"localStorage.setItem('ahc.theme', '{theme}')")
            page = ctx.new_page()
            page.goto(url)
            page.wait_for_timeout(wait_ms)
            for name, route in PAGES.items():
                page.goto(base + route)
                page.reload()
                page.wait_for_timeout(wait_ms)
                result = axe.run(page, options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa"]}})
                for v in result.response["violations"]:
                    entry = found.setdefault((v["id"], v["impact"]), {"help": v["help"], "pages": set(), "targets": set()})
                    entry["pages"].add(f"{name} ({theme})")
                    entry["targets"].update(str(n["target"][0])[:80] for n in v["nodes"][:3])
            ctx.close()
        browser.close()
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="the demo's address, with its #key=")
    parser.add_argument("--wait", type=int, default=6000, help="milliseconds to let each page load (default 6000)")
    parser.add_argument("--channel", help="an installed browser instead of Playwright's own: chrome or msedge")
    args = parser.parse_args(argv)
    found = scan(args.url, args.wait, args.channel)
    for (rule, impact), entry in sorted(found.items(), key=lambda kv: FAILING[::-1].index(kv[0][1]) if kv[0][1] in FAILING else 9):
        print(f"{impact:9} {rule}: {entry['help']}\n          on {', '.join(sorted(entry['pages']))}\n"
              f"          e.g. {'; '.join(sorted(entry['targets'])[:3])}")
    failing = [k for k in found if k[1] in FAILING]
    print(f"{len(found)} problem(s), {len(failing)} serious or critical." if found else "No problems found.")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
