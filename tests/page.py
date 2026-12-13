"""The page's real scripts, loaded in order into V8 behind a small fake browser (tests/js/browser.js), so a test calls
the functions the browser runs and checks what they return or draw."""
import json
from pathlib import Path

from py_mini_racer import MiniRacer

from healthconsole.web import SCRIPTS

STATIC = Path(__file__).resolve().parents[1] / "healthconsole" / "web" / "static"
BROWSER = (Path(__file__).parent / "js" / "browser.js").read_text()
_SOURCES = [(name, (STATIC / name).read_text()) for name in ("diagram.js", *SCRIPTS)]  # the template loads diagram.js first


class Page:
    def __init__(self, before="", sources=None):
        """`before`: JS run after the fake browser, before the page's scripts (an address, saved storage).
        `sources`: (name, text) pairs to load instead of the console's scripts (the project page's)."""
        self.ctx = MiniRacer()
        self.ctx.eval(BROWSER)
        if before:
            self.ctx.eval(before)
        for name, source in _SOURCES if sources is None else sources:
            try:
                self.ctx.eval(source)
            except Exception as error:
                raise AssertionError(f"{name} failed to load: {error}") from None

    def js(self, expression):
        """The value of a JS expression, as JSON (Sets and Maps become lists)."""
        text = self.ctx.eval(f"""JSON.stringify((() => {{ return ({expression}); }})(),
            (k, v) => v instanceof Set ? [...v] : v instanceof Map ? [...v.entries()] : v === undefined ? null : v)""")
        return None if text is None else json.loads(text)

    def run(self, code):
        """Run statements (set state, define helpers); returns nothing."""
        self.ctx.eval(f"(() => {{ {code} }})();")

    def call(self, function, *args):
        """function(*args) with the arguments passed as JSON."""
        return self.js(f"{function}(...{json.dumps(list(args))})")

    async_marker = "__async_result"

    def at(self, iso):
        """Freeze the page's clock (Date.now and new Date()) at an ISO time."""
        self.run(f"""const fixed = new Date({json.dumps(iso)}).getTime(), RealDate = Date;
            globalThis.Date = class extends RealDate {{ constructor(...a) {{ super(...(a.length ? a : [fixed])); }}
              static now() {{ return fixed; }} }};""")

    def wait(self, expression):
        """Await a promise-returning expression (fetch answers come from __answers), then its value."""
        self.ctx.eval(f"""globalThis.{self.async_marker} = undefined;
            Promise.resolve().then(() => {expression}).then((v) => {{ globalThis.{self.async_marker} = {{ v }}; }},
                (e) => {{ globalThis.{self.async_marker} = {{ e: String(e && e.stack || e) }}; }});""")
        for _ in range(50):
            done = self.js(f"globalThis.{self.async_marker}")
            if done is not None:
                if "e" in done:
                    raise AssertionError(done["e"])
                return done.get("v")
            self.ctx.eval("0")  # lets pending promise jobs run
        raise AssertionError(f"{expression} never settled")

    def element(self, element_id):
        return self.js(f"(({{ innerHTML, textContent, value, hidden, disabled }}) => ({{ innerHTML, textContent, value, hidden, disabled }}))($({json.dumps(element_id)}))")
