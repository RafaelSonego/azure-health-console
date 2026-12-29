"""The page's scripts and the limits the routes share with `create_blueprint`."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The page's script, in load order: one global scope, so a file may only use at load what an earlier one declares.
SCRIPTS = [f"js/{name}.js" for name in (
    "core", "signin", "scope", "browse", "explore", "lists", "filters", "resource-tabs", "access", "timeline-appinsights", "network-path",
    "tab-findings",
    "investigate", "metrics", "aks-pod-logs", "aks-workloads", "aks-yaml", "aks-workload-parts", "aks-pods", "aks-problems", "aks-incident",
    "aks-nodes", "aks-capacity", "aks-capacity-fix", "vmss", "runs-on", "sections",
    "wiring", "views", "router", "triage", "triage-dashboard", "vulnerabilities", "secrets", "readiness", "summary", "cost", "audit", "watchlist",
    "settings", "logs", "servicenow", "monitoring", "scopes",
    "integrations", "nav", "user-access", "alerts", "boot")]
MAX_DEPTH = 4
SECRET_CACHE_SECONDS = 600
ALERT_CHECK_SECONDS = 900  # Is this alert right?: one check per alert, kept 15 minutes
CLIENT_ERRORS_PER_MINUTE = 30  # same fold as the Secrets tab: long past expiry is almost always unused
