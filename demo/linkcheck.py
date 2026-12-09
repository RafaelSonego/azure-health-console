"""Click every link and button of the console against the demo, and report what's broken: python -m demo.linkcheck.
Starts its own demo console and headless Chrome (a throwaway profile), crawls, writes a report, then stops both."""
import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
VIEWS = ["#/summary", "#/triage", "#/readiness", "#/security?part=config", "#/security?part=vulnerabilities",
         "#/security?part=audit", "#/cost?part=spend", "#/cost?part=waste", "#/secrets", "#/network", "#/servicenow",
         "#/watchlist", "#/access?part=mine", "#/access?part=needs"]
START = {  # views that show nothing to click until they're run
    "#/readiness": "$('readiness-run').click()",
    "#/secrets": "$('secrets-refresh').click()",
    "#/network": "$('network-refresh').click()",
}

# In the page: what counts as a control, how one is found again, and the errors and outlines it causes.
PAGE_JS = r"""
window.__errs = window.__errs || [];
if (!window.__hooked) { window.__hooked = true;
  window.__dialogs = [];  // a real dialog would block the page (and the crawl): noted, never shown
  for (const k of ['alert', 'confirm', 'prompt']) {
    window[k] = (m) => { __dialogs.push(k + ': ' + String(m).slice(0, 60)); return k === 'confirm' ? false : null; };
  }
  addEventListener('error', (e) => __errs.push('error: ' + e.message));
  addEventListener('unhandledrejection', (e) => __errs.push('rejection: ' + (e.reason && (e.reason.stack || e.reason.message) || e.reason)));
  new MutationObserver((ms) => ms.forEach((m) => { const el = m.target;  // where an outline sits once the scroll has ended
    if (el.classList && el.classList.contains('spotlight')) setTimeout(() => { window.__spot = { what: __label(el).slice(0, 40),
      top: Math.round(el.getBoundingClientRect().top), hb: Math.round(__headBottom()), vh: innerHeight, end: __atEnd(el) };
    }, 3000); }))  // after the smooth scroll and the hold
    .observe(document.body, { attributes: true, attributeFilter: ['class'], subtree: true });
}
window.__atEnd = (el) => { const sc = scrollerOf(el);  // as low as the page scrolls, and wholly on screen: not too low
  return sc.scrollTop >= sc.scrollHeight - sc.clientHeight - 2 && el.getBoundingClientRect().bottom <= innerHeight; };
window.__root = () => (state.view === 'browse' ? document.getElementById('view-browse') : document.querySelector('section.view:not(.hidden)'));
window.__vis = (el) => { const r = el.getBoundingClientRect();  // checkVisibility: not inside a closed <details>
  return r.width > 0 && r.height > 0 && !el.closest('.hidden, [hidden]') && el.checkVisibility(); };
window.__label = (el) => (el.innerText || el.title || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 60);
window.__sig = (el) => { const card = el.closest('.card, .section, [data-card], .pane-head, tr, li');
  const head = card ? (card.querySelector('h2, h3, .section-title, strong') || {}).textContent || '' : '';
  const kind = Object.keys(el.dataset)[0] || (el.matches('a') ? 'a' : el.className.split(' ')[0]);
  return head.trim().slice(0, 30) + '|' + kind + '|' + el.tagName; };
window.__ALL = 'button, a[href^="#"], [role=button]';
window.__SKIP = new RegExp(['copy|export|watch|cancel|sign|refresh|check again|check pods|^run|^start|stop|download',
  'delete|remove|save|reset|forget|is this alert right|close|dismiss|×|✕|clear|log ?out|^←|^«|^»|^dependencies'].join('|'), 'i');
window.__cands = () => { const root = __root(); if (!root) return [];
  const seen = {}, out = [];
  for (const el of root.querySelectorAll(__ALL)) {
    if (!__vis(el) || el.disabled || el.target === '_blank' || __SKIP.test(__label(el)) || 'noticeClose' in el.dataset) continue;
    if (el.closest('.menu, header, #scope-bar, .layout-side, #browse-list, .side, nav.tabs, #tree, .tree')) continue;
    if (el.matches('[data-tab], [data-sort], [data-show-all]')) continue;
    const s = __sig(el); seen[s] = (seen[s] || 0) + 1; if (seen[s] > 2) continue;
    out.push({ sig: s, label: __label(el) });
  }
  return out; };
window.__find = (sig, label) => [...__root().querySelectorAll(__ALL)].find((el) => __vis(el) && __sig(el) === sig && __label(el) === label) || null;
window.__findBack = (sig, label) => {  // after Back a label may change (Check this group → Check again): the one with its place
  const same = [...__root().querySelectorAll(__ALL)].filter((el) => __vis(el) && __sig(el) === sig);
  return __find(sig, label) || (same.length === 1 ? same[0] : null); };
window.__headBottom = () => Math.max(0, ...[...document.querySelectorAll('#view-browse .pane-head, .view:not(.hidden) .view-head, .tab-tools')]
  .filter((h) => h.offsetParent && getComputedStyle(h).position === 'sticky').map((h) => h.getBoundingClientRect().bottom));
window.__busy = () => !!state.busy || [...(__root() || document).querySelectorAll('.loading')].some(__vis);
"""


class Page:
    """One Chrome tab over the DevTools protocol (stdlib only)."""

    def __init__(self, port):
        target = next(t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json")) if t["type"] == "page")
        host, path = target["webSocketDebuggerUrl"][len("ws://"):].split("/", 1)
        self.sock = socket.create_connection(tuple([host.split(":")[0], int(host.split(":")[1])]))
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.rest = buf.split(b"\r\n\r\n", 1)[1]
        self.sock.settimeout(120)
        self.n = 0

    def _send(self, text):
        data, mask = text.encode(), os.urandom(4)
        size = len(data)
        head = bytes([0x81]) + (bytes([0x80 | size]) if size < 126 else bytes([0x80 | 126]) + struct.pack(">H", size)
                                if size < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", size))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n):
        while len(self.rest) < n:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise ConnectionError("closed")
            self.rest += chunk
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def _recv(self):
        message = b""
        while True:
            b1, b2 = self._read(2)
            size = b2 & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read(8))[0]
            message += self._read(size)
            if b1 & 0x80:
                return json.loads(message)

    def call(self, method, **params):
        self.n += 1
        self._send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            reply = self._recv()
            if reply.get("id") == self.n:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply.get("result", {})

    def js(self, expression):
        r = self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", r["exceptionDetails"]))
        return r["result"].get("value")

    def until(self, expression, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(expression):
                return
            time.sleep(0.5)
        raise TimeoutError(expression)


class Crawl:
    def __init__(self, url, chrome_port, layout, report, cap):
        self.url, self.chrome_port, self.layout, self.report, self.cap = url, chrome_port, layout, report, cap
        self.flags = 0
        self.connect()

    def connect(self):
        self.p = Page(self.chrome_port)
        self.p.call("Page.enable")
        self.p.call("Emulation.setDeviceMetricsOverride", width=1400, height=900, deviceScaleFactor=1, mobile=False)

    def say(self, line):
        print(line, flush=True)
        self.report.write(line + "\n")
        self.report.flush()

    def settle(self, limit=60):
        # Done when nothing is loading and the page's HTML stops changing for 1.5 s.
        end, last, stable = time.time() + limit, None, 0
        while time.time() < end:
            try:
                snap = self.p.js("JSON.stringify([__busy(), location.hash, (__root() || document.body).innerHTML.length])")
            except RuntimeError:
                time.sleep(1)
                continue
            stable = stable + 1 if snap == last and not json.loads(snap)[0] else 0
            if stable >= 3:
                return
            last = snap
            time.sleep(0.5)

    def reach(self, route, path):
        self.p.call("Page.navigate", url="about:blank")
        time.sleep(0.5)
        self.p.call("Page.navigate", url=self.url)
        time.sleep(2)
        self.p.until("typeof state !== 'undefined' && !!history.state", 60)
        self.p.js(PAGE_JS)
        self.p.js(f"applyLayout({json.dumps(self.layout)}); openRoute(parseRoute({json.dumps(route)}))")
        time.sleep(1)
        self.settle(90)
        if route in START:
            self.p.js(START[route])
            time.sleep(2)
            self.settle(300)
        for c in path:
            if not self.p.js(f"(() => {{ const el = __find({json.dumps(c['sig'])}, {json.dumps(c['label'])}); if (el) el.click(); return !!el; }})()"):
                return False
            time.sleep(0.5)
            self.settle(40)
        return True

    def click(self, c, depth):
        js = self.p.js
        js("__errs.length = 0; __dialogs.length = 0; window.__spot = null; window.__mut = 0; window.__mo && __mo.disconnect();"
           "window.__mo = new MutationObserver(() => __mut++); __mo.observe(__root(), { subtree: true, childList: true,"
           " characterData: true, attributes: true, attributeFilter: ['class', 'open', 'hidden', 'aria-pressed', 'aria-expanded'] });")
        before = {x["sig"] + "|" + x["label"] for x in json.loads(js("JSON.stringify(__cands())"))}
        start = js("location.hash")
        find = f"__find({json.dumps(c['sig'])}, {json.dumps(c['label'])})"
        if not js(f"(() => {{ const el = {find}; if (!el) return false; el.scrollIntoView({{ block: 'center' }}); el.click(); return true; }})()"):
            return "?", "not found", None
        time.sleep(1)
        self.settle(60)
        time.sleep(2)
        r = json.loads(js("JSON.stringify({ hash: location.hash, errs: __errs.slice(), mut: __mut, spot: window.__spot || null,"
                       " dialogs: __dialogs.slice() })"))
        flags = ["ERRORS " + "; ".join(r["errs"])[:300]] if r["errs"] else []
        said = f" (dialog: {'; '.join(r['dialogs'])})" if r["dialogs"] else ""
        s = r["spot"]
        if r["hash"] != start:
            note = "-> " + r["hash"][:90] + (f" (outlined '{s['what'][:30]}')" if s else "")
            if s and not (s["hb"] - 4 <= s["top"] <= s["vh"] * 0.6) and not (s["top"] > s["hb"] and s["end"]):
                flags.append(f"LANDED OFF: outlined at {s['top']} px, header ends at {s['hb']} px")
            js("__errs.length = 0")
            js("history.back()")
            time.sleep(1)
            self.settle(60)
            time.sleep(2)
            b = json.loads(js(f"""(() => {{ const el = __findBack({json.dumps(c['sig'])}, {json.dumps(c['label'])});
              return JSON.stringify({{ hash: location.hash, errs: __errs.slice(), vh: innerHeight,
                top: el ? Math.round(el.getBoundingClientRect().top) : null, now: el ? __label(el) : null }}); }})()"""))
            if b["now"] is not None and b["now"] != c["label"]:
                note += f" (after Back it reads '{b['now'][:30]}')"
            if b["hash"] != start:
                flags.append(f"BACK went to {b['hash'][:90]}")
            elif b["top"] is None:
                flags.append("BACK: the page didn't come back (control gone)")
            elif not 0 <= b["top"] <= b["vh"]:
                flags.append(f"BACK: the control is off screen (at {b['top']} px)")
            if b["errs"]:
                flags.append("BACK ERRORS " + "; ".join(b["errs"])[:300])
            return ("!!" if flags else "ok"), note + said + " " + " | ".join(flags), None
        if r["mut"] < 1:
            flags.append("DID NOTHING")
        new = [x for x in json.loads(js("JSON.stringify(__cands())")) if x["sig"] + "|" + x["label"] not in before]
        note = f"in page ({r['mut']} changes, {len(new)} new controls){said} " + " | ".join(flags)
        return ("!!" if flags else "ok"), note, (new if depth < 2 else None)

    def page(self, route):
        # Breadth first: each control from a fresh page, then those an in-page click revealed (2 levels).
        try:
            self.reach(route, [])
        except (RuntimeError, OSError, TimeoutError):  # Chrome dropped the connection over a long run: once more
            self.connect()
            self.reach(route, [])
        queue = [([], c) for c in json.loads(self.p.js("JSON.stringify(__cands())"))]
        self.say(f"\n=== {self.layout} {route} ({len(queue)} controls at first)")
        done = 0
        while queue and done < self.cap:
            path, c = queue.pop(0)
            done += 1
            try:
                here = self.p.js(f"!!(window.__find && __find({json.dumps(c['sig'])}, {json.dumps(c['label'])}))")
                if not here and not self.reach(route, path):
                    status, note, new = "?", "couldn't reach it again", None
                else:
                    status, note, new = self.click(c, len(path) + 1)
                queue += [(path + [c], n) for n in new or []]
            except (RuntimeError, OSError, TimeoutError) as e:
                status, note = "XX", f"lost the page: {e}"
                self.connect()
            self.flags += status != "ok"
            self.say(f"  {status} {' › '.join(x['label'][:25] for x in path + [c])} :: {note}")

    def resource(self, rid):
        self.reach(f"#/resource?id={rid}", [])
        self.p.until("!!document.querySelector('#detail .tabs [data-tab]')", 120)
        for tab in self.p.js("[...document.querySelectorAll('#detail .tabs [data-tab]')].map((b) => b.dataset.tab)"):
            self.page(f"#/resource?id={rid}" + ("" if tab == "overview" else f"&tab={tab}"))


def browse_routes():
    from demo import scenario
    sub = scenario.SUBSCRIPTION_ID
    first_set = next(r["id"] for r in scenario.RESOURCES if "virtualmachinescalesets" in r["type"].lower())
    ids = [r["id"] for r in scenario.RESOURCES if r["resourceGroup"] == scenario.RG] + [first_set]
    return [f"#/resource-group?rg={sub}/{scenario.RG}", f"#/subscription?id={sub}"], ids


def start_demo(port, log):
    out = open(log, "w")
    proc = subprocess.Popen([sys.executable, "-m", "demo.run", "--port", str(port)], cwd=HERE.parent,
                            stdout=out, stderr=subprocess.STDOUT)
    for _ in range(240):
        text = Path(log).read_text()
        if "#key=" in text:
            return proc, text[text.index("http://"):].split()[0]
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    proc.kill()
    sys.exit(f"The demo console didn't start (is the cluster up?): see {log}")


def start_chrome(chrome, port, profile):
    proc = subprocess.Popen([chrome, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                             "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json")
            return proc
        except OSError:
            time.sleep(0.5)
    proc.kill()
    sys.exit(f"Chrome didn't start: {chrome}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m demo.linkcheck", description=__doc__)
    parser.add_argument("--layout", choices=["panes", "classic", "both"], default="both")
    parser.add_argument("--only", choices=["browse", "views", "all"], default="all")
    parser.add_argument("--route", action="append", help="only this page (e.g. '#/triage'); repeatable")
    parser.add_argument("--port", type=int, default=8811, help="the demo console's port (not 8799, the usual demo)")
    parser.add_argument("--chrome-port", type=int, default=9333)
    parser.add_argument("--chrome", default=CHROME)
    parser.add_argument("--cap", type=int, default=60, help="most controls clicked per page")
    parser.add_argument("--out", default=str(HERE / ".state" / "linkcheck.txt"))
    args = parser.parse_args(argv)
    groups, ids = browse_routes()
    pages = args.route or ((VIEWS if args.only != "browse" else []) + (groups if args.only != "views" else []))
    resources = [] if args.route or args.only == "views" else ids
    Path(args.out).parent.mkdir(mode=0o700, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="linkcheck-chrome-")
    demo, url = start_demo(args.port, Path(args.out).with_suffix(".demo.log"))
    browser = start_chrome(args.chrome, args.chrome_port, profile)
    flags = 0
    try:
        with open(args.out, "w") as report:
            for layout in ["panes", "classic"] if args.layout == "both" else [args.layout]:
                crawl = Crawl(url, args.chrome_port, layout, report, args.cap)
                for route in pages:
                    crawl.page(route)
                for rid in resources:
                    try:
                        crawl.resource(rid)
                    except (RuntimeError, OSError, TimeoutError) as e:
                        crawl.say(f"  XX couldn't open {rid.split('/')[-1]}: {e}")
                        crawl.flags += 1
                        crawl.connect()
                flags += crawl.flags
            report.write(f"\n{flags} control(s) flagged\n")
        print(f"\n{flags} control(s) flagged; report: {args.out}")
    finally:
        browser.terminate()
        demo.terminate()
        shutil.rmtree(profile, ignore_errors=True)
    return 1 if flags else 0


if __name__ == "__main__":
    sys.exit(main())
