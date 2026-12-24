"""Which Azure cloud the console talks to: the one the Azure CLI is set to (`az cloud set`), whose tokens are the
only ones it gets. Its hosts for Resource Manager, Microsoft Graph and the portal, read once at start."""
import configparser
import os
from pathlib import Path

CLOUDS = {
    "AzureCloud": {"arm": "management.azure.com", "graph": "graph.microsoft.com", "portal": "portal.azure.com"},
    "AzureUSGovernment": {"arm": "management.usgovcloudapi.net", "graph": "graph.microsoft.us", "portal": "portal.azure.us"},
    "AzureChinaCloud": {"arm": "management.chinacloudapi.cn", "graph": "microsoftgraph.chinacloudapi.cn",
                        "portal": "portal.azure.cn"},
}
DEFAULT = "AzureCloud"


def cli_cloud(config_dir=None):
    """The Azure CLI's cloud name from its config file ([cloud] name); AzureCloud when unset or unknown."""
    folder = Path(config_dir or os.environ.get("AZURE_CONFIG_DIR") or Path.home() / ".azure")
    parser = configparser.ConfigParser()
    try:
        parser.read(folder / "config", encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError):
        return DEFAULT
    name = parser.get("cloud", "name", fallback=DEFAULT)
    return name if name in CLOUDS else DEFAULT


NAME = cli_cloud()
ACTIVE = {"name": NAME, **CLOUDS[NAME]}
