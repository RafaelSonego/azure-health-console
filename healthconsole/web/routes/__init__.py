"""The console's routes, one module per feature: each has `register(blueprint, shared)`."""
from . import (access, alerts, capacity, checks, cost, explore, integrations, investigate, monitors, page, scope, secrets, security,
               servicenow, settings, summary, vulnerabilities, watchlist, workload_page, workload_time, workloads)

# Registration order: ServiceNow and the monitors before explore, whose /api/explore/<view> answers with their routes.
FEATURES = (page, scope, checks, secrets, security, cost, summary, access, watchlist, alerts, settings, integrations,
            servicenow, monitors, investigate, workloads, workload_page, workload_time, capacity, vulnerabilities, explore)
