import pytest

from healthconsole.core import clouds


def config(tmp_path, text):
    (tmp_path / "config").write_text(text)
    return tmp_path


@pytest.mark.parametrize("text,name", [
    ("[cloud]\nname = AzureUSGovernment\n", "AzureUSGovernment"),
    ("[cloud]\nname = AzureChinaCloud\n", "AzureChinaCloud"),
    ("[core]\noutput = json\n", "AzureCloud"),
    ("[cloud]\nname = MyAzureStack\n", "AzureCloud"),  # a cloud with endpoints of its own isn't known here
    ("not an ini file", "AzureCloud"),
])
def test_the_cloud_is_the_one_the_azure_cli_is_set_to(tmp_path, text, name):
    assert clouds.cli_cloud(config(tmp_path, text)) == name


def test_no_azure_cli_config_is_the_public_cloud(tmp_path):
    assert clouds.cli_cloud(tmp_path / "missing") == "AzureCloud"


def test_the_config_folder_follows_azure_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_CONFIG_DIR", str(config(tmp_path, "[cloud]\nname = AzureUSGovernment\n")))
    assert clouds.cli_cloud() == "AzureUSGovernment"


def test_every_cloud_has_its_three_hosts_and_the_guards_use_the_active_one():
    from healthconsole.core import arm, credentials, graph
    assert all(set(hosts) == {"arm", "graph", "portal"} for hosts in clouds.CLOUDS.values())
    assert arm.ARM_HOST == clouds.ACTIVE["arm"] and credentials.ARM_SCOPE == f"https://{clouds.ACTIVE['arm']}/.default"
    assert graph.GRAPH_HOST == clouds.ACTIVE["graph"]


def test_the_page_gets_the_active_cloud_s_portal():
    from flask import Flask
    from healthconsole.core import config as cfg
    from healthconsole.web import create_blueprint
    from tests.conftest import FakeClient
    app = Flask("test")
    app.register_blueprint(create_blueprint(lambda tenant: FakeClient(), cfg.load("/nonexistent"), authorize=lambda: None))
    page = app.test_client().get("/").get_data(as_text=True)
    assert f'data-portal="https://{clouds.ACTIVE["portal"]}"' in page
