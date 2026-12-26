# Triage

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

A few seconds, across every subscription in scope. Each card lists the affected resources, worst first.

Above the cards, one chip per card in the same order, with its colour and count (red, yellow, green; grey when not
checked), the same colour as that card's left edge, and its title bar when red or yellow: click one to go to its card, outlined for a moment. Cards that load later (App Insights, ServiceNow, a
monitoring tool) join the row when they arrive. In Panes the row stays pinned under the header while you scroll.

Every row reads the same in every card: severity and name (↗ opens it in the portal, or in the tool it came from), where
it is, what's wrong, then one line of actions: **Open**, **Run Azure's diagnostics** and **+ Watch** (each where it
applies). **Open** is the only way to the resource's page: it opens on Overview, at the top. **← Back to Triage** returns
with the row outlined. A card shows its worst 5 rows (3 for a summary-level persona); **Show all N**
under it opens the rest in place, and the page scrolls, never a box inside the card. A resource with several fired
alerts says how many, the worst severity and the latest time; **Show N alert names** lists them.

**Refresh** reloads it in place. **Auto-refresh** (in the header; the default is in Settings → General → Triage) does
the same every 1 to 15 minutes while Triage is open and the browser tab is visible, never on top of a load still
running. After a refresh of the same scope, anything not listed the time before has a **new** mark, and a card whose
worst status went up is outlined as **worse**. The page compares its own two results, so the marks cost nothing; each
refresh costs what pressing Refresh does.

| Card | Shows |
|---|---|
| Fired alerts | Sev0–2 alerts still fired, grouped by resource |
| Azure service status | Azure-wide outages from the public status feed (`azure.status.microsoft`), then your subscriptions' Service Health grouped by title: incidents, planned maintenance, security advisories, incidents resolved in the last 24 h, and one line counting the health advisories (retirements, action required). ↗ opens Service Health in the portal or the status post. An alert rule's *new Service Health event* counts active outages, incidents and maintenance only. A line under the description says what the public feed showed and when; **Azure status ↗** and **Microsoft 365 service health ↗** under the card opens the admin center (not read by the console) |
| Failed deployments | resources whose provisioning failed or was cancelled, and container apps whose newest revision failed to deploy: red when no revision is ready to serve, yellow while an older one still serves (*latest revision api--v8 failed to deploy: …; api--v7 still serves its traffic*), as on the app's Details. One still deploying isn't listed |
| Site certificates expiring | App Service sites and slots whose own domains serve a certificate that expired or expires within 30 days (red within 7), as on the app's Details: one row a site (*2 domains with a certificate expired or expiring*), one line a domain. A managed certificate, which renews by itself, only once it expired; certificates no site serves aren't listed (Sweeps → Secrets & certificates lists every one) |
| Logs being dropped | Log Analytics workspaces whose data isn't all taken in now, by Azure's own status: red once the daily cap is reached (with when it resets), ingestion is off or the subscription is suspended; yellow close to the cap. Alerts on those logs miss what's dropped |
| AKS clusters | stopped, failed, node pools at their maximum, or a pool whose machines Resource Health calls **Unavailable** (critical) or **Degraded** (warning) now, its scale set read in one more query (*node pool gpu: its machines are unavailable since 12:21 PM*). The cluster's own record can say Running while a pool has no machine up. **Check pods and detectors** asks every cluster for its pods that aren't ready, by the same rule as the cluster's page (from the Kubernetes API; when it can't be reached, a private cluster off VPN, the cluster is **Unknown** with the reason, and Azure's counts of failed and pending pods still flag those), the workloads with pods at their CPU or memory limit (critical) or with a pod far busier than the rest that their HPA won't act on (warning), as the cluster's Overview names them, and Azure's own events about its node machines (a failing server, a move Azure has dated), optionally with Azure's detectors. Until it runs, the card is grey (not green) and says to run it, and the line above the cards says pods weren't checked; then the card takes the colour of what it found, and its count (and its chip's) is the clusters it flags, each once, from their settings or their pods. Refresh keeps the last check with its time: problems it found still count, but an older "no problem" turns the card grey again. With `triage.aks_pod_check` on, Triage runs the check itself on opening, Refresh and auto-refresh |
| Autoscale near max | resources at 80% or more of their autoscale maximum; a setting whose minimum is its maximum is a fixed size and left out |
| Private endpoints | connections pending, rejected or disconnected |
| Subnets running low | 80% (yellow) or 90% (red) of usable IPs in use; details under Sweeps → Network |
| Public network access | resources open to all networks, as warnings, the colour Security and Summary give them (ports that count: *Ports that are a warning when open to the internet*, `security.risky_ports`); the full list, with what's restricted and who created or changed each, under Security → Exposure & configuration |
| App Insights: failing now | components with failed requests (5 or more) or exceptions (10 or more) in the last hour, whatever last week did, with the same hour last week beside them; red when 20%+ failed or worse than last week ([how it decides](settings.md#thresholds-app-insights-failing-now)) |
| AI model retirements | every Azure OpenAI and AI Services account in scope (up to 300), after the other cards: an account with a deployment Azure turned off when its model retired, or whose last change failed (red: calls fail now), or retiring within *AI model retirement turns yellow* (60 days, Settings → Thresholds → Vulnerabilities; red within 7) that nothing will move to a newer version: set not to, or provisioned or batch, which Azure never upgrades. The row says how many and the first date (*1 deployment failing now, 2 deployments retiring by 2027-01-09*), then one line per deployment with its calls in the last 24 hours, so one nothing calls stands apart from one an app depends on. The same rules and words as the account's Details. Gone when the scope has no such account |
| ServiceNow, New Relic | open incidents (P1–P2 critical, the rest warning), changes (recent, in progress and scheduled), and what the tool is alerting on, when connected |

**Run Azure's diagnostics** (in the row's actions) on the **Fired alerts** card, a monitoring tool's
card (its alerting entities) and the **ServiceNow: open incidents** card runs Azure's
"Diagnose and solve problems" checks for that one resource and shows, under the row and headed with the resource's name, what happened in the last 24 hours with its time, newest first, then critical
findings that have no time, and how many warnings have no time. It runs only when you click it (up to a minute; never on
opening, Refresh or auto-refresh). **Open its Diagnostics tab ›** under the result opens the resource on that tab at
once, with the same answers and **← Back to Triage**; Back returns to Triage with the row outlined and the result
still under it (until the page is reloaded). A type
without detectors says so in one line, and the action is then hidden on every resource of that type until the console
is reloaded (a refused or failed read isn't remembered). An entity or incident that names several resources exactly
(the green chips: an Azure ID in the record or its tags, as New Relic tags an application with the apps it reports
from) gets one action, **Run Azure's diagnostics on… (N) ▾**, that asks which one, up to 3, then "+N more"; with no exact
match, the first resource matched by name. Never a resource group or subscription.

A resource a card lists that changed lately (`triage.changes_hours`, people and pipelines, not Azure itself) says so
under it: **↻ Changed 2× (Update) in the last 1 h, latest by …**. There's no list of every change: those are on
each resource's Timeline.

Narrow it to a team with the Scope bar, e.g. **+ tag filter** → `costcenter` → the team's value.
