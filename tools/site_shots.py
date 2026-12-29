"""Retake every screenshot of the project page (site/img), light and dark, so none shows an older console.

Run by hand before a release that changes a page they show, with the demo's cluster up (demo/cluster/up.sh):

    pip install playwright; brew install webp
    python tools/site_shots.py --python ~/.venvs/azure-health-console/bin/python

It starts its own demo with empty settings, so nothing of yours (connections, watchlist) is in a picture. Then look at each
picture: the text and `alt` beside it in site/index.html may need the new numbers. Reads only the local demo.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "site" / "img"
RG = "3f2a1b0c-9d8e-4f7a-8b6c-5d4e3f2a1b0c/demo-shop-rg"
ID = f"/subscriptions/{RG.replace('/', '/resourceGroups/')}/providers"
AKS = f"#/resource?id={ID}/Microsoft.ContainerService/managedClusters/demo-shop-aks&tab=nodes"
BUS = f"#/resource?id={ID}/Microsoft.ServiceBus/namespaces/demo-shop-bus&tab=details"
WIDTH = 1440  # shown at 1600
DEMO = "import sys, demo.run as r; from pathlib import Path; r.STATE = Path(sys.argv.pop(1)); r.main()"


def summary(page):
    page.wait_for_timeout(3000)  # the first visit reads the costs and says so in a pop-up
    page.reload()
    page.wait_for_timeout(3000)


def triage(page):
    page.click("[data-pods-check]")
    page.locator("[data-tile=aks].critical").wait_for()
    page.click("[data-tile=failed] .tri-open")


def graph(page):
    page.click("#pane-fold")
    page.get_by_role("button", name="Graph", exact=True).click()
    page.wait_for_timeout(3000)


def nodes(page):
    page.fill("#rg-filter", "demo-shop-aks")
    page.wait_for_timeout(3000)


def bus(page):
    page.fill("#rg-filter", "demo-shop-bus")
    page.wait_for_timeout(2000)


def readiness(page):
    page.click("#readiness-run")
    page.locator("#readiness-run", has_text="Run again").wait_for()


# name: (address, the picture's height at WIDTH, what must be on the page first, what to do there)
SHOTS = {
    "summary": ("#/summary", 900, ".summary-card", summary),
    "triage": ("#/triage", 900, "[data-pods-check]", triage),
    "graph": (f"#/group?rg={RG}", 1350, "#pane-fold", graph),
    "aks-nodes": (AKS, 900, "#detail .tabs", nodes),
    "bus": (BUS, 900, "#detail .tabs", bus),
    "readiness": ("#/readiness", 900, "#readiness-run", readiness),
}


def start_demo(python, state, port):
    demo = subprocess.Popen([python, "-u", "-c", DEMO, str(state), "--port", str(port)], cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    for line in demo.stdout:
        found = re.search(r"http://127\.0\.0\.1:\d+/#key=\S+", line)
        if found:
            return demo, found[0]
    raise SystemExit("The demo didn't start; run `python -m demo.run` to see why.")


def take(browser, url, name, theme, folder):
    route, height, ready, act = SHOTS[name]
    ctx = browser.new_context(viewport={"width": WIDTH, "height": height}, device_scale_factor=1600 / WIDTH,
                              color_scheme=theme, reduced_motion="reduce")
    ctx.add_init_script(f"localStorage.setItem('ahc.theme', '{theme}')")
    page = ctx.new_page()
    page.goto(url)
    page.wait_for_timeout(1500)
    page.goto(url.split("#")[0] + route)
    page.reload()
    page.locator(ready).first.wait_for()
    act(page)
    page.evaluate("document.activeElement.blur()")
    page.wait_for_timeout(2700)  # a clicked tile's outline is gone
    png = folder / f"{name}-{theme}.png"
    page.screenshot(path=png, animations="disabled")
    ctx.close()
    out = IMG / f"{name}{'-dark' if theme == 'dark' else ''}.webp"
    subprocess.run(["cwebp", "-quiet", "-q", "82", str(png), "-o", str(out)], check=True)
    print(out.relative_to(ROOT))


def main(argv=None):
    from playwright.sync_api import sync_playwright
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", metavar="name", help=f"only these: {', '.join(SHOTS)}")
    parser.add_argument("--python", default=sys.executable, help="the Python that runs the console (default: this one)")
    parser.add_argument("--port", type=int, default=8813)
    args = parser.parse_args(argv)
    if set(args.names) - set(SHOTS):
        parser.error(f"names are {', '.join(SHOTS)}")
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        demo, url = start_demo(str(Path(args.python).expanduser()), Path(folder) / "state", args.port)
        try:
            browser = p.chromium.launch(channel="chrome")
            for name in args.names or SHOTS:
                for theme in ("light", "dark"):
                    take(browser, url, name, theme, Path(folder))
            browser.close()
        finally:
            demo.terminate()


if __name__ == "__main__":
    main()
