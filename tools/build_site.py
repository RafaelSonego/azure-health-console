"""Build the project page (site/) into a folder for GitHub Pages: python tools/build_site.py _site

Fills in the version from VERSION and the feature list from docs/features/README.md, so the page can't drift from
either, takes the console's theme.js so a Light/Dark choice works the same way, and links each file with a
fingerprint of its contents so a browser never mixes a new page with a cached stylesheet.
The Pages workflow (.github/workflows/pages.yml) runs it on every release, and daily for the total downloads.
"""
import hashlib
import html
import json
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = "https://github.com/RafaelSonego/azure-health-console/blob/main/docs/features/"
STATS = "https://pypistats.org/api/packages/azure-health-console/overall?mirrors=false"
FIRST_DAY = "2026-11-17"  # the first release; pypistats keeps 180 days, so later its sum isn't the total
ITEM = re.compile(r"^- \[(?P<name>[^\]]+)\]\((?P<file>[\w-]+\.md)\): (?P<what>.+)$")


def features(index):
    """The feature list's items, from docs/features/README.md's `- [Name](file.md): what` lines."""
    found = [m for m in map(ITEM.match, index.splitlines()) if m]
    if not found:
        raise ValueError("docs/features/README.md lists no features")
    return "\n".join(
        f'    <li><a href="{DOCS}{m["file"]}" target="_blank" rel="noopener"><strong>{html.escape(m["name"])}</strong>'
        f'<span>{html.escape(m["what"][0].upper() + m["what"][1:])}</span></a></li>' for m in found)


def fingerprint(page, out):
    """Every quoted link to a file in out gains ?v=<hash of the file>: a changed file gets a new address."""
    for f in sorted(out.rglob("*")):
        if f.is_file() and f.name != "index.html":
            rel = f.relative_to(out).as_posix()
            page = page.replace(f'"{rel}"', f'"{rel}?v={hashlib.sha256(f.read_bytes()).hexdigest()[:10]}"')
    return page


def total_downloads(data):
    """(label, "3.2k+") from pypistats' daily counts without mirrors, rounded down so it stays true; ("", "") with none."""
    days = [d for d in data if d["category"] == "without_mirrors"]
    total = sum(d["downloads"] for d in days)
    if not total:
        return "", ""
    label = "Total" if min(d["date"] for d in days) <= FIRST_DAY else "Last 6 months"
    return label, f"{total // 100 / 10:g}k+" if total >= 1000 else str(total)


def read_total():
    """The page is still built when pypistats doesn't answer: that figure is left out."""
    try:
        with urllib.request.urlopen(urllib.request.Request(STATS, headers={"User-Agent": "build-site"}), timeout=15) as answer:
            return total_downloads(json.load(answer)["data"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Total downloads left out: {error}", file=sys.stderr)
        return "", ""


def build(out, root=ROOT, total=("", "")):
    out = Path(out)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(root / "site", out)
    page = (out / "index.html").read_text()
    for marker in ("@VERSION@", "@TOTAL_LABEL@", "@TOTAL@", "<!-- features -->"):
        if marker not in page:
            raise ValueError(f"site/index.html has no {marker}")
    page = page.replace("@VERSION@", (root / "VERSION").read_text().strip())
    page = page.replace("@TOTAL_LABEL@", html.escape(total[0])).replace("@TOTAL@", html.escape(total[1]))
    page = page.replace("<!-- features -->", features((root / "docs/features/README.md").read_text()))
    shutil.copy(root / "healthconsole/web/static/theme.js", out / "theme.js")
    (out / "index.html").write_text(fingerprint(page, out))
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[0])
    print(f"Built {build(sys.argv[1], total=read_total())}")
