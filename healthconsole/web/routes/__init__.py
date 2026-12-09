"""The console's routes, one module per feature: each has `register(blueprint, shared)`."""
from . import (access, alerts, checks, cost, explore, integrations, investigate, monitors, page, scope, secrets, security,
               servicenow, settings, summary, vulnerabilities, watchlist, workloads)

# Registration order: ServiceNow and the monitors before explore, whose /api/explore/<view> answers with their routes.
FEATURES = (page, scope, checks, secrets, security, cost, summary, access, watchlist, alerts, settings, integrations,
            servicenow, monitors, investigate, workloads, vulnerabilities, explore)
