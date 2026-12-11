"""Every tab the page reads through /api/explore/<view> has a route that answers it."""
import re
from pathlib import Path

from flask import Flask

from healthconsole.core import config
from healthconsole.core.arm import ArmError
from healthconsole.web import create_blueprint

JS = Path(__file__).resolve().parents[1] / "healthconsole" / "web" / "static" / "js"
VAULT = "/subscriptions/s1/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/kv"


class Refusing:
    """A client whose every read fails as Azure would: the view was found and tried to read."""
    identity = type("Identity", (), {"tenant_id": "t", "object_id": "o", "name": "n"})()

    def __getattr__(self, name):
        raise ArmError("no Azure here")


def page_views():
    text = "\n".join(p.read_text() for p in JS.glob("*.js"))
    return set(re.findall(r'exploreGet\("([a-z-]+)"', text)) | set(re.findall(r"api/explore/([a-z-]+)", text))


def test_every_view_the_page_asks_for_is_answered_and_an_unknown_one_is_not():
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: Refusing(), config.load("/nonexistent"), authorize=lambda: None))
    http = app.test_client()
    views = page_views()
    assert {"details", "nodes", "runs-on", "scale-set"} <= views  # the page's reads were found
    missing = [v for v in sorted(views) if http.get(f"/api/explore/{v}?id={VAULT}").status_code == 404]
    assert missing == []
    assert http.get(f"/api/explore/nope?id={VAULT}").status_code == 404
