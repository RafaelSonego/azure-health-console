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

## Every setting

Each pane, top to bottom, as the page shows it: the name you see, its default, what it does and its key in
`config.yaml`. **General** also holds **Open with** and the saved scopes (above). Not listed here:

- **Integrations** (ServiceNow and the monitoring tools) and **Alerts** (the console's own alert rules) save as you
  make each change: see [ServiceNow](servicenow.md), [Monitoring tools](monitoring-tools.md) and [Alerts](alerts.md).
- **Settings only in the file** (personas, the access audit's ignored actions, kubeconfig paths, older keys): see
  [The settings file](#the-settings-file).

### General

**Persona**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Open as (View as) | ask on first run | The persona the console opens with: its home page, which views lead the menu, card order and detail. Empty asks on first run, then keeps the last one picked in this browser. View as still switches it for the session. | `persona` |

**Triage**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Refresh Triage by itself | Off | Refresh Triage by itself while it's open and visible, marking what's new since the previous refresh. 0 is off; each refresh costs about as much as pressing Refresh. | `triage.auto_refresh_minutes` |
| Changes shown on problems, looking back (hours) | 1 | How far back Triage looks for changes on the resources it lists as problems, in hours. | `triage.changes_hours` |
| Include changes made by Azure itself | off | Include changes made by Azure itself (noisy). | `triage.include_system_changes` |
| Read the public Azure status feed | on | Read the public Azure status feed (azure.status.microsoft) for Azure-wide outages on the service status card (the public cloud only: not read on Azure Government or China). No token; nothing about you is sent. | `triage.azure_status_feed` |
| Check AKS pods whenever Triage loads | off | Check AKS clusters' pods each time Triage reads its cards (opening, Refresh, auto-refresh), as the AKS card's button does; slower with many clusters. Off: the card is grey until you press the button. | `triage.aks_pod_check` |
| Autoscale near its maximum at (% of the maximum) | 80 | Triage lists a resource whose autoscale instance count is at this share of its maximum or more (at the maximum is red). | `triage.capacity_near_max_percent` |
| Show resolved Service Health issues for (hours) | 24 | Triage keeps showing Service Health issues this many hours after they're resolved. | `triage.resolved_hours` |
| Scan Key Vaults automatically up to (vaults) | 200 | The Secrets tab scans Key Vaults automatically up to this many vaults; above it, a Scan now button. Readiness reads at most this many and names the rest. | `triage.secret_scan_max_vaults` |
| Say a scope is big past (subscriptions) | 30 | A scope with more subscriptions than this gets a notice under the scope bar saying what that means for Triage, costs and secrets, and how to narrow it; costs not saved on this machine in the last day wait for Read costs (Azure throttles them). | `triage.big_scope_subscriptions` |
| Say a scope is big past (resources) | 5000 | The same notice for a scope with more resources than this, whatever its number of subscriptions. | `triage.big_scope_resources` |

**Summary**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Items listed per card | 3 | Summary: how many items each card lists (problems, findings, subscriptions). | `summary.top_items` |
| Run Readiness's quick checks on open | on | Summary runs Readiness's quick checks (scaling, quotas, subnets, single instances) when it opens. Kubernetes and Key Vault checks stay on the Readiness page. | `summary.readiness_quick` |
| Budget turns yellow at (% spent) | 80 | Summary: a budget spent or forecast past this share turns yellow (100% is red). | `summary.budget_warn_percent` |
| New and resolved compares with (hours ago) | 24 | Summary's New and resolved compares with the summary from at least this many hours ago (24 = since yesterday). | `summary.compare_hours` |
| Keep summaries for (days) | 8 | Summary: how many days of summaries are kept on this machine for New and resolved. | `summary.keep_days` |

**Alerts**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Keep the Alerts bar's alerts for (hours) | 24 | How long the Alerts bar keeps the console's own alerts, in hours (1 to 168). Kept in memory, at most 500 per sign-in: a restart clears them. | `alerts.history_hours` |

**Secrets**

| Setting | Default | What it does | Key |
|---|---|---|---|
| secrets.refresh_hours | 3 | Secrets → Key Vaults: each vault's list (names and expiry dates, never values) is kept on this machine and read again when Secrets opens once older than this many hours (1 to 168); Refresh reads them all at once. Readable only by you; Clear cached data removes them. | `secrets.refresh_hours` |

**Access audit**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Keep the last result for (days, 0 = never) | 7 | Access audit: keep its last result per scope on this machine this many days, so it opens at once with its age shown; Refresh reads it again. 0 keeps nothing. Readable only by you; Clear cached data removes it. | `audit.keep_days` |

**Access audit: apps' roles**

| Setting | Default | What it does | Key |
|---|---|---|---|
| app_roles.refresh_hours | 12 | Apps' roles across the tenant (Secrets → all in the tenant, Access audit → whole tenant, an app's check): kept on this machine and read again in the background once older than this many hours (1 to 168); Refresh reads them at once. Readable only by you; Clear cached data removes them. | `app_roles.refresh_hours` |

**Page**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Open where I left off | off | Open where you left off: the Workloads page and a workload's tab, the sections you folded, the Cost and Security pages, kept in this browser. Off: each opens on its first view (What's wrong now, Overview, problems open), and a place is kept only while you stay on that resource (a workload's tab, on that workload). Your theme, layout, sorting and time windows are kept either way. | `page.remember_views` |

**Updates**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Tell me when a new version is out | on | Ask PyPI, once every 6 hours while the page is open, whether a newer version is out, and say so in the account menu, with About giving the upgrade command for how it was installed (pip, pipx, Homebrew); never from a checkout. Nothing about you is sent; off for machines that can't reach PyPI or teams that pin a version. | `updates.check` |

### Thresholds

**Health**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Metric window for “now” (minutes) | 15 | Metric window for "now", in minutes; a group's Against last week compares the same window. | `health.window_minutes` |
| Compare with the same window last week | on | Show the same window a week earlier next to each metric. | `health.compare_last_week` |
| Changes shown per resource (hours) | 24 | Recent changes shown per resource, in hours. | `health.changes_hours` |
| Ignore stateless alerts older than (hours) | 24 | Stateless alerts older than this are ignored, in hours. | `health.alert_hours` |
| Critical from alert severity (Sev0 is worst) | 1 | Alerts at this severity or worse count as critical (Sev0 is worst). | `health.critical_max_severity` |
| Warning from alert severity | 2 | Alerts at this severity or worse count as warning; milder ones are shown only. | `health.warning_max_severity` |
| Metrics picked for types without a profile | 8 | Metrics picked automatically for types without a profile. | `health.heuristic_limit` |
| Expiry turns yellow (days before) | 30 | Secrets, keys and certificates turn yellow this many days before expiry. | `health.expiry_warning_days` |
| Expiry turns red (days before) | 7 | ...and red this many days before expiry (expired is always red). | `health.expiry_critical_days` |
| Run Azure's detectors in each check | on | Run Azure's health/risk detectors in each snapshot (AKS, App Service, Redis). | `health.detectors` |
| Moved against last week at (% of last week) | 200 | A group's "moved most against last week": a metric at this share of last week's value or more (200 = doubled), or at its inverse or less (halved). | `health.baseline_change_percent` |

**Network**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Subnet turns yellow at (% of IPs used) | 80 | A subnet with this share of its usable IPs in use turns yellow. | `network.subnet_warning_percent` |
| Subnet turns red at (% of IPs used) | 90 | ...and red at this share. | `network.subnet_critical_percent` |
| Port names | none | Network tab: your own names for ports, shown before the well-known ones (one per line, a port or range = what it is, e.g. 9449 = Payments API). | `network.port_names` |

Port names are for ports only your organization knows (an in-house API, a vendor's agent). In the file:

```yaml
network:
  port_names:
    9449: Payments API
    19100-19899: Vendor monitoring agents
```

**Service Bus**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Queue or topic turns yellow at (% full) | 80 | A Service Bus queue or topic this full (% of its maximum size) turns yellow. | `servicebus.full_warning_percent` |
| Queue or topic turns red at (% full) | 95 | ...and red at this share; once full, senders are refused. | `servicebus.full_critical_percent` |
| Messages waiting unread for (minutes) | 60 | A queue or subscription with messages waiting, and nothing sent to it or read from it for this many minutes, is flagged: its reader may be down. 0 turns it off. | `servicebus.idle_minutes` |

**Server errors (5xx)**

The 5xx in the last hour of an Application Gateway, an API Management service, a Front Door profile, a container app or
an Azure OpenAI account
(on its Details tab; API Management's from its backends and its own, each judged on its own) turn red when either "red at" setting is reached, else yellow
when either "yellow at" is. The share counts only from the minimum, so a quiet hour's 3 errors in 10 requests stay
uncoloured; the count counts at any volume, so 2,000 errors in a billion requests still turn yellow.

| Setting | Default | What it does | Key |
|---|---|---|---|
| 5xx count by share from (responses, last hour) | 20 | Application Gateway, API Management, Front Door, Container Apps and Azure OpenAI: 5xx responses in the last hour count by their share only from this many (3 of 10 is noise, not 30% failing). | `app_gateway.errors_min` |
| 5xx yellow at (% of requests) | 1 | Its 5xx turn yellow at this share of its requests or more (with the minimum above)... | `app_gateway.errors_warning_percent` |
| 5xx red at (% of requests) | 5 | ...and red at this share or more. | `app_gateway.errors_critical_percent` |
| 5xx yellow at (responses, last hour) | 1000 | They also turn yellow at this many in the hour, whatever the share: at high volume 1% is many people. | `app_gateway.errors_warning_count` |
| 5xx red at (responses, last hour) | 10000 | ...and red at this many. | `app_gateway.errors_critical_count` |

**Cost**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Cost spike at (% of a usual day) | 200 | Cost: a day at this share of the usual day or more (the median of the 7 before) is a spike. | `cost.spike_percent` |

**Security**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Ports that are a warning when open to the internet | 22, 3389, 1433, 3306, 5432, 6379, 27017, 5985, 5986 | Security: ports that are a finding when open to the internet (comma-separated numbers). | `security.risky_ports` |

**Vulnerabilities**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Runtime end of support turns yellow (days before) | 90 | Security: an App Service runtime turns yellow this many days before its end of support. | `vulnerabilities.eol_warning_days` |
| AI model retirement turns yellow (days before) | 60 | Azure OpenAI Details and Triage's AI model retirements card: a deployment's model version turns yellow this many days before Azure retires it (red within 7), when the deployment won't move to a newer version by itself. | `vulnerabilities.model_retirement_warning_days` |

**App Insights: failing now:** six settings, explained with examples in
[Thresholds: App Insights, failing now](#thresholds-app-insights-failing-now) below.

**Is this alert right?**

| Setting | Default | What it does | Key |
|---|---|---|---|
| Days of history to read | 7 | Is this alert right?: how many days of history to read (1 to 30). | `alert_check.days` |
| Fewest values before a verdict | 24 | ...the fewest values needed before any verdict is given. | `alert_check.min_buckets` |
| Fires on ordinary values at (% of history) | 50 | ...a rule true in at least this share of the history fires on ordinary values: its threshold is set too close. | `alert_check.always_on_percent` |
| Unusual at (% of history) | 5 | ...a rule true now but in at most this share of the history is unusual. | `alert_check.rare_percent` |
| A change against last week at (%) | 50 | ...now this much higher (or lower) than the same time last week counts as a change, e.g. 50 = 1.5×. | `alert_check.change_percent` |

### Dependency graph

How far a resource's or a group's graph reaches ([Browse](browse.md) has the graph itself).


| Setting | Default | What it does | Key |
|---|---|---|---|
| Draw dependencies on every click | off | Draw the dependency graph on every click. Off: a click checks only that resource (fast), and Show dependencies draws the graph. | `graph.auto` |
| Check the graph again by itself | Every 5 minutes | Check the graph again by itself while it's on screen (a resource's dependencies, or a group's graph), redrawing only the graph. 0 is off; each re-check costs about as much as Check again. | `graph.refresh_minutes` |
| Hops to follow | 2 | How many hops to follow from a selected resource. | `graph.depth` |
| Stop drawing at (resources) | 60 | Stop drawing a graph at this many resources. | `graph.max_nodes` |
| Also find what points at a resource | on | Also find resources that point at the selected one (private endpoints, gateways). | `graph.inbound` |
| At most this many inbound resources | 25 | At most this many inbound resources. | `graph.inbound_limit` |
| Where to look for inbound references | The same subscription | Where to look for inbound references; tenant is slower but finds hub private endpoints. | `graph.inbound_scope` |

### AKS

| Setting | Default | What it does | Key |
|---|---|---|---|
| Fetch the AKS user credential when no kubeconfig matches | on | Fetch the AKS user credential from Azure when no local kubeconfig context matches. | `aks.fetch_credentials` |
| Memory near its limit at (% of the limit) | 85 | A container using this share of its memory limit or more is near being OOMKilled (red). | `aks.memory_near_limit_percent` |
| CPU throttled at (% of the limit) | 80 | A container using this share of its CPU limit or more is being throttled (red). | `aks.cpu_near_limit_percent` |
| CPU above its request at (% of the request) | 90 | A container using more than this share of its CPU request relies on spare node CPU (yellow). | `aks.cpu_above_request_percent` |
| CPU unused below (% of the request) | 30 | A container using less than this share of its CPU request has CPU reserved and unused (a setup note). | `aks.cpu_idle_percent` |
| HPA target counts as high above (%) | 85 | An HPA utilization target above this is high: pods are nearly full before it adds more. | `aks.hpa_target_high_percent` |
| HPA near its maximum at (% of maxReplicas) | 80 | An HPA at this share of its maxReplicas or more has little room left (at the maximum is red). | `aks.hpa_near_max_percent` |
| HPA metric far over its target at (% of the target) | 150 | An HPA metric at this share of its target or more means the request is too low (150 = 1.5×); a pod over it while the average is under the target is named too (yellow). | `aks.hpa_overshoot_percent` |
| Node pool nearly full at (% of allocatable requested) | 80 | A node pool whose pods request this share of its allocatable CPU or memory has little room left. It turns yellow, and is a finding, only when the pool can't grow; one the autoscaler can still add nodes to stays plain. | `aks.pool_requests_percent` |
| Restarts turn yellow from | 5 | Container restarts from this many on are a warning; fewer are only shown. | `aks.restarts_warning` |
| Failed pods are left over after (hours) | 24 | A Failed pod older than this many hours is left over (usually already replaced): listed apart on Workloads, and info rather than a warning on Check and the AKS card. | `aks.leftover_hours` |
| A rollout is recent within (hours) | 24 | A rollout within this many hours shows on its workload as recent. | `aks.rollout_hours` |
| Node image turns yellow at (days old) | 60 | A node pool's OS image this many days old turns yellow (Nodes and Security). | `aks.node_image_warning_days` |
| Node image turns red at (days old) | 180 | ...and red at this age. | `aks.node_image_critical_days` |
| Azure host events on Nodes, read back (days) | 30 | Nodes: how many days of Azure's own events about each node's VM to read, and of a scale set's health on Instances (1 to 90; Azure keeps 90). A failing host is announced about 30 days ahead. | `aks.host_events_days` |
| Look back's default for restarts | 1 hour | Workloads' Look back on *default*: restarts are counted over this many hours. | `aks.restarts_look_back_hours` |
| Look back's default for OOM kills | 24 hours | ...OOM kills are listed over this many hours (Container Insights and the monitoring tool). | `aks.oom_look_back_hours` |
| Look back's default for warning events | 1 hour | ...warning events are listed over this many hours. | `aks.events_look_back_hours` |
| OOM kill: probably its own limit at (% of the limit) | 90 | An OOM kill is probably the container's own limit when memory was at this share of the limit just before (no kernel message). | `aks.oom_near_limit_percent` |
| OOM kill: probably the node at (% of node memory) | 95 | ...and probably the node running out when the node was at this share of its memory. | `aks.oom_node_full_percent` |
| Capacity planning's spare room (%) | 15 | Capacity planning's suggestions leave this much room above what a workload uses now, or above the limit its pods were killed at. | `aks.plan_headroom_percent` |

### Files

| Setting | Default | What it does | Key |
|---|---|---|---|
| Tenant to open with | empty | Tenant ID to open with; empty follows the az CLI default. | `default_tenant` |
| Watchlist file | ~/.config/azure-health-console/watchlist.yaml | Where the Watchlist is saved. | `watchlist_file` |
| Health profiles folder | ~/.config/azure-health-console/profiles | Folder with your own health profiles. | `profiles_dir` |
| Exports folder | exports | Where the export command writes files. | `exports_dir` |
| cache_dir | ~/.cache/azure-health-console | Where costs are kept between runs (costs-<tenant>-<account>.json.gz, readable only by you). | `cache_dir` |
| PDF font (.ttf) | empty | A .ttf font for PDFs with non-Latin names; empty uses built-in fonts. | `pdf_font` |

| Setting | Default | What it does | Key |
|---|---|---|---|
| Log folder | ~/.local/state/azure-health-console/logs | Where this machine's log is kept: errors, what was done in the console and every request it sent (Settings → Logs). Readable only by you. | `logs.dir` |
| Days the log keeps | 30 | Days the log keeps, 1 to 365; older days are deleted. | `logs.keep_days` |

## The settings file

Everything above is saved in one file, `config.yaml`; Settings writes it for you, and every setting is optional.

| System | File |
|---|---|
| macOS / Linux | `~/.config/azure-health-console/config.yaml` |
| Windows | `C:\Users\<you>\.config\azure-health-console\config.yaml` |

To keep it elsewhere, set `AHC_CONFIG` to its path, or pass `--config <path>` before any command. The console uses
settings, health profiles, the Watchlist and its own data only from files and folders no other account can change (on
macOS and Linux: yours or root's, without write access for others, folders above included). Yours are tightened for
you; anything else stops with the `chmod` to run. A settings file over 1 MB (256 KB for a profile) isn't read.
Unknown keys are rejected, so a typo fails loudly. After editing it by hand, `azure-health-console config` prints the
file in use, the tenant entry that matched, each saved scope with how many subscriptions its patterns pick, and Open
with; then **Reload from file** in Settings (or restart the console).

### Per tenant

Scopes, connections and alert rules belong to one **tenant**, because the same person often works in more than one.
Name it whichever way is easiest:

| Key | Example | When to use |
|---|---|---|
| `"*"` | `"*":` | you use one tenant; applies to every tenant (not for saved scopes or integrations) |
| the tenant's domain | `contoso.onmicrosoft.com:` | readable; `az account show --query tenantDefaultDomain -o tsv` |
| the tenant ID | `00000000-0000-0000-0000-000000000000:` | if you already have it |

```yaml
tenants:
  contoso.onmicrosoft.com:
    open_with: Prod                 # none | all | a saved scope's name
    saved_scopes:                   # Scope bar → Saved scopes ▾ → Save current as… writes these
      - name: Prod
        subscriptions: ["app-*-002", "app-*-003"]
        resource_groups: ["*-checkout-*"]       # optional: only these groups
        tag_filters: {costcenter: "1234567"}    # optional: only groups with this tag
        connections: {servicenow: SN Prod, newrelic: NR Prod}
    integrations:                   # Settings → Integrations writes these
      servicenow:
        - {name: SN Prod, enabled: true, instance: "https://yourcompany.service-now.com", auth: basic, username: your.name}
      monitors:
        - {name: NR Prod, type: newrelic, enabled: true, region: us, account_ids: [1234567]}
    alert_rules:                    # Settings → Alerts writes these
      - {name: Prod, scope: Prod, signals: [status, new_red, service_health], interval_minutes: 5, notify: true}
```

Each tenant's entry holds `open_with`, `saved_scopes`, `integrations` and `alert_rules`.

- **Saved scopes:** `name`, `subscriptions`, `resource_groups`, `tag_filters` and `connections` (the ServiceNow and
  monitoring connections it picks). Subscriptions and groups are names, IDs or patterns, matched ignoring case: `app-prod-002`
  exactly that one, `app-*-002` every environment of `app-…-002`, `*-002` everything ending in `-002` (quote a
  pattern that starts with `*`, as YAML requires). No scope may be called `none` or `all`.
- **Integrations:** passwords, client secrets and API keys are never written here: they go to your OS keychain (or
  `AHC_…` environment variables). A ServiceNow entry takes `name`, `enabled`, `instance`, `username`, `auth` (`basic`, `oauth_browser` for your own login,
  `oauth_client` for a service account), `client_id`, `tables`, `incident_filter`, `include_resolved`,
  `match_fields`, `change_history_days`, `change_ahead_days`, `change_max_records`, `incident_max_records`,
  `max_records` and `change_match_fields`; [ServiceNow](servicenow.md) and the README's
  [setup](../../README.md#connecting-servicenow-and-monitoring-tools) say what each changes. A monitor entry takes
  `name`, `type`, `enabled` and its tool's fields: `newrelic` `region` (`us` or `eu`), `account_ids` and
  `log_attributes` (below); `datadog` `site`; `grafana` `url` and `auth` (`token` or `azure`). Only New Relic
  connects today; a Datadog or Grafana entry already in the file still loads and shows its card.
- **Alert rules:** `scope` (a saved scope) or `watchlist: true`, `signals` (`status`, `new_red`, `service_health`,
  `servicenow`, `monitors`; a Watchlist rule `status`, `last_week`), `servicenow_priority` (1 to 5),
  `interval_minutes` (2 to 30; 5 or more for a scope), `notify`, `notify_recovered`, `enabled`. See [Alerts](alerts.md).

### Only in the file

- **`personas:`** changes a built-in persona (`manager`, `sre`, `devops`, `security`, `everything`) by giving only
  the fields that differ, or adds your own (`label` and `views` at least). Fields: `label`, `about`, `home` (the
  view it opens on), `views` (`triage` `summary` `investigate` `readiness` `security` `cost` `browse` `secrets`
  `network` `tools` `watchlist` `access`), `cards` (Triage's, in order: `alerts` `appinsights` `service_health`
  `failed` `aks` `autoscale` `private_endpoints` `public_access` `subnets`), `tabs` (a resource's, in order:
  `overview` `timeline` `metrics` `workloads` `nodes` `kubectl` `capacity` `appinsights` `details` `scaling` `diagnostics`
  `vulnerabilities` `recommendations` `cost` `security`), `detail` (`full` or `summary`) and `summary` (Summary's
  cards in order, empty for all: `problems` `changes` `cost` `security` `readiness` `access`). The console checks the
  names and says what's wrong.

  ```yaml
  personas:
    sre: {home: investigate}
    finops: {label: FinOps, views: [cost, summary, browse], tabs: [cost, overview], detail: summary}
  ```
- **`audit.ignore_actions`:** actions and data actions Security → Access audit doesn't count (wildcards allowed);
  [Security](security.md#access-audit) says why each default is there. Remove an entry to count it; the defaults
  are `Microsoft.Support/*`, `*/*download*/action`, `Microsoft.Insights/alertRules/*`,
  `Microsoft.Resources/deployments/*`, `*/operationResults/*`, `*/register/action`,
  `Microsoft.ResourceHealth/*/action`, `Microsoft.Storage/storageAccounts/blobServices/generateUserDelegationKey/action`,
  `*/readMetadata/action`, `Microsoft.KeyVault/vaults/*/read`, `Microsoft.OperationalInsights/*/read`,
  `Microsoft.OperationalInsights/workspaces/jobs/export/action`, `Microsoft.Insights/*/read`, `Microsoft.Monitor/*/read`,
  `*/logstream/action`, `Microsoft.ContainerService/managedClusters/*/read` and
  `Microsoft.ContainerService/managedClusters/listClusterUserCredential/action`.
- **`aks.kubeconfig_paths`:** kubeconfig files or folders read besides the usual ones; the AKS pane shows them.
- **`log_attributes`** on a New Relic connection: per resource type, the log attribute that holds the resource's
  name (`microsoft.web/sites: app_name`), so **Logs** also finds lines that name it there; its Integrations card lists
  them and Save keeps them.
- **From before 1.0.0:** `favourite_subscriptions`, `favourite_resource_groups`, `tag_filters` and `triage.scope`
  still work, as a saved scope called *Favourites* (and *Favourite groups*). Triage, Settings and the Saved scopes
  menu offer **Move them into saved scopes**: one click writes them as saved scopes and Open with under this tenant
  and removes the old keys (the previous file is kept as `config.yaml.bak`).
- **Retired in 1.5.0:** a `path:` section and each tenant's `workload_links`, from the workload Path view: still
  accepted so an older file loads, ignored, safe to delete.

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
  and an app's permissions outside Azure name who was looked up). A request without the console's key is listed as *refused*.
- **Requests sent:** first the answer, "✓ Only reads left this machine today" (or what didn't), then every request the
  console sent, one block per service with its address and total, by method and path (names and IDs as `{…}`) and how
  each was answered. Each POST says which read it is: services take a few reads only as POST (Resource Graph, Log
  Analytics and Cost Management queries, the AKS user credential, New Relic's GraphQL, the ServiceNow sign-in token).
  Anything else is stopped before it's sent and counted as *refused*. *No answer* means a timeout or a dropped connection.

The log is kept while the console runs with `serve`: one file per kind and day in `logs.dir`, readable only by you,
deleted after `logs.keep_days` (30).
