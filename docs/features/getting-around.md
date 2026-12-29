# Getting around

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

## The Scope bar

The bar under the tabs says **what every page looks at**. Each control is labelled; read it left to right:

- **Using ▾:** a saved scope, which sets everything to its right in one pick ("None picked (8 saved)" until you pick
  one, "None saved yet" before your first). After you change anything it says "Prod (changed)" and offers **Update "Prod"** (save the bar over it) and
  **Revert**. A ServiceNow or monitoring connection in use that the saved scope doesn't hold isn't a change: it
  says "Prod (+ New Relic)". Alert rules use only what the saved scope holds, so **Update** it to have them watch that connection.
- **Subscriptions ▾:** a searchable checklist with **All** and **Clear**.
- **Tags (+ filter by tag):** narrow resource groups by any tag (keys and values are discovered from your resource groups).
  Filters stack; remove one with ×. While one is on, the bar says how many groups it hides ("12 hidden by tag"), and
  **Clear filters** drops every tag filter and resource group pick at once (Apply to use it).
- **Resource groups ▾:** every group (after tag filters) is in until you untick some; the panel says how many are in.
  **All** puts every group back; **Clear** unticks them all, so you can tick just the ones to look at (with a search
  typed, **Clear shown** unticks only the groups it shows). While no group is ticked, **Apply** waits for one.
  Type in its search box and **Only these N** keeps just the groups it shows.
- **ServiceNow ▾, New Relic ▾** (after the divider): which connection the ServiceNow and tool tabs, the Triage cards
  and a resource's tabs use (when connected; remembered per tenant).

**Changes wait for Apply.** Ticking things changes nothing on the page yet: the bar shows
**Not applied yet: subscriptions +2, tag filters · Apply · Discard**. **Apply** reloads every tab once;
**Discard** puts the bar back. Picking a saved scope applies straight away. On the right, the bar shows the scope
in use ("In use: 2 subscriptions · 14 resource groups").

**Azure Service Health** sits under the bar on every page when Azure has an active service issue or planned
maintenance for the subscriptions in scope: one folded line ("2 service issues, 1 planned maintenance"), each event
with its services and regions when opened. It is Azure's, not about the resource you're on. It is read when the scope
is applied and every 15 minutes while the page is open; **✕** closes it until Azure posts an event it hasn't shown.

**Big scope** sits there too when the scope in use has more than 30 subscriptions or 5,000 resources ("Big scope:
120 subscriptions · 30,000 resources"): Triage lists up to 100 on each card, worst first, costs not saved yet wait for you to
press **Read costs** (on Summary's Cost card and Cost → Spend), secrets take longer the first time, and picking fewer
subscriptions shows only what's yours. Nothing is cut. The resources
are counted once each time a scope is applied; **✕** closes it until the scope changes. Both sizes are in Settings →
General → Triage.

**Another account or tenant:** the page follows your Azure CLI. Run `az login` (or `az login --tenant …`) in any
terminal; the open page notices within a couple of minutes and offers **Switch to it**. The Tenant menu lists every
tenant the CLI is signed in to, whichever account, with the account's name beside another account's tenants. A tenant picked in the
Tenant menu, or opened from a link with `?tenant=`, stays put instead.

## The tabs

**Triage · Summary · Investigate · Readiness · Security · Cost · Browse · Sweeps ▾** (Secrets & certificates, Network) **· Tools ▾** (ServiceNow and each
monitoring tool, when connected) **· Watchlist · Access**, and **Settings** on the right; your account menu (your name, top right) holds **Refresh access**, **Switch account or tenant**, **Sign out**, the ☀ ◐ ☾ theme switch (light, system, the default, or dark) and the **Layout** switch (**Classic**: the whole page scrolls; **Panes**: the bars stay put and each part of the window scrolls once, nothing scrolling inside it, like the Azure portal; windows 700 px wide or less stay classic). **About**, its own button next to your name (just the ⓘ on a narrow window), says what the console is, its version, its PyPI numbers (latest release and downloads from pypistats.org without mirrors, read when it opens and kept 6 hours), where your files are, and that it is an independent project, not affiliated with or endorsed by Microsoft. A menu shows which of its
pages is open ("Tools: New Relic"); Sweeps carries the Secrets badge, and Access shows how many PIM roles are
active. Which views lead the band depends on your persona (below); the rest are under **More ▾**. On a resource,
a tab that found something wrong now carries a red or yellow count (Details, Network, Timeline, Diagnostics, open
items), and its Overview lists them under *Needs attention* ([resource.md](resource.md#overview)).

## Personas: View as

**View as** (top right) lays the console out for how you work. It never changes what you can read: your Azure roles
decide that, and every view stays one click away under **More ▾**. The first run asks which fits; change it any time.
To open with the same persona at every start, set **Settings → General → Persona → Open as** (`persona` in the
config file); empty keeps the first-run question and then this browser's last pick, and **View as** still switches it for
the session.

The page a persona opens on is its first tab.

| Persona | Opens on | In the menu | Triage cards first | A resource opens on |
|---|---|---|---|---|
| **Manager / lead** | Summary | Summary, Triage, Readiness, Security, Cost | alerts, Service Health, failed deployments, exposure | Overview, then Cost |
| **SRE / on-call** | Triage | Triage, Investigate, Browse, Tools, Watchlist | alerts, App Insights failing now, Service Health, failed deployments, AKS | Overview, Timeline, Application Insights |
| **DevOps / platform** | Triage | Triage, Investigate, Readiness, Cost, Browse, Secrets, Network | failed deployments, autoscale, subnets, AKS | Overview, Details, Scaling, Diagnostics |
| **Security** | Security | Security, Triage, Browse, Secrets, Access | exposure, private endpoints, failed deployments | Security, Vulnerabilities, Details |
| **Everything** | Triage | every view | Triage's own order | Overview |

Manager shows summaries: Triage's *Show all* lists each card's first three items (**Show all N** for the rest) and queries are
folded away. A team can change a built-in persona or add its own in the config file (`personas:`, see
[The settings file](settings.md#only-in-the-file)); the console checks the names and says what's wrong.

## Search

The box at the top searches **every** subscription you can read, by name, for resources and resource groups, so it
finds what an incident or a colleague names even outside the scope. Type part of a name, pick a result (arrow keys
and Enter work), and it opens. The exact name comes first, then what's **in the scope in use**, then names starting
with what you typed; each result says *in scope* or *outside scope*. Tick **only in
scope** to search just the scope (remembered in this browser). Still one Resource Graph query.

## Links, Back and Forward

**Every page has an address**, and the address bar shows it: `#/triage`, `#/cost`, a view's sub-tab
(`#/triage?part=alerts`, `#/security?part=audit`, `#/cost?part=waste`, `#/access?part=needs`);
`#/resource?id=<resource-id>&tab=nodes&pool=web` (a resource, its tab and the tab's own page, a workload's page with
its view); `#/group?rg=<subscription-id>/<resource-group>` (a group's check); `#/resource-group?rg=…` and
`#/subscription?id=…` (their pages in Browse); `#/investigate?app=…` with the step you're on (the operation, the
request, the pod). Bookmark it or reload, and the same page opens again; a resource or group is checked again first.
Anyone running the console with access to the resource can open the same link (their browser uses its own
console's key). The older `?id=`, `?rg=` and `?view=` links still open.

**Back and Forward go page by page**, through views, resources, tabs and their pages and Investigate's steps.
Opening a resource from any view (Triage, Summary, Cost, Security, Secrets, Readiness, the Watchlist, ServiceNow, the
alert history, a search result) works the same way: a check from the last 5 minutes is reused, the breadcrumb at the top of the resource's page
starts with **← Back to <the view>**, and Back returns to that view with the row you opened outlined (the one you
clicked, when several rows open the same resource, as Readiness's findings for one cluster do). Settings opened from a
rule's *change* link says **← Back to …** too, and Back outlines the link you followed.

---

## Other Azure clouds

The console uses the cloud the Azure CLI is set to: `az cloud set --name AzureUSGovernment` (or `AzureChinaCloud`),
`az login`, then start the console. Azure Resource Manager, Microsoft Graph and every portal link follow it
(`portal.azure.us`, say). Triage's card *Azure service status* leaves out the public Azure status page there, since it
covers the public cloud only; your subscriptions' Service Health still shows. Other clouds are built from Microsoft's
published endpoints and haven't been tried on a real tenant: [open an issue](https://github.com/RafaelSonego/azure-health-console/issues)
if something doesn't work. Azure Stack Hub and other private clouds aren't supported.
