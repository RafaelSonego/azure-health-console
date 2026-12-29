# Summary

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

## Summary

The headline of each view for the scope in use, written for someone who won't open the views. A **status line** on top
gives each card a colour, which its left edge shares, and its title bar when red or yellow (click one to jump to its card); **Copy summary** puts it first, then one line per card, ready
for an email or a chat.

- **Problems now:** Triage's red and yellow, the worst first; click one to open it.
- **New and resolved:** new or worse and resolved items since the summary from at least a day ago, per card. Each summary
  of a scope is kept on this machine (`cache_dir`, readable only by you); the first comparison is ready a day after the
  first one. **Clear cached data** removes them.
- **Cost:** this month, where it's heading at the rate of its fully billed days against last month, the last 7 days against the 7 before,
  30 days by day, the top subscriptions and every budget on them (spent and forecast; one read per subscription,
  16 at once). When the 7-day change includes
  the 1st of the month and that day stands out, the card says so: reservations, Marketplace and similar monthly
  charges are booked on the 1st. With more than 30 subscriptions in scope and some costs not saved in the last
  day (and no management group to read them all at once), the card waits for **Read costs**, as Cost → Spend does
  ([Cost](cost.md) says how saved costs count).
- **Security:** a tile per area of Security's checks, the first warnings, and Defender's vulnerability totals with the
  resources to fix first (reachable from the internet, then running, then CVSS).
- **Readiness:** the last full report for the scope, or Readiness's quick checks (scaling, vCPU quota, subnets, single
  instances; no Kubernetes or Key Vault reads) for the peak date last used on Readiness.
- **Your access:** what you can read, the roles you hold, the PIM roles you could activate.

Which cards show, and in what order, is the persona's `summary` list (Manager: Problems now, New and resolved, Cost,
Security, Readiness; empty shows every card). **Settings → General → Summary** sets how many items each card lists,
whether Readiness's quick checks run, when a budget turns yellow, and what New and resolved compares with.

## Guides by role

- **SRE, an incident in five minutes:** Triage (or the alert in the bar) → the resource's **Timeline** (what fired and
  changed) → **Investigate** on its App Insights → **Samples** → **Follow** a failing request → its gateway span and
  **Pod** → **Copy for incident**. Watchlist the resources you're watching during the incident.
- **DevOps, before a release or a peak:** **Readiness** with the peak's last day (what stops scaling, what expires),
  **Security** (exposure, keys, TLS), **Secrets** (expiry), **Network** (subnets running low), then **Billed while idle**.
- **Manager, the weekly review:** **Summary** → **Copy summary**; open **Cost** for the month by subscription or by a
  tag, and **Readiness** before a busy period. Every view's **Refresh** reads again; every number says how old it is.
- **Security, a posture review:** **Security** (exposure, keys, transport, deletion protection; Vulnerabilities), a
  resource's **Timeline** for who changed what, and **Access → Check someone's access** for a person's roles.
