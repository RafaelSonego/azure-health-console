# Watchlist

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Pin what matters for an event: **+ Watch** sits next to every resource and resource group (Triage cards, search,
the Browse tree, Secrets, a resource's page). On the **Watchlist** tab, **Check now** (greyed out until something is on it) gives each item a
one-line status; an item that got worse since the last check turns red and says what it was. **Auto-check** is an
[alert rule](alerts.md#alerts) that watches the Watchlist (**set up** next to Check now), so it keeps checking with the tab
closed. Each tenant has its own list, saved in `~/.config/azure-health-console/watchlist.yaml`.
