import pytest
from flask import Flask

from healthconsole.core import config, pypi_stats
from healthconsole.core.guarded import ServiceError, WriteBlocked
from healthconsole.web import create_blueprint
from tests.conftest import FakeClient

PYPI = {"info": {"version": "1.1.1"}, "releases": {
    "1.1.0": [{"upload_time_iso_8601": "2026-11-16T20:00:00Z"}], "1.1.1": [{"upload_time_iso_8601": "2026-11-17T21:00:00Z"}],
    "0.9.0": []}}  # a version with no files was never published
RECENT = {"data": {"last_day": 12, "last_week": 40, "last_month": 198}}
OVERALL = {"data": [{"category": "without_mirrors", "date": "2026-11-17", "downloads": 150},
                    {"category": "with_mirrors", "date": "2026-11-17", "downloads": 999},
                    {"category": "without_mirrors", "date": "2026-11-16", "downloads": 48}]}


@pytest.fixture(autouse=True)
def fresh():
    pypi_stats._cache.clear()
    yield
    pypi_stats._cache.clear()


def test_summary_counts_without_mirrors_and_published_releases():
    found = pypi_stats.summarise(PYPI, RECENT, OVERALL)
    assert (found["latest"], found["releases"], found["first_release"]) == ("1.1.1", 2, "2026-11-16")
    assert (found["last_day"], found["last_month"], found["total"], found["counted_from"]) == (12, 198, 198, "2026-11-16")


def test_only_the_three_public_reads_pass_the_guard():
    pypi_stats._CLIENT.check("GET", pypi_stats.URLS["recent"])
    for method, url in (("POST", pypi_stats.URLS["recent"]), ("GET", "https://pypi.org/pypi/other-package/json"),
                        ("GET", "https://evil.example/api/packages/azure-health-console/recent")):
        with pytest.raises(WriteBlocked):
            pypi_stats._CLIENT.check(method, url)


def test_a_failure_is_reported_and_kept_briefly(monkeypatch):
    calls = []

    def down(name, session=None):
        calls.append(name)
        raise ServiceError("pypistats.org couldn't be reached from this machine.", "network")
    monkeypatch.setattr(pypi_stats, "fetch", down)
    assert "couldn't be reached" in pypi_stats.read()["error"]
    pypi_stats.read()
    assert calls == ["pypi"]


def test_about_route(monkeypatch):
    monkeypatch.setattr(pypi_stats, "fetch", lambda name, session=None: {"pypi": PYPI, "recent": RECENT, "overall": OVERALL}[name])
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), config.load("/nonexistent"), authorize=lambda: None))
    body = app.test_client().get("/api/about/pypi").get_json()
    assert body["latest"] == "1.1.1" and body["error"] is None and body["last_week"] == 40


def test_newer_compares_numbers_not_text():
    assert pypi_stats.newer("1.1.10", "1.1.9") and pypi_stats.newer("1.2.0", "1.1.0")
    assert not pypi_stats.newer("1.1.1", "1.1.2") and not pypi_stats.newer("1.1.1", "1.1.1")
    assert not pypi_stats.newer("1.1.1", "unknown") and not pypi_stats.newer("", "1.1.0")


@pytest.mark.parametrize("prefix,method", [
    ("/Users/me/.local/pipx/venvs/azure-health-console", "pipx"),
    ("C:\\Users\\me\\pipx\\venvs\\azure-health-console", "pipx"),
    ("/opt/homebrew/Cellar/azure-health-console/1.1.1/libexec", "brew"),
    ("/Users/me/project/.venv", "pip"),
])
def test_install_method_from_where_python_lives(prefix, method):
    assert pypi_stats.install_method(prefix, checkout=False) == method
    assert pypi_stats.install_method(prefix, checkout=True) == "source"


def test_a_pipx_venv_outside_the_default_pipx_home_is_still_pipx(tmp_path):
    assert pypi_stats.install_method(tmp_path, checkout=False) == "pip"
    (tmp_path / "pipx_metadata.json").write_text("{}")
    assert pypi_stats.install_method(tmp_path, checkout=False) == "pipx"


def test_update_says_how_to_upgrade_and_reads_once(monkeypatch):
    calls = []
    monkeypatch.setattr(pypi_stats, "install_method", lambda: "pipx")
    monkeypatch.setattr(pypi_stats, "fetch", lambda name, session=None: calls.append(name) or PYPI)
    monkeypatch.setattr(pypi_stats.os, "name", "posix")
    found = pypi_stats.update("1.1.0")
    assert found["newer"] and found["latest"] == "1.1.1"
    assert (found["command"], found["stop_first"], found["steps"]) == ("azure-health-console upgrade", False, "")
    assert found["notes"].endswith("/releases/tag/v1.1.1")
    pypi_stats.update("1.1.0")
    assert calls == ["pypi"]
    assert pypi_stats.update("1.1.0", enabled=False)["checked"] is False


@pytest.mark.parametrize("method, windows, command, stop_first", [
    ("brew", False, "brew upgrade azure-health-console", False),
    ("pipx", False, "azure-health-console upgrade", False),
    ("pip", False, "azure-health-console upgrade", False),
    ("pipx", True, "irm https://raw.githubusercontent.com/RafaelSonego/azure-health-console/main/install.ps1 | iex", True),
    ("source", False, "", False),
])
def test_every_install_gets_one_line_that_checks_what_it_installs(method, windows, command, stop_first):
    assert pypi_stats.upgrade_command(method, windows) == (command, stop_first)


def test_a_checkout_never_asks(monkeypatch):
    monkeypatch.setattr(pypi_stats, "install_method", lambda: "source")
    monkeypatch.setattr(pypi_stats, "fetch", lambda *a, **k: pytest.fail("no read from a checkout"))
    assert pypi_stats.update("1.1.2") == {"current": "1.1.2", "method": "source", "newer": False, "latest": "",
                                          "checked": False, "reason": "Running from a checkout: its VERSION file is the version."}


def test_update_route(monkeypatch):
    monkeypatch.setattr(pypi_stats, "install_method", lambda: "brew")
    monkeypatch.setattr(pypi_stats, "fetch", lambda name, session=None: PYPI)
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), config.load("/nonexistent"), authorize=lambda: None))
    body = app.test_client().get("/api/update").get_json()
    assert body["command"] == "brew upgrade azure-health-console" and body["checked"]


def test_unreachable_names_why_python_failed_where_a_browser_did_not():
    import requests

    class Session:
        def __init__(self, error):
            self.error = error

        def request(self, *args, **kwargs):
            raise self.error

    def said(error):
        with pytest.raises(ServiceError) as caught:
            pypi_stats.fetch("recent", session=Session(error))
        return str(caught.value)

    assert "pypistats.org" in said(requests.exceptions.SSLError("cert")) and "certificate" in said(requests.exceptions.SSLError("x"))
    assert "HTTPS_PROXY" in said(requests.exceptions.ProxyError("x"))
    assert "no answer in time" in said(requests.exceptions.ConnectTimeout("x"))
    assert "DNS" in said(requests.exceptions.ConnectionError("Failed to resolve 'pypistats.org'"))


def test_a_release_candidate_sorts_below_its_final_release():
    """1.7.0rc1 read as 1.7.1 would tell an rc tester they already have the newest when 1.7.0 comes out."""
    assert pypi_stats.newer("1.7.0", "1.7.0rc1") and pypi_stats.newer("1.7.0rc2", "1.7.0rc1")
    assert pypi_stats.newer("1.7.0rc1", "1.6.0") and pypi_stats.newer("1.7.0b1", "1.7.0a3")
    assert not pypi_stats.newer("1.7.0rc1", "1.7.0") and not pypi_stats.newer("1.6.0", "1.7.0rc1")
    assert not pypi_stats.newer("1.7.0", "1.7.0.dev3")  # not a shape this project publishes: never "newer"
    assert pypi_stats.is_prerelease("1.7.0rc1") and not pypi_stats.is_prerelease("1.7.0")


def test_the_newest_release_is_never_a_pre_release_or_a_withdrawn_one():
    files = [{"yanked": False}]
    pypi = {"info": {"version": "1.8.0rc1"}, "releases": {
        "1.6.0": files, "1.7.0": files, "1.8.0rc1": files, "1.7.1": [{"yanked": True}], "1.9.0": []}}
    assert pypi_stats.latest_final(pypi) == "1.7.0"
    assert pypi_stats.latest_final({"info": {"version": "2.0.0"}, "releases": {}}) == "2.0.0"
    assert pypi_stats.summarise(pypi, {}, {})["latest"] == "1.7.0"


def test_about_counts_releases_and_release_candidates_apart():
    files = [{"yanked": False}]
    got = pypi_stats.summarise({"info": {}, "releases": {"1.6.0": files, "1.7.0rc1": files, "1.7.0rc2": files, "1.5.0": []}}, {}, {})
    assert got["latest"] == "1.6.0" and got["releases"] == 1 and got["candidates"] == 2


def test_pipx_suffix_comes_from_pipx_s_own_record_of_this_copy(tmp_path):
    import json
    assert pypi_stats.pipx_suffix(tmp_path) == ""  # not a pipx copy
    record = tmp_path / "pipx_metadata.json"
    for main_package, suffix in (({"package": "azure-health-console", "suffix": "-rc"}, "-rc"),
                                 ({"package": "azure-health-console", "suffix": ""}, ""),
                                 ({"package": "azure-health-console", "suffix": "-rc; rm -rf ~"}, ""),
                                 ("not an object", "")):
        record.write_text(json.dumps({"main_package": main_package}))
        assert pypi_stats.pipx_suffix(tmp_path) == suffix
    record.write_text("{broken")
    assert pypi_stats.pipx_suffix(tmp_path) == ""


def test_the_menu_s_upgrade_line_names_a_suffixed_copy_s_own_command():
    """`azure-health-console upgrade` from an -rc copy's menu would run (and upgrade) the Homebrew copy instead."""
    assert pypi_stats.upgrade_command("pipx", windows=False, suffix="-rc") == ("azure-health-console-rc upgrade", False)
    assert pypi_stats.upgrade_command("pipx", windows=False, suffix="") == ("azure-health-console upgrade", False)
