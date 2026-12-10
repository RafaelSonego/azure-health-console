# Settings

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

## Settings

A menu on the left: **General** (saved scopes, Open with, Triage), **Thresholds** (health, expiry, Service Bus,
subnets), **Dependency graph**, **AKS**, **Files and Watchlist**, **Integrations**, **Alerts** and **Logs**. Each setting has a plain
name, what it does, its default, and its config key in small print; **reset** puts back a changed one. Opened from a
rule's *change* link on another page, it scrolls to that setting, outlines it, and says **← Back to …** that page;
a status decided by several settings has one *change these rules* link, which outlines each of them.

A bar at the bottom appears as soon as something changes ("2 unsaved changes: …") with **Discard** and **Save**.
Save validates first (nothing is written if a value is wrong, and the message says which), keeps your comments
and the previous file as `config.yaml.bak`, and applies at once. *Open with* waits for Save too, like the rest of
General; only **Integrations** and **Alerts** save as you make each change, and say so at the top. **Reload from file**
picks up hand edits.

## Thresholds: App Insights, failing now

Triage's **App Insights: failing now** card, Summary's copy of it, Investigate's step 1 and a resource's App
Insights tab all decide with these six settings, so they always list the same components. Each component's last hour
is read from its metrics and set against the same hour a week earlier.

**Listed** when its last hour reaches either minimum, *whatever last week did*: a component that failed 1,000,000
times last week and 100,000 times this hour is still failing, so it's listed.

| Setting | Key | Default | What it does |
|---|---|---|---|
| Listed at failed requests (last hour) | `appinsights.failed_min` | 5 | listed at this many failed requests or more |
| Listed at exceptions (last hour) | `appinsights.exceptions_min` | 10 | also listed at this many exceptions or more |
| Red at failure rate (%) | `appinsights.critical_rate_percent` | 20 | red when this share of its requests failed or more… |
| Red at failure rate, with failed requests at least | `appinsights.critical_failed_min` | 20 | …and at least this many failed, so 6 failures out of 10 requests stay yellow |
| Red when the failure rate is up by (points) | `appinsights.failed_rate_points` | 1 | also red when its failure rate is more than this many points above the same hour last week |
| Red when exceptions reach (% of last week) | `appinsights.exceptions_percent` | 200 | also red when its exceptions reach this share of the same hour last week (200 = doubled) |

**Red** (critical) when any *Red* setting is met, otherwise **yellow** (warning). The line under the status says
what was found, against last week, and each reason links to the setting that decided it.

| Last hour | Same hour last week | Result (defaults) |
|---|---|---|
| 3 failed, 4 exceptions | anything | not listed: under both minimums |
| 101,571 failed of 7,008,577 (1.4%) | 1.3% | yellow: failing, not a lot and not up by more than 1 point |
| 100,000 failed of 5,000,000 (2%) | 20% | yellow: better than last week, still failing |
| 60 failed of 100 (60%) | 20% | red: 20% or more with 20 or more failed (and up 40 points) |
| 240 exceptions | 0 | red: exceptions at least doubled |

To quiet a component that always fails a little, raise **Listed at failed requests**; to see only what got worse,
there's no switch: worse is what turns a row red.

## Logs

**Settings → Logs** shows what happened in the console, on this machine. Nothing in it is sent anywhere, and it never
holds tokens, keys or secret values (they're hidden before anything is written). Pick **Today**, **Last 7 days** or
**Last 30 days**; the filter box finds any text, such as an error ID.

- **Errors:** a bug in the console, a check that failed, or an error in the page itself, each with an ID. When the page
  says *error ID 7f3a2c1d*, that's the row here; **Details** has the stack trace and **Copy for a bug report** copies it
  with subscription and object IDs hidden.
- **What was done:** who did what and when: settings saved (which ones), connections and keychain secrets changed,
  Watchlist and alert rules, sign-in and sign-out, every read started, and the sensitive reads (Check someone's access
  names who was looked up). A request without the console's key is listed as *refused*.
- **Requests sent:** first the answer, "✓ Only reads left this machine today" (or what didn't), then every request the
  console sent, one block per service with its address and total, by method and path (names and IDs as `{…}`) and how
  each was answered. Each POST says which read it is: services take a few reads only as POST (Resource Graph, Log
  Analytics and Cost Management queries, the AKS user credential, New Relic's GraphQL, the ServiceNow sign-in token).
  Anything else is stopped before it's sent and counted as *refused*. *No answer* means a timeout or a dropped connection.

The log is kept while the console runs with `serve`: one file per kind and day in `logs.dir`, readable only by you,
deleted after `logs.keep_days` (30).
