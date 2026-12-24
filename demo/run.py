"""The console against the demo cluster and a fake Azure, from a source checkout only: python -m demo.run [--port N].
Its own config, cache and logs live in demo/.state; your real settings, az login and kubeconfig are never read."""
import argparse
import os
import sys
import types
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
STATE = HERE / ".state"
KUBECONFIG = STATE / "kubeconfig"


def _settings_file():
    from demo import scenario
    from healthconsole.core import yamlio
    STATE.mkdir(mode=0o700, exist_ok=True)
    path = STATE / "config.yaml"
    if not path.exists():
        path.write_text(yamlio.dump({
            "default_tenant": scenario.TENANT_ID,
            "persona": "everything",
            "tenants": {scenario.TENANT_ID: {"open_with": "Demo", "saved_scopes": [
                {"name": "Demo", "subscriptions": [scenario.SUBSCRIPTION_NAME]}]}},
            "profiles_dir": str(STATE / "profiles"),
            "cache_dir": str(STATE / "cache"),
            "exports_dir": str(STATE / "exports"),
            "watchlist_file": str(STATE / "watchlist.yaml"),
            "logs": {"dir": str(STATE / "logs")},
            "aks": {"kubeconfig_paths": [str(KUBECONFIG)], "fetch_credentials": False},
            "triage": {"azure_status_feed": False},
            "updates": {"check": False},
        }))
    return path


def _fake_requests(session_factory):
    """`requests` for one module, with Session() swapped for the fake: exceptions and the rest stay real."""
    shim = types.ModuleType("requests")
    shim.__dict__.update(requests.__dict__)
    shim.Session = session_factory
    return shim


def install():
    """Point the console at the fake Azure. Kubernetes stays real: the kind cluster through demo/.state/kubeconfig."""
    from demo import fake_azure
    from healthconsole import web
    from healthconsole.core import acr, arm, graph, prices, pypi_stats, status_feed

    arm._pooled_session = fake_azure.FakeAzureSession
    for module in (graph, acr, status_feed, pypi_stats, prices):
        module.requests = _fake_requests(fake_azure.FakeAzureSession)
    web.AzureCliTokenProvider = fake_azure.FakeTokenProvider
    web.add_signin = lambda app, login: None  # no az login in the demo; the page hides its sign-in buttons
    os.environ["KUBECONFIG"] = str(KUBECONFIG)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m demo.run", description=__doc__)
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--log-calls", action="store_true")
    args = parser.parse_args(argv)
    if not KUBECONFIG.exists():
        sys.exit("No demo/.state/kubeconfig: run demo/cluster/up.sh first (Docker Desktop must be running).")
    os.environ["AHC_CONFIG"] = str(_settings_file())
    install()
    from healthconsole import cli
    cli.main(["--log-calls"] * args.log_calls + ["serve", "--port", str(args.port)])


if __name__ == "__main__":
    main()
