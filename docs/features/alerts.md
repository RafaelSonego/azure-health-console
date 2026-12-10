# Alerts

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

## Alerts

Leave the console running and be told when something stops being normal. **Settings → Alerts** holds rules; each
watches a **saved scope** or **the Watchlist** and checks on an interval (2 to 30 minutes; 5 or more for a scope,
since each check queries all of it). The server runs the checks, not the page: a closed tab misses nothing, and
two tabs don't double the calls. A sleeping computer stops them, and the heartbeat says so.

- **Alerts on a change, never on a state.** The first check records a starting point, so what's already red
  doesn't alert. After that a scope rule alerts when a resource's status gets worse, a new red resource appears,
  or a new Azure Service Health event starts (Triage's cards, so about 7 Resource Graph queries per check, whatever
  the scope's size). A Watchlist rule alerts when an item's status gets worse.
- **Changing what a rule watches starts it again.** Editing the rule, or updating its saved scope (Saved scopes →
  Update with other subscriptions, groups, tags or connections), closes its open alerts ("the saved scope
  changed"), checks the new scope right away and records a new starting point. Picking a scope in the Scope bar
  without saving it doesn't change what alerts watch.
- **ServiceNow and monitoring tools** (scope rules): a new incident at or above a priority you pick (P1 and P2 by
  default), or a monitoring tool's alert (a New Relic issue) opening, when it names a resource in scope by its ID or
  a distinctive name; a short or plain name isn't enough. They use the connections the saved scope names (Saved
  scopes → Update after picking them in the Scope bar), and read what their tabs read, sharing the 60-second cache.
  A rule that asks for one its saved scope doesn't have says so. They resolve when the incident or alert closes.
- **Against last week** (Watchlist rules): a metric that doubles or halves against the same window a week earlier,
  from values each check already reads. It doesn't judge direction; it resolves when the metric is back within 2x.
- **An alert resolves itself** when what it was about is back to how it was before (a red resource back to its
  earlier status or gone from the card, a Service Health event over), at the next check that could read it: a check
  that couldn't read never counts as a recovery. It leaves the bar, History marks it **✓ resolved**, and a
  **Recovered** entry says how long it lasted. Red again later is a new alert.
- **History lists alerts, not checks.** An empty History with a recent "last check" means nothing changed. Each
  rule in Settings → Alerts (and the heartbeat's tooltip) says what its last check saw, for example "nothing new ·
  tracking 2 red, 4 yellow · 1 open incident": known problems it's watching, which alert again only if they change.
- **The bar at the very top of the page** shows unresolved alerts on every tab until **Dismiss**, how many recovered, a heartbeat
  ("last check 2 min ago, next in 3 min"), and how many rules can't run, with a link to why. **History** lists the
  last 24 hours.
- **Acknowledge** an alert to take it off the bar while it stays open (it still resolves, and getting worse alerts
  again); **snooze 1 h** takes it off the bar and brings it back if it's still open. **Snooze 1 h** on a rule (Settings
  → Alerts) keeps it checking and recording, but quiet: off the bar and no notifications until then, or **wake**.
- **Export** in History saves the last 24 hours as Markdown, CSV or PDF.
- **Browser notifications** are optional per rule, and so is one more when it's back to normal; the bar always
  shows every alert. If the browser blocks them,
  Settings → Alerts says so.
- **A check that fails** (signed out, a PIM role ended, Azure not answering) raises one alert, and another when
  checks work again, so a watcher that stopped never looks like "all fine". A rule whose saved scope was deleted,
  or a Watchlist that's empty, shows why it can't run instead.
- Alerts stay on your machine: nothing is sent to Teams, email or ServiceNow. History and starting points are in
  memory, so restarting the console clears them and records a new starting point. Rules are saved in
  `config.yaml` under the tenant (`alert_rules`).

## Is this alert right?

An alert says *something crossed a line*; it doesn't say whether that's new, or whether the line is in the right
place. **Is this alert right?**, under a fired Azure metric alert (a resource's Needs attention) and under every open
issue of a monitoring tool (its tab, and a resource's Needs attention), reads the alert's **rule** and the **last
days of what the rule watches**, and answers with numbers. Nothing in it is specific to a resource type or a tool:
every source answers the same two questions (its rule, and the history), and the same arithmetic runs on the answer.

| Source | Rule read from | History read from |
|---|---|---|
| Azure Monitor metric alerts | the alert rule (metric, aggregation, operator, threshold, window, dimensions) | Azure Monitor metrics, at the rule's own window |
| New Relic NRQL conditions | the condition named by the issue, found by name in its account (query, thresholds, window) | the condition's own NRQL with `SINCE n days ago TIMESERIES` |
| Anything else | not yet: the panel says which part the source can't give (Azure log alert rules, New Relic APM or infrastructure conditions, other tools until they implement it) | |

**The numbers** (the latest bucket is left out while it fills in):

| Number | How it's worked out |
|---|---|
| Rule true | buckets where the value crossed the threshold ÷ all buckets in `alert_check.days` |
| Now ÷ last week | the latest value ÷ the value at the same time 7 days earlier |
| Usual | the median of all the buckets |
| Threshold ÷ usual | the threshold ÷ the usual value |

**The verdicts**, each shown with its numbers and the rule (and setting) behind it:

| Verdict | When | Setting |
|---|---|---|
| **Not new** | the rule was true in at least this share of the buckets: either the threshold sits inside the values the resource normally has, or the condition has been there all along and nobody has fixed it. The numbers can't tell those two apart; the chart and the threshold ÷ usual help you decide | `alert_check.always_on_percent` (50) |
| **Unusual** | true now, and in at most this share of the buckets | `alert_check.rare_percent` (5) |
| **Rare, cleared** | true in at most that share, and not now: it fired briefly (the alert can stay open until its source closes it) | `alert_check.rare_percent` |
| **In between** | anything else | both of the above |
| **Higher / lower than last week** | now ÷ last week at least 1 + this % (or at most its inverse); *new since last week* when last week was 0 | `alert_check.change_percent` (50 = 1.5×) |
| **Not enough history** | fewer values than this | `alert_check.min_buckets` (24) |

A rule with no fixed threshold (an Azure dynamic threshold, a New Relic anomaly condition) gets only the comparisons.

**How the history is read**, and said under *How it was read* in every check:

- At the rule's own window over `alert_check.days` (plus one day, so the oldest value has one a week before it),
  when the source's reads allow it. Azure answers 7 days of 1-minute values in one read. New Relic returns at most
  366 buckets a query, so the days are split into up to 8 queries run 4 at a time: a 5-minute condition is read
  in 7. Smaller windows (1 minute) use the smallest bucket 8 queries hold (5 minutes).
- When the bucket is bigger than the rule's window, a **count or sum** is divided down to the window (an hour of a
  per-minute count ÷ 60); a **rate of a level** (NRQL's `rate(latest(…), 1 minute)`, which New Relic divides by the
  bucket's length) is multiplied back up; an **average, maximum or minimum** is compared as it is, and a spike
  shorter than a bucket can be smoothed out.
- Last week's value is the bucket exactly 7 days before now, or the nearest within one bucket when that one is
  empty.
- A rule split by dimensions (Azure) or facets (New Relic) fires when any of them crosses, so each bucket takes the one
  nearest to firing (the highest for a "greater than" rule, the lowest for a "less than" one).
- New Relic: an issue names its condition but not its ID, so the condition is found by name in the issue's account.
  When several conditions share the name, the check says so instead of guessing. The query, account and condition
  are shown so you can open them in New Relic.

**Cost:** only when you click, kept 15 minutes. Azure: one rule read and one metrics read, 1 to 1.5 s measured. New
Relic: one condition search and one NRQL query over the period (data scanned counts against your New Relic usage).

**From a terminal:** `azure-health-console alert-check --azure <alert or rule ID>`, or `--connection <name>
--account <id> --condition "<name>"` for a monitoring tool's condition, prints the same check (`--json` for all of it).
