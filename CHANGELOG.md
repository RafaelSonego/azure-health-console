# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.3.0] - 2026-12-28

### Added

- **What happened, against another time (AKS)**: a workload's *What happened* now compares the hours shown with the same
  hours a week or a day earlier, the hours just before, or a time you pick. One table has both: requests a minute per
  pod, failures, response time, pods, CPU, memory, restarts and OOM kills, with what moved most said first. The charts
  draw the other time's average, and mark the last rollout.
- **Requests a minute, pod by pod (AKS)**: a new chart above CPU and memory, with the busiest pod and when.
- **What the HPA did (AKS)**: how long it was at its maximum, how long it asked for more pods than were running, and when
  its minimum or maximum was changed. From the monitoring tool: Kubernetes and Container Insights don't keep it.
- **What changed, a new page under Workloads (AKS)**: every workload in the cluster between two times, what moved first:
  pods killed for memory, restarts (how many of its pods, and between which times), pods, CPU, memory, and workloads
  that are new or gone. A workload's name opens *What happened* over the same hours.
- A workload's export has the comparison and the HPA's changes too.
- **Where the numbers came from (AKS)**: *What happened*, *What changed*, *Memory & history* and *Memory & scaling* start with their source
  (Container Insights, App Insights or your monitoring tool), a link that opens it, and the queries sent, to copy.

### Changed

- **The page the console opens on is the first tab**: Triage now comes before Summary. With *View as* → Manager, Summary is
  still first, and with Security, Security is.
- **Triage opens on a dashboard**: one tile per check that needs attention, red first, with how many resources, the worst one and
  why. Click a tile and its list opens under it, the other tiles still there; **Show all** has every card on one page as before. Checks that found nothing wrong are one row, and
  the AKS tile has **Check pods now**. Back and a bookmark return to the check you had open.
- **Triage's cards link to the full list**: when a tab has the same list (Security, Network, ServiceNow, your monitoring tool), the card shows
  its worst five and *See the full list in Security ›* opens that tab, with a way back. The other cards list up to 100, worst first.
  Every card now says how many there really are (240, not 100+).
- **Network names every subnet running low** in a VNet, not only its three fullest.
- **Workloads shows the answer sooner (AKS)**: the toolbar is one row, with *Expand all*, *Collapse all* and the exports
  under **More**; the *Showing* line is shorter, and a page with one section no longer repeats its name as a button.
- **Go to workload is a dropdown (AKS)**: pick a namespace, then click the box to list its workloads. Typing still finds any.
- **The Workloads tab's count matches What's wrong now (AKS)**: both count workloads. Overview counts the ones it can see
  without the full read; once Workloads has been read, the tab and Overview show the full number.
- **One list on a cluster's Overview (AKS)**: *The cluster now* is gone; everything it found is in *Needs attention*, each problem
  once, red first, then nodes, pods and capacity. One line above the list says what's fine, and problems that are over are
  told in plain text under it. On every resource, red now comes first in *Needs attention*,
  which has the full width; *Your access here*, *Security* and *Open elsewhere* are at the end of the page.
- **All workloads has one colour a row (AKS)**: broken workloads come first, with *What's wrong now* in words. *Ready* turns
  red when pods are short, and advice about the setup is a plain number, so it no longer looks like an incident. The
  export has the same columns.
- **Yellow only when something needs attention (AKS)**: a node pool with most of its room reserved is yellow only when it can't
  grow, and its page says why. No longer yellow: nodes Azure had a problem with that are healthy again
  (you're still told, with when) or already replaced, completed pods, stopped pools, CPU reserved and
  unused, CPU above what's reserved, and a few restarts in 7 days (under *Restarts turn yellow from*).
- **Another workload opens on Overview (AKS)**, not on the tab you had open for the last one. *Open where I left off* in
  Settings keeps the tab.
- **"Azure's view of the cluster" is gone from a cluster's Overview (AKS)**: everything it checked is already in *Needs attention*,
  *Details* and *Diagnostics*. Triage's AKS card still checks every cluster at once.
- **Problems first on every resource**: on Details and Network, the sections and rows with something red come first, then yellow, then
  the rest in their usual order. Workloads › Capacity starts with the problems across the cluster (AKS).
- **The Nodes tab starts with the nodes to look at (AKS)**, above Azure's events and the pools. A pool now says in red or
  yellow how many of its nodes need a look, such as one Azure will move; before, it only counted nodes not ready.
  A node's label is the worst of everything on its row, no longer *Healthy* beside a problem.
- **A pod's containers in plain words (AKS)**: *Request and limit* says "64 MiB reserved, 128 MiB at most" and "no limit" instead of
  "64 MiB / –", here and on the workload's *Overview*. A crash loop and a recent kill for memory are red, as in *What's wrong now*, and
  the last exit says "Killed for memory" with the container's limit.
- **The Nodes tab has a count (AKS)**: the nodes to look at, so Overview no longer names a node problem while the tab shows none.
- **Cost is quiet about pennies**: a real cost under half a cent says *less than 0.01* instead of 0.00, amounts under 1.00 get
  no percentage, and a change is yellow or green only when it's at least 1.00.
- **Small windows**: the account button, Settings and the connection pickers stay on their rows on a 1024-pixel-wide window.

### Fixed

- **A Triage card with exactly 100 items said 100+**, and one cut at 100 didn't always keep the worst.
- **Triage showed a check it couldn't read as green**: when Azure, ServiceNow or a monitoring tool refused, the card looked like one
  that found nothing. It's now grey, says why, and Triage doesn't say all clear.
- **Summary's line under the chips** ran a list of costs together with dashes; it now reads as a sentence.
- **The Nodes tab's list of nodes to look at** had a yellow edge when a node in it was critical (AKS).
- **This month could look cheaper than last month when it wasn't**: today's half-billed day was compared with a whole day of
  last month. Cost, Summary and a subscription's or group's Cost card now compare only fully billed days, and say which
  ("vs Nov 1–27"). The export has both sides. *Where this month is heading* uses the same full days, so it no longer reads low.
- **Pages opened scrolled down, or with their title hidden**, so you had to scroll up to see where you were. In the Panes layout
  this was a node's or pool's page, any tab clicked while scrolled down the last one, the shortcuts at the top of *Details* and *Network*,
  and some of Summary's chips. In both layouts, a workload opened from a node or from a row naming pods jumped far down its list (AKS):
  it now opens at its top, those pods first and marked *✓ followed*. Back to a node opens its list of pods again, at the one you left.
- **Upgrading right after a release (pipx, pip):** `azure-health-console upgrade`, the install line and the README's
  commands could stop with "conflicting dependencies" for a few minutes, because pip kept an older list of the versions
  on PyPI. They now always read the current one. Upgrading *to* 2.3.0 still runs the old command: if it stops there,
  run `PIP_NO_CACHE_DIR=1 azure-health-console upgrade`, or wait 10 minutes.
- **Pods killed for memory, from New Relic (AKS)**: most kills were missed, because a killed pod has usually restarted by the
  time New Relic looks. They're now counted from why each container last ended: in *What happened*, *What changed*, *Memory &
  history* and *Memory & scaling*. Two kills in the same step count as two.
- **A running pod's YAML (AKS)**: picking a pod under *YAML & changes* did nothing. The first pod's YAML now opens, and
  picking another shows it.
- **Capacity planning, max unavailable (AKS)**: a percentage was rounded up; Kubernetes rounds it down. 25% of 25 pods is 6
  down at once, not 7.
- **A saved scope kept saying "(changed)" and Revert did nothing** when a connection was in use that the scope doesn't hold.
  It now says "Prod (+ New Relic)" and offers only **Update**; "(changed)" is only for what **Revert** puts back.
- **The README's *Remove everything* left the console's logs behind.** It now deletes them too.
- **Sign out looked like it did nothing:** the account was signed out of the Azure CLI, but the page kept showing its data
  until you reloaded it. It now reloads by itself, to the sign-in screen or the account that's left.

## [2.2.0] - 2026-12-26

### Added

- **Each pod's CPU and memory (AKS Workloads)**: the Pods list and a workload's own pods show what each pod uses now,
  with its share of its request and of its limit. An HPA scales on the average, so one pod in trouble can hide among
  healthy ones: sort by either column to find it. A workload's export has them too.
- **A pod its HPA won't help is named (AKS)**: when a pod is far over the HPA's target while the average is under it,
  no pod is added. What's wrong now, the workload's page and the cluster's Overview say so in yellow, with the pod's
  name. The Workloads tab now carries a count of what Overview found wrong there.
- **Pods at their limit, and why the HPA doesn't react (AKS)**: the red *near its limit* finding now names the pods and
  says why none is added: no HPA, an HPA that scales on another metric, one at its maximum, or an average under its
  target. Overview shows it too, first in Needs attention.
- **What happened, a new tab on a workload (AKS)**: 1 to 24 hours, up to now or ending when you pick. Each pod's CPU and
  memory against the average, the limit and the HPA's target, with restarts, OOM kills and pods running; then the pods
  side by side with the requests each served, how many failed and how slow they were, and how busy its node is. From
  Container Insights and Application Insights, else the monitoring tool. The workload's export has it too.
- **The same check across clusters (Triage)**: *Check pods and detectors* also lists the workloads with pods at their
  limit, or with a busy pod their HPA won't help.

### Fixed

- **Capacity planning (AKS):** *Why, and how to fix it* looked like it did nothing when several APIs were listed: its
  answer opened below the last card, out of view. The page now goes to it, and names the API while it reads. *Try it*
  no longer lands under the pinned tabs.

## [2.1.0] - 2026-12-24

### Added

- **Capacity planning, a new tab for AKS clusters**, with three paths. **Fix an API that's struggling**: why an API
  sits at its HPA maximum or runs short, in its own numbers (busy hour from Container Insights or the monitoring
  tool), and each fix (reserve what it uses, allow more pods, aim higher, scale on CPU) worked out to pods, new nodes
  and list price, one marked suggested, with the math shown. **Plan a new API**: start blank, from a running API's
  real use, or from a pasted Deployment (YAML or JSON). **Check a change**: a running API's values against yours.
  Every check says whether the pods fit, how many new nodes they need and whether the autoscaler can add them, what
  else runs out, suggestions on the values (requests, limits, replicas, HPA target, pod size, rollout) to apply in one
  click, and the YAML to copy. Below them, the room on each node pool and a pool tried on another VM size. Nothing is
  applied.
- **Azure Government and Azure China.** The console follows `az cloud set`: Resource Manager, Microsoft Graph and
  every portal link use that cloud's own addresses.
- **A Permissions guide** (`docs/features/permissions.md`): what each feature needs, what the console never reads,
  and what Reader can't show with the role it would take. **CONTRIBUTING.md** and issue forms for bug reports and
  ideas.
- **Secrets says who can rotate an app's secret, and lists single sign-on certificates.** An app registration that
  needs action names its owners (or says nobody, or only disabled accounts); *you own* and *all in the tenant* add the
  enterprise apps signing people in with SAML and the certificate they sign with now.
- **A resource's identities show their permissions outside Azure.** What they may do through Microsoft Graph and other
  APIs, application or delegated; a tenant-wide one that changes data is yellow. **Who can act on it** names a group's
  owners and where an app signs in from without a secret. An app registration with no Azure role, opened from Secrets'
  **Its roles**, shows its permissions outside Azure on that page instead of only "no role".
- **Who can act on it filters by Kind and Widest access** besides Role, each with its count, and shows the first 10
  (widest first) with *show 25 more* / *show all*; a holder with many roles shows three and *+N more roles*. A
  resource group with a hundred holders is no longer one long scroll.
- **Details for Stream Analytics jobs and AI Search services.** A job failed, degraded or stopped, its errors,
  backlog, lag and streaming units, its inputs and outputs by name, and why it failed from its log; a search service's
  status, throttled queries, replicas against Azure's SLA and shared private links nobody approved.
- **An App Configuration store's Details say who was refused and who reads it.** Requests Azure refused for the
  store's limit, every answer in words, the quota used; everyone whose role can read its settings (custom roles too)
  and how requests signed in; who asked and from where, from its request log.
- **An Automation account's Details say what stopped running.** A runbook still failing (its latest job, or one in
  the last 24 hours), one never published that a schedule or webhook starts, schedules that ended or are off, webhooks
  still in use that expire soon or already have, and hybrid workers that stopped checking in.
- **Details for smart detector alert rules and alert processing rules:** a *Failure Anomalies* rule watching a
  deleted component (Azure keeps the rule, which can't fire), who hears and what it raised in 30 days; a processing
  rule's scope, matching alerts and schedule in words, the action groups it adds, and what it mutes (red when it
  mutes everything with no end). These and activity log alerts and autoscale settings now show their type in words.
- **Dependencies follow Backup and Site Recovery:** a vault and the VMs it backs up or replicates, a VM's replica
  disks, and a replica disk's machine and vault, from the records those services keep.
- **An elastic pool's Details say which database fills it.** Each limit against the last hour and 24 hours, each
  database's share of the pool (so a pool at its limit names who is using it), a database held at its own cap, and
  every database in it.
- **An Azure Managed Redis cache's Details say whether it's overloaded or at risk.** Server load, memory and the
  busiest node, evictions, a replica link down or geo-replication unhealthy, and each database's eviction policy,
  persistence and access in words.
- **A virtual machine's Details say what's wrong with it.** Its power in words, a failed last change, a VM agent
  that stopped answering, its own health report, extensions that failed (a script's message is never shown), each
  disk against its IOPS and bandwidth limits, its backup and Site Recovery copy, missing security updates and a
  pending restart, and how it's set up.
- **A managed disk's Details say whether it's exposed or idle.** An open export link is red, unless the disk is Site Recovery's
  replica (it keeps the link open to copy into it); a disk attached to
  nothing says for how long and what it costs; an attached disk's use against its limits, its snapshots and how
  it's set up.
- **A Recovery Services vault's Details say which backups fail.** Each protected item's last backup (failed is red
  with Azure's reason, too old for its policy yellow), backup jobs that failed in the last day, Site Recovery's
  replicated machines as Azure rates them with their errors, alerts still firing with what to do, and soft delete,
  immutability and redundancy in words.
- **A Logic App's Details say which runs fail and why.** Failed runs with the action that failed and its error, the
  API connections it uses (one that can't sign in is red while the workflow is on) and how it starts; an API
  connection says why it can't sign in and which workflows use it; a Standard Logic App adds its workflows' runs.
- **A private endpoint's Details say whether it works.** Its connection (pending, refused, disconnected, or reaching
  a resource that no longer exists), its addresses and its DNS zone records.
- **A managed identity's Details say what uses it.** The resources that attach it, its federated credentials in
  words (an AKS service account, an Azure DevOps service connection, a GitHub repo) and, when nothing uses it, that
  it may be left over.

- **A Databricks workspace's Details say which jobs keep failing.** From its logs: each job task whose last run
  failed, with how the job starts (a schedule, a file arriving, or another service such as Data Factory) and
  Databricks' error; cluster creates and starts refused (a start while already starting isn't counted as a
  failure); sign-ins refused and Unity Catalog permission denied. A workspace whose last change failed is red. Its
  network (VNet, subnets, no public IP), Unity Catalog access connector and encryption in words.
- **A container registry's Details say what fails and what pulls from it.** Failed pulls and pushes over 24 hours
  (red when none worked in the last hour), storage against what the SKU includes and its limit, every region it's
  replicated to (its home first; one that failed or is still syncing coloured), task runs that failed with Azure's error, and the web apps, container apps and AKS clusters
  that pull from it with how each signs in (an app using the admin password while the admin user is off is red). The
  admin user and anonymous pull on are yellow, as how it's set up.
- **A Data Factory's Details say which activity failed and why.** Each failed pipeline and the activity inside it with
  whose side Azure says it is, the error from the factory's activity log, self-hosted integration runtimes with no node
  online (red), managed private endpoints refused, removed or waiting for approval, stopped triggers, and its entities
  and size against Azure's limits. Linked services aren't read.
- **An Azure OpenAI or AI Services account's Details say which deployments retired or are about to, and who was
  throttled.** A deployment Azure disabled when its model retired (calls fail) in red; a model version retiring within
  60 days for its deployment type in yellow (red within 7; a setting) when it won't upgrade by itself, provisioned and
  batch deployments included whatever their setting (Azure never upgrades those), each with its calls in 24 h; every deployment's model,
  capacity, retirement date, upgrade setting and content filter. Throttling per deployment, tokens a minute against each
  deployment's limit, provisioned use, 5xx; from its request logs, who was throttled, refused or failed and on which
  deployment; and whether key access is on. Any other AI service (Language, Translator, Document Intelligence…) says
  what it is, so an account named "openai" that isn't one no longer looks broken.
- **Triage has two more cards and sees failed container app revisions.** *Site certificates expiring*: App Service
  sites whose own domains serve a certificate that expired or expires within 30 days, one line a domain.
  *Logs being dropped*: Log Analytics workspaces at or near their daily cap, or with ingestion off. *Failed
  deployments* now lists a container app whose newest revision failed to deploy, though the app itself says
  Succeeded. Each judged as on the resource's Details, one query across the scope.
- **Triage has an AI model retirements card.** Every Azure OpenAI and AI Services account in scope, read after the
  other cards: deployments Azure turned off when their model retired (red), and those retiring within 60 days that
  nothing will move to a newer version, one line each with its calls in the last 24 hours.
- **A container app's Details say what serves its traffic and why it restarted.** A latest revision that failed to
  deploy with Azure's error, revisions that failed or have no replica running, containers not ready (*CrashLoopBackOff*)
  with their restarts; 5xx by the shared thresholds, restarts in the last hour, CPU and memory against each
  container's limits; from its environment's system logs, what happened in words with the exit code (*killed for using
  all its memory*) and whose side it is; and how it's set up (ingress, probes, sizes, registry sign-in). Never
  environment variables or secrets.
- **A Container Apps environment's Details:** a failed change or upgrade, where its logs go, workload profiles at their
  maximum, certificates by expiry (Azure's managed ones only when they couldn't be issued), and which apps and jobs
  restarted or failed and why.
- **A Container Apps job's Details:** its runs over 24 hours, red while the latest failed (with the reason and exit
  code in words), its schedule in words, and why runs failed from the system logs.
- **A Front Door profile's Details say which origin failed and why.** Its 5xx coloured by the Application Gateway
  thresholds, with the origins failing now first and the endpoints failing most; from its access log, each route and
  domain with the origin it went to, the status, why it failed in words (a timeout names the profile's own limit) and
  whose side that is. Plus what its WAF did, yellow only when blocks rise sharply, with the rules acting most and what
  they look for; and its certificates: a managed one red once expired while still serving a domain, yellow when a
  domain that isn't validated stops its renewal, your own by expiry, and one pinned to a Key Vault version.
- **An API Management service's Details say which backend failed and why.** Its 5xx split into those its backends
  answered and those the gateway made itself, coloured by the Application Gateway thresholds, with Azure's reasons in
  words, each with whose side it's on (the caller's, the backend's or the service's own policy), and the APIs failing
  most; from its gateway logs, each failing API and operation with the backend it went to, both answers and the policy
  step that failed. Identical backends (the same title and address under other names) are one row with their names. Plus capacity per region (yellow from 80%, red from 95%), whether it
  reaches what it depends on in a virtual network, a failed or stv1 service, suspended and soon-expiring
  subscriptions, custom domains' certificates, and the expired certificates a backend still presents (yellow; the ones
  no backend uses listed without colour).
- **A SQL database's Details say which limit it's hitting, and why connections fail.** Each limit (DTU or CPU, data
  reads, log writes, workers, sessions, storage) at its peak in the last hour and over 24 hours, yellow from 80% and
  red from 95% while it lasts; failed connections split into Azure's side and the client's (a wrong password, a
  missing database), blocked by the firewall, deadlocks; from its logs, each deadlock's two apps and locks, blocking,
  timeouts and errors by number (values hidden, only the ones that mean trouble coloured); Azure's index suggestions
  and what it tunes on its own; its tier in words, with a paused serverless database not shown as a problem.
- **A SQL server's Details list its databases, elastic pools and failover groups:** each database's tier, status and
  busiest hour (the busy and offline ones called out), each pool against its limits, each failover group's partner and
  state, and how people sign in (Entra admin, SQL logins, minimum TLS, firewall, auditing) in words.
- **A Cosmos DB account's Details say which containers are throttled and who it was.** Throttled (429) and failing
  requests by container over 24 hours, yellow only while still happening; from its request logs, who was throttled
  (app or person by name, or the key they used), from which app and address, and the RU charged; each container's
  throughput against its busiest partition, partition key and time to live; how far behind its other regions are;
  and the account in words (consistency, failover, backup, whether keys still work).
- **A storage account's Details say which service is failing and who was refused.** Requests per service (blob,
  file, queue, table) with the operations failing most, over 24 hours, yellow only while still happening; from the
  account's logs, who was refused or failed and Azure's reason in words (the firewall and the address, no data role,
  the account key turned off). Plus its containers (anonymous access, locks), file shares against their quota (yellow
  from 80%, red when full) and the messages waiting in its queues (yellow when they only grew all day).
- **An AKS cluster's Scaling tab says each pool's role** (the system pool runs Kubernetes' own pods, a user pool your
  workloads, Spot when Azure may take its nodes back) instead of repeating its range, and the cluster autoscaler row
  says how many pools it's on for, without an Info pill.
- **Details sections fold.** Click a heading to fold it; it stays folded on the next resource of that type unless it
  shows red or yellow there.
- **A Key Vault's Details say who was refused and why.** Requests refused, not found or throttled in the last hour
  turn yellow (and join Overview's Needs attention); sign-in challenges (401), which every client gets once, never
  do. When the vault keeps an audit log in a workspace, a table names each caller (a person, a managed identity or an
  app), the secret, key or certificate it asked for, and Azure's reason in words: blocked by the firewall (and from
  which address), public access off, no role or access policy, or the item doesn't exist. The vault's set-up is
  spelled out, and its access policies are listed with what they allow, marked ignored when the vault uses Azure RBAC.
- **An Event Hubs namespace's Details say whether events are flowing.** A hub written to for a day with nothing
  reading it turns yellow (and joins Overview's Needs attention), with when its events are deleted; so do throttling
  past 1% of requests and server errors. The busiest minute is set against the namespace's throughput units (or
  Premium's CPU), each hub lists its events in, read and throttled, when it was last read and its consumer groups,
  and a geo-disaster recovery alias names its partner.
- **Details for the monitoring set-up, coloured only on what Azure states.** An alert rule says whether it's on,
  its condition in words, what it watches (yellow when a target no longer exists: the rule can't fire) and who hears
  when it fires (yellow when nothing is sent: no action group, or a disabled or deleted one, and no alert processing
  rule adds one). An action group counts its receivers by kind, never who, and how many rules use it. An autoscale
  setting says when what it scales was deleted, an Application Insights component when its workspace was (or when
  it's classic), and a Log Analytics workspace when its daily cap is dropping data.
- **A function app's Details say whether its functions can run.** The Functions host inside the app has its own
  state, which Azure's *Running* doesn't show: in error it runs nothing, and the tab turns red with Azure's reason
  (Overview lists it too). Also the runtime and extension bundle versions (yellow below 4.x, out of support), what
  starts each function in words (HTTP and its key, a timer's schedule, the queue, topic, hub or blob path), Durable
  Functions counted in one line, and on any running app how many instances run now.
- **Details for load balancers, scale sets, Data Factory and Event Grid topics:** a Basic load balancer (retired),
  backends failing their health probe (red only when none passes), failed pipeline and trigger runs by name over the
  last day, and events dropped, dead-lettered or failing delivery, by subscription.
- **A refused private endpoint says why** on the Network tab: the service it reached no longer exists, or its
  owner's note.
- **An Application Gateway's Details, for an incident:** each backend pool's healthy hosts now (red when none is:
  502 Bad Gateway), the backend servers answering 5xx, the gateway's responses with its 5xx judged by share and by
  count (new settings under Thresholds → Application Gateway), what its WAF blocked, the rules behind it in words and
  where blocks came from, each listener certificate's expiry (Key Vault ones from the Secrets tab's kept list), and
  the TLS versions it accepts and clients use. All with Reader, from Azure Monitor.
- **A notice under the scope bar when the scope is big** (more than 30 subscriptions or 5,000 resources, both in
  Settings): how big it is, what that means (Triage lists the first 100 on each card; secrets take longer the first
  time) and how to see only yours. Nothing is cut.
- **Costs wait for Read costs on a scope over 30 subscriptions.** Azure throttles cost reads to about 24
  subscriptions a minute, so Summary's Cost card and Cost → Spend say how many aren't saved on your machine yet (or
  were saved more than a day ago) and up to about how long, and read them when you press **Read costs**. Costs saved
  in the last day, or readable in one query at a management group, still show at once, and what's read is saved, so
  next time is quick.
- **A Network tab on a resource's page,** for "we can't connect" during an incident: how traffic reaches it and
  leaves it on one page instead of a portal blade per piece. It shows on anything with a network path: what sits in a
  virtual network (VMs, scale sets, AKS, App Service, API Management, Container Apps, App Gateway, flexible database
  servers, SQL Managed Instance) gets its own network settings, its interfaces, the load balancer in front with each
  backend's health probe, its private endpoints with each name's IP next to the IP the private DNS zone answers, the
  subnets with how full they are, their NSG rules, routes and peerings, and its firewall rule by rule. Network
  resources (virtual networks, NSGs, route tables, private DNS zones, load balancers, public IPs, NAT gateways,
  Azure Firewall, VPN gateways, Traffic Manager) show what they do and everything they apply to. Then what changed on
  any of them, and copy-ready commands to check names and ports from your own machine, one block per address. Red
  marks what must agree and doesn't, or a part of the path that is down: a DNS record pointing at an old IP, a zone
  linked to no network, a full subnet, a peering that isn't connected, a backend failing its probe, AKS outbound that
  doesn't match the node subnet's routes, an app whose internet calls skip the firewall, a route to an address nothing
  holds, a NAT gateway out of SNAT ports, a VPN connection down, a Traffic Manager endpoint failing its check.
- **The Network tab on an App Service plan and a SQL database.** A plan shows its outbound: the addresses its apps
  share and the ones they can move to (both what partners allowlist), the subnets its apps integrate with, and each
  app with its outbound route and access, opening the app's own tab. A database (and any other child resource without
  network settings of its own) shows its server's network, saying so first.
- **The Network tab beyond subnets,** for what decides who gets through without sitting in a network. Log Analytics
  and Application Insights show whether data can be sent and queried from public networks and the private link scopes
  they're in (red when public access is off and there's no scope to come in through: nobody can query it, or apps'
  telemetry is refused); a private link scope shows its modes and what it covers. A Front Door profile shows its routes,
  origins with how many health probes each answered (red at 0%), custom domains with their validation (yellow when
  due for revalidation: the certificate isn't renewed until it passes), and the WAF on each domain. A WAF policy shows
  its mode (yellow in Detection: it blocks nothing), rules and what it protects. A Logic App shows who may call it and
  the addresses it calls out from; an application security group its members and the NSG rules naming it; a network
  security perimeter its resources (yellow while only learning) and access rules. A data collection endpoint lists
  the rules and machines sending through it, and is red when nothing can reach it (public access off, no private link
  scope), saying how many depend on it. A SQL VM shows its VM's tab, a data
  collection rule its endpoint's. NSG rules now name the security groups they use as source or destination.
- **A storage account's Details,** for an incident: requests in the last hour by result (red when Azure failed
  them, yellow when callers were throttled or refused, e.g. keys or the firewall) and availability at its lowest;
  how far behind the secondary region is (yellow past Azure's 15 minutes); whether deleted blobs, containers and
  file shares could be recovered (soft delete, versioning, point-in-time restore); and the lifecycle rules that
  delete or move data by themselves.
- **Overview lists what the tabs found.** Every red or yellow on a resource's Details and Network tabs now joins
  Overview's *Needs attention*, each opening its tab, and those tabs carry a red or yellow count; colours about how
  something is set up (no health check path, a WAF only detecting, NSG rules) stay on their tab. Overview no longer
  says "nothing needs attention" while a tab shows an error. The pill next to the resource's name takes them too,
  its tooltip saying which one.
- **A web app's runtime is judged on Details,** as on the Vulnerabilities tab: red past its end of life (Node 14),
  yellow near it, so it reaches Overview too.
- **A web or function app's Details,** for an incident: each custom domain with the certificate it serves and when
  it expires (managed certificates marked as renewing by themselves); the last three deployments with the one live
  now, yellow when the latest failed; and, with a health check path set, how many instances failed it in the last
  hour.
- **A Redis cache's Details,** for an incident: server load, memory and connected clients at their worst in the
  last hour (the busiest shard on a clustered cache), against the cache's own client limit; keys evicted and
  expired; each error Redis reported, in words (data loss, a failover); the eviction policy in words, yellow when
  it would refuse writes and memory is already high.
- **Where an App Service plan's apps really call the internet from,** on its Network tab: the apps grouped by the
  way out (the plan's own addresses, a firewall behind the subnet's route, a Virtual WAN hub's firewall, a NAT
  gateway, the NAT gateway behind that firewall) with the public addresses a partner allowlists, and each app's way
  out in the apps table. Yellow where a route a VPN or ExpressRoute gateway announces could change the answer, or the
  Virtual WAN hub can't be read. The plan's
  outbound addresses now say how many apps really use them, and the addresses it can move to say *not used now*
  when none does. Settings every app shares are said once, so the apps table shows only where they differ.
  Route-all is shown as *Outbound internet traffic*, on or off, the name the portal uses. An app's
  own Network tab says the same for it.
- **What these ports are,** after every NSG's rules: each port or range in them, named by your own *Port names*
  setting first, then by what an AKS cluster behind the NSG runs on it (its Services and pods), then by a table of
  about 230 well-known ports (Kubernetes, Istio, Azure, monitoring, databases). Unknown ports say so and where to
  name them. An inbound rule letting the internet reach a risky port is yellow, and so are sensitive ports (the
  kubelet, Envoy admin, the Docker API) that a rule lets in.
- **What runs on it, on a host's Overview:** an App Service plan lists its apps (an App Service Environment its plans
  and apps, a Container Apps environment its apps), each with Resource Health now; one with a problem joins Needs
  attention. A click opens it.
- **Scale rules on the Scaling tab:** each autoscale profile with when it applies and its range, and every rule in
  words (*average CPU over 10 min > 70: add 2 instances, then wait 5 min*). Also the scaling a resource does itself:
  a plan's automatic scaling and each app's own limits, the AKS cluster autoscaler's settings, serverless SQL,
  Event Hubs auto-inflate, container app replicas and their rules, Data Explorer's optimized autoscale. A plan, Event
  Hubs namespace or cluster near the maximum it scales to turns yellow, as an autoscale setting does.

### Changed

- **The project page's screenshots follow its theme.** Each one has a light and a dark version, so a dark page no
  longer shows light screenshots (or the one shown in the opposite theme on purpose); the graph is shown inside the
  console like the others, and the top screenshot is Summary instead of a second Triage.
- **Easier to read and to use without a mouse.** Text that fell just short of WCAG's 4.5:1 contrast (yellow and green
  labels, links on tinted headers, white text on dark-theme buttons) now meets it; the top bar is navigation that
  says which page is open; a folding section's heading is the control, so its buttons aren't nested inside another;
  in Browse, Tab reaches every group, type and resource, and Enter opens or folds it.
- **A resource's identities list each role with the type of what it's on** (resource group, subscription, Key Vault…)
  in its own column. A Details line's label keeps its width when another line's value is long.
- **Every Details table over 15 rows has a filter box** (it was only past 100 rows), and the docs now say a click
  on any header sorts.
- **Settings → Thresholds → Application Gateway is now "Server errors (5xx)"**: the same 5xx thresholds colour an
  Application Gateway's, an API Management service's, a Front Door profile's, a container app's and an Azure OpenAI
  account's server errors, and
  every Details note names the section the same way.
- **Who can act on it, on a resource, lists only roles given on that resource** (or on something inside it). Roles
  given on its resource group, subscription or management group, usually automation or Terraform, made the list
  long; they're now counted in one line that opens Security → Access audit, where every role is listed. A resource
  group's and a subscription's pages still list everything.
- **"Azure's detectors are still answering" sits on its own line above the resource's name**, not in the top-right
  corner beside the check's time.
- **Who can act on it lists people and groups too**, not only apps and managed identities: each with its kind (a
  guest from another organization says so), sign-in name and the roles it holds there, written out in the row.
- **Recommendations show a recommendation once** when a Well-Architected review also tracks it (Advisor keeps two
  copies), saying which review.
- **A Service Bus namespace's Delivery rules come in two tables**, queues and topic subscriptions, instead of one list
  with "Queue" or "Subscription" in front of every name.

### Fixed

- **‹ Group page (cost, access) opens for a group outside the scope.** It did nothing there, which hid that group's
  cost, your access and *Who can act on it*; the page now opens, marked *outside the current scope*.
- A long resource name in a Cost card's top list wraps left-aligned with its ↗ beside it, instead of a centred block
  with the ↗ on a line of its own.
- Browse's note about a resource outside the scope **closes with ×** and no longer stretches down the whole side
  panel, pushing the list of groups out of view.
- A managed identity that belongs to a function app or Logic App no longer says it belongs to a *Web App*: it says
  *App Service app*, since its ID can't tell which.
- **A plan or autoscale setting whose minimum equals its maximum is no longer red** for "3 of max 3": it's a fixed
  size, not a limit reached, so it no longer turns a dependency graph Critical or shows on Triage's *Autoscale near
  max*.
- **The Security card on a resource outside your scope says why** its "All resources in Security" link would
  show nothing (its subscription, resource group or tag filter) and offers **Add … to the scope**.
- **A Logic App scheduled by its parameters shows the schedule Azure worked out** ("every 1 day") under *How it
  starts*, not "every @parameters('Interval') @parameters('frequency')s".
- **A resource is no longer yellow for an Azure diagnostic tip with no time** (Health Check off, a connector to
  migrate) while Overview says nothing needs attention: the tip is still listed under Azure's diagnostics.
- **Browse's filter finds Standard Logic Apps by "logic app"**, not only by a name containing "logic", and a
  search for one kind of App Service (Logic, Function or Web App) is no longer cut short by hundreds of the others.
- **Opening a resource's Recommendations again soon after no longer fails** with "Something went wrong inside the
  console" when it has recommendations.
- **A deleted resource no longer says "No access".** Resource Graph keeps listing a deleted resource for a while
  (short-lived machines in particular), and opening one said you needed Reader. Overview, Details, Network and
  Scaling now say it no longer exists, and no longer suggest activating a role.
- **A detector Azure fails on is no longer shown as fine.** When Azure answers a detector with an error 500 or 503,
  Diagnostics shows it grey with Azure's answer instead of as information with nothing found.
- **Summary's budgets load several times faster on a big scope.** They are read 16 subscriptions at once instead of
  4 (about 10 to 30 s at 140 subscriptions, from 75 s).
- **Triage's *App Insights: failing now* card and Investigate's list of apps fill faster on a big scope.** Each
  component's last hour is read 32 at a time instead of 8, and Investigate reads its 5xx count alongside instead of
  after (433 components: the card in 3 to 5 s instead of 10 to 14, the list in 6 to 9 s instead of 12 to 20).
- **Typing in Security's filter no longer stutters on a big scope.** The list redraws once you pause, not on every
  key (a redraw of 6,000 findings takes a fifth to a third of a second).
- **A read Azure didn't answer isn't waited on again.** After a 30 s timeout, the same read on another tab or page
  says so at once for 5 minutes instead of waiting another 30 s; Refresh asks again.
- **Resource Health isn't asked again about types it doesn't cover.** Virtual networks, private endpoints, NSGs and
  other types Azure says it doesn't report on are remembered for an hour (49 resources: 8 reads instead of 49), so is
  a subscription where Resource Health isn't registered (312 storage accounts: 186 reads instead of 312), and
  Azure's reason now shows in an error from Resource Health, where it used to be blank.
- **Readiness says when a list is cut.** A section lists its first 500 items, worst first; past that it now says how
  many there are, and the counts and the export include all of them.
- **Security no longer calls public monitoring resources private.** A data collection endpoint keeps its public
  access one level down, and Log Analytics and Application Insights split it in two (sending data, querying), so
  Security read none of them and left them out of *Exposure & configuration* as if private. They now show as info
  when public, saying which access is on and how to make them private safely: a private link scope first, or data
  stops arriving and queries fail. Triage's *Exposed to the internet* card doesn't change.

## [2.0.1] - 2026-12-12

### Added

- **A project page,** published to GitHub Pages with each release: what the console shows, with screenshots from
  the demo, and the install line. Light, Auto and Dark themes; screenshots open full size.

### Changed

- **The feature guides are the one place each setting and feature is described.** Settings lists every setting by
  pane, with its default and what it does, and every key the settings file takes; a resource's page has a heading
  per tab; Browse explains the dependency graph. The README links to them instead of repeating them, and
  `config.example.yaml` is gone (its keys are in the Settings guide).

### Fixed

- **The AKS clusters card and its Triage chip count what the pod check finds.** After **Check pods and detectors**
  found problems, the card turned yellow or red but still said 0; it now counts each cluster it flags, from its
  settings or its pods.

## [2.0.0] - 2026-12-10

### Added

- **A Service Bus namespace's Details tab says what needs attention,** one row per queue, topic or subscription, the
  most urgent first: not Active, nearly full, messages waiting with nothing sent or read for an hour, messages that
  couldn't be forwarded, then dead letters, the most first. Topic **subscriptions** are listed now (where a topic's messages wait and dead-letter),
  every queue, topic and subscription shows how full it is and when it was last used, and **Delivery rules** shows
  tries before dead-lettering, lock, expiry and forwarding. Thresholds are in Settings → Thresholds → Service Bus.
- **Triage has a row of chips, one per card,** with each card's colour and count, like Summary's status line: click
  one to go to its card. In Panes it stays pinned under the header.
- **Every page has its own address.** The address bar names the page you're on (`#/triage`,
  `#/resource?id=…&tab=nodes&pool=web`, `#/group?rg=…`), so a reload or a bookmark opens that page again: the
  resource is checked again and opens on the same tab and sub-page. Links from 1.x (`?id=`, `?rg=`, `?view=`) still
  work.
- **Back and Forward go page by page**, through tabs, a pool's or node's page and a workload's page, not only
  between views. The breadcrumb at the top of a resource starts with **← Back to …** and the name of the page you
  came from before it (Triage, Summary, another resource), and goes straight there past the tabs you opened.
- **Going back to a resource checked in the last 5 minutes shows that check** instead of checking it again; an older
  one is checked again, as before.
- **Nodes (AKS) in pages you drill into:** the tab shows how the nodes are, Azure's events about them, the pools,
  then only **the nodes to look at**, with a link to **all nodes** (filter included). A pool opens **its page** (the
  pool and its nodes), a node opens **its page** (what runs on it, its events, Azure's events, conditions), each with
  a trail (*Nodes › Pool - web › aks-web-…*) back up. A node named anywhere else (Workloads, *The cluster now*) opens
  its page. Back on a list, the node you opened is marked **✓ followed**.
- **A workload's page has an address too**: Back returns to the list you opened it from, where you were in it.
- **Where a click lands is outlined for a moment**, like Summary's cards: a pool's own node list, a stop on a tab's
  jump bar, the row you come back to (Nodes, Workloads, Investigate) and a setting opened from a link. A pool's or
  node's page opens at its top, not where the page before was scrolled to. Back to a resource outlines the link you left it
  by; a
  search result or a Cost group is outlined in the Browse list; a workload opened from a row naming pods opens on
  Pods & events with those pods outlined.
- **`triage.aks_pod_check`** (Settings → Check AKS pods whenever Triage loads, off by default): Triage runs the pod
  check itself on opening, Refresh and each auto-refresh, so a problem that starts while it's open shows up.
- **Every view opens a resource the same way:** Triage, Summary, Cost, Security, Secrets, Readiness, the Watchlist,
  ServiceNow, the alert history, search and Browse's list reuse a check from the last 5 minutes, and the resource
  says **← Back to <the view>**. Back returns to the view with the row you opened outlined.
- **A resource group's page, a subscription's page, Security's, Cost's and Access's sub-tabs and Investigate's steps
  have addresses** (`#/resource-group?rg=…`, `#/security?part=audit`,
  `#/subscription?id=…`, `#/investigate?app=…&op=…&req=…&pod=…`). Back closes an Investigate step without reading the
  steps above it again; a reload reads them again in order. A workload page's view (Pods & events, Memory…) is in
  its address too.
- **Settings opened from a rule's *change* link says ← Back to …** the page it came from, and Back outlines the link.
- **Investigate's pod step links to the pod's workload and node pages** on its cluster.
- **Azure's diagnostics from a Triage alert.** A fired alert, a monitoring tool's alerting entity (New Relic) and a
  ServiceNow incident have a **Run Azure's diagnostics** action in the row: it runs that resource's "Diagnose and
  solve problems" checks on click and lists, under the row, what happened in the last 24 hours with its time (an app crash at 08:42,
  a trigger lock failure at 08:35), then critical findings without a time. Nothing runs until it's clicked, and the
  resource's Diagnostics tab then opens with the same answers.

### Changed

- **Why says what's wrong in words** (a group check's table, its exports, the Watchlist): a metric by its own name,
  its value, the line it crossed and last week's value, e.g. *Server Load: 99% (red above 90%; 13% a week ago)*,
  where it said *serverLoad (Maximum): 7.1x last week* or *DeadletteredMessages (Average): warning*.
- **A Service Bus namespace with dead letters is yellow** in a check (Overview, a group check, the Watchlist): the
  dead-lettered messages metric had no threshold, so it was shown but never counted.
- **About has its own button in the top bar**, next to your name, instead of being the last line of the account
  menu, and it says the console is an independent open-source project, not affiliated with, endorsed by or
  sponsored by Microsoft (as the README now does at the top).
- **A card that needs you has a coloured title bar**: pale red or yellow on Triage, Summary and every other card
  with a status, so it stands out from across the page; healthy cards keep the plain bar, now a shade darker (as are
  table and section headers). Summary's cards also get the coloured left edge Triage's have.
- **Exposed to the internet is a warning on Triage**, as on Security and Summary, instead of information: it counts
  among the problems (and in Summary's *Problems now*). An alert rule watching status changes fires once for each
  exposed resource on its next check.
- **An Application Insights status has one *change* link**, not one per reason: under the status, *change these
  rules* opens Settings with every threshold that decided it outlined (Investigate's list and the resource's
  Overview).
- **A scale set's Instances tab starts with its health now** (Resource Health's state, since when and its message),
  then the instances running now. **Removed since** is one row per instance, folded under a count, instead of a
  block each ahead of everything else; the 30 days' history moved down to Day by day.
- **Triage's App Insights card shows what's failing now.** *App Insights: failing now* (was *failure spikes*) lists
  every component with failed requests or exceptions in the last hour, whatever last week did, with the same hour
  last week beside it; red when it fails a lot or more than last week. Before, a component that failed as much as
  last week was left out and the card read "Nothing found". Investigate's step 1 lists by the same rule (5xx alone no
  longer lists a component), and Settings explains the six thresholds and how they combine.
- **My access opens folded.** *Azure roles you have now*, *Azure roles you can activate* and *Groups* are one row
  each until you click them, with how many in a blue badge. Subscription headings that fold (Access, the access
  audit, Cost) show their count the same way.
- **Diagnostics separates what happened from how it's set up.** Findings Azure gave a time come first, newest
  first, with their times; critical findings without a time follow; warnings without a time (Health Check off,
  sampling on, no data in the last 3 hours) are folded. The tab's count leaves those warnings out, so a Function App
  that counted 13 now counts the 4 that matter. The Overview's diagnostics line says how many happened and when the
  latest was.
- **Diagnostics opens at once when you come back within 10 minutes** (from Triage's button, Back or another check),
  instead of asking the server for every detector again. A detector Azure didn't answer in 30 s is kept as failed
  for 5 minutes, with its time, so each visit no longer waits 30 s for it; the tab's Refresh asks again.
- **Triage's Check pods and detectors finds what the cluster's page finds**: pods that aren't ready (crash-looping,
  failing their readiness check, not started) by the same rule, from the Kubernetes API, instead of only Pending,
  Failed or Unknown pods, which missed every crash-looping pod. It also reads Azure's own events about the node
  machines: a node Azure moves off a failing server by a date is critical. Without the Kubernetes API it still counts
  pods by phase, and says so.
- **Triage doesn't call AKS clusters healthy before their pods are checked**: the AKS clusters card is grey, listed
  first among the cards with nothing found, and says to run **Check pods and detectors** (now the highlighted button)
  until the check runs; then it's red, amber or green by what the check found. The line above the cards says the same:
  "Pods in N AKS cluster(s) aren't checked yet", then what it found. Refresh and auto-refresh keep the last check
  with its time instead of dropping it: a problem it found still counts, but "no problem" from before the cards'
  last refresh turns the card grey again ("may have changed since"), so Triage left open never shows a stale green.
- **What's wrong now counts workloads and rows the same:** Pending pods show on their workloads' rows ("not running:
  Pending", with the FailedScheduling events), no longer again on a "cluster" row the headline didn't count.
- **"N pod(s) are Pending" names the pods** (up to 10, then "+N more") on Workloads → Capacity;
  each opens the pod, whose events say why it can't be placed. The severity shows once, as its pill.
- **Top consumers say which share is which**: "reserves 14% of the cluster's CPU for pods · uses under 1%", not a
  bare "1%" under a 160-core reservation. A workload using less of its CPU reservation than Settings → AKS → *CPU
  unused below* (the rule its containers are already checked by) is amber, with the cores reserved and unused.
- **Times more than two days away read in days** ("in about 10 days", not "in 239 h 53 min"); the date and time stay
  beside them.
- A node's **Reserved** share is no longer amber past the reserve threshold: the scheduler fills nodes on purpose, so
  the rule stays where it means something, on the pool. *Used now* past the threshold is still amber.
- A node whose own state is healthy but has pods on it not ready says so under its state (*2 pods on it not ready*),
  and the Nodes summary says *every node Ready* without a green ✓ while pods on them aren't.
- On Nodes, **Pools** is now **Node pools**, with *What Reserved and Used mean* folded under it.
- **A resource opened from another view starts at its top, with nothing outlined**, on Overview, or on the tab the
  row is about (a vulnerability opens Vulnerabilities). A card a link lands on stays just under the pinned header
  while the cards above it fill in (until you scroll, click or type).
- **Back from a tab's own page** (Nodes › a pool or a node) returns to the link you opened it by, in view and
  outlined, not to the top of the tab.
- **A pod's workload on a node's page opens the workload's page** (on Workloads, the node's pods outlined) instead of a
  panel inside the node's page; its **← back** returns to the node.
- **The Overview counts Pending pods no node holds yet**, so its "N of total pods not ready" and Pending count agree
  with Triage's pod check.
- **Classic layout: a long list's column headers stay in view under the tab's pinned toolbar** (Workloads' lists on a
  large cluster); the list scrolls with the page, as in Panes, instead of in a box whose header hid under the toolbar.
- **OOM kills on Workloads › Pods & events are one line per workload** (how many, the last, on how many nodes, the
  workload's page one click away), each kill folded under it, instead of one row per kill.
- **Triage's cards are easier to read.** Every row has the same layout in every card (severity and name, where it
  is, what's wrong, then one line of actions: Open, Azure's diagnostics, Watch). **Open** replaces Open in Browse
  and Timeline, which went to the same page. The rows under **Check pods and detectors** look the same. A card shows its
  worst 5 rows and **Show all N** opens the rest in place, instead of a list that scrolled inside the card (Classic)
  or ran the full length of the page (Panes). A fired-alerts row gives the count, worst severity and latest time,
  with the alert names folded under **Show N alert names**. **Run Azure's diagnostics** is a small action in the row, and its result names the resource it checked;
  for an entity or incident naming several resources it's one action that asks which. A type without detectors
  says so in one line. Severity badges start with a capital everywhere. Each card is as tall as its own rows, and the
  card below a short one moves up under it, still in order left to right.
- **One label, Open, for every button that opens a resource's page** (Triage, Summary, Readiness, Secrets, the
  Watchlist, the alert history, Access, Security's vulnerabilities) instead of *Open in Browse* or *Open <name>*.
  A name that is itself the link (Cost, Security's lists) stays as it is.
- **A resource's Overview links to its Timeline once**: the folded role assignment line no longer has its own
  *each on the timeline* link beside the card's **Open the timeline (N)**.
- **Summary's cards (and Security's platform cards) pack the same way as Triage's**: each card is as tall as its
  content, and the card below a short one moves up under it.
- Summary's **What changed** card is now **New and resolved**, and starts with what it compares against, written as
  the rest of the console writes times ("Compared with yesterday 11:58 AM: nothing new or resolved."), not
  "2026-12-07, 11:58:50 AM (30 h 33 min ago)". Every Summary card title says on hover what the card holds.
- **How Summary works** is folded under Summary's header, as in the other views, instead of at the end of the page.
- **A resource's header says everything once:** the breadcrumb with **← Back to …**, then its name, status and type,
  then one row of actions (Check again, Refresh this tab, Dependencies, Export, Watch, Portal ↗). Its name, its
  Refresh and Portal links and a second Watch button no longer repeat in a box under it. A resource opened from a
  resource group's check keeps its own header, as the row above acts on the group. The header is two rows: the
  breadcrumb with when it was checked on its right, then the name with the actions on its right. In the Panes
  layout a resource's tabs stay pinned under it, so the page scrolls under the tabs instead of hiding them.

### Removed

- The Nodes tab's own "← back to Overview / Workloads" links and the resource header's trail of resources: the
  browser's history and **← Back to …** cover both.

### Fixed

- **Show all N did nothing on Security → Vulnerabilities' platform checks** (end of life, AKS versions, node images,
  TLS): only Triage's cards answered it. Every page's cards do now.
- **A group check's table lost its Resource group column**, which showed the same group on almost every row and
  squeezed the others; a resource from another group now says *in that-group* under its name.
- **Browse's empty page named a "check" button next to each resource group** that went away in 1.1.3; it now says to
  open the group and click **Check this group**.
- **Secrets & certificates stopped with "Cannot read properties of undefined (reading 'toLocaleTimeString')"**
  while a scan was still reading vaults and the saved vault lists were already shown; the line above the list now
  says *reading now* until the scan finishes.
- **Settings → General → Open with waits for Save** like everything else on the page: it saved the moment you
  picked it while Save stayed greyed out, so it looked unsaved.
- **Triage's AKS card missed a node pool with no machine up:** the cluster's own record said Running, and only the
  resource's page read the pool's scale set from Resource Health. The card now reads it too: a pool whose machines
  are Unavailable makes the cluster critical, Degraded a warning, with the pool's name and since when.
- **Updating a saved scope didn't restart its alert rule:** alerts about the old subscriptions stayed in the Alerts
  bar, and the next check called what left the scope recovered and every red in the new one new. The rule now
  starts again when its saved scope changes: the old alerts close and the new scope gets a fresh starting point.
- **Panes layout: the whole window could scroll**, taking the Azure Service Health banner and the top bars off
  the top or cutting them off on the left, on a short window or after the console jumped to a row. Now only the panes scroll.
- **A saved scope without connections showed as unchanged** while ServiceNow or a monitoring tool was picked in the
  Scope bar, so its alert rule said "no ServiceNow connection" with no way to see why. It now reads **(changed)**,
  and Saved scopes offers **Update** to save the connections into it.
- In the Panes layout, a table's pinned column headers sat partly under the page's header, hiding about 20 px
  under it: the header's height was measured before Panes added its padding.
- In the Panes layout, the **Azure Service Health** banner cut the bottom of every page off by its own height, so
  the last rows couldn't be scrolled into view. The page now ends at the bottom of the window with the banner open
  or closed.
- **Readiness** opened from Summary showed HPAs and Certificates green with 0, though Summary's quick checks never
  ran them, and told you to tick a box that was already ticked. A section that didn't run is grey with "–", and says
  to press **Run again** (or to tick the box first when it isn't).
- A resource's **Timeline**, **ServiceNow** and **New Relic** tab counts were always red. They are now yellow unless
  something they count is critical, and the Timeline's count says on hover what it counts (warning or critical
  events in the last 24 hours, and how many are critical).
- The search box's results open over the whole page: in the Panes layout a view's pinned header (Summary's, for one)
  covered part of the list, and in Classic so did Settings' header.
- **Check now** on the Watchlist is greyed out while the list is empty, instead of a button that did nothing.

### Internal

- The web layer is split by feature: `web/routes/<feature>.py`, one `register(blueprint, shared)` each, instead of
  one 2,365-line `create_blueprint` (the URL map is unchanged, route for route). One `required_scope()` replaces 16
  copies of the scope check; Workloads' tab is drawn by one function per part.
- Repeated helpers merged: one private atomic writer (`localfiles.write_private_atomic`), one UTC time format
  (`core/times.py`), one workload read (`workload_detail.workload`), one tool-page wiring (`wireToolView`).
- What the routes share is one `Console` (`web/console.py`) instead of closures inside `create_blueprint` (443 lines
  to 40); alert rules' ServiceNow and monitoring reads and the access audit's export have modules of their own.
  A resource's tab reads are a table in `routes/explore.py`. No function is over 80 lines any more, in Python or the
  page (Nodes, Kubectl, Secrets, the ServiceNow read, the access audit, the diagram, the PDF, the command line): the
  diagram, the PDF and every command's help come out byte for byte as before.

## [1.7.0] - 2026-12-06

### Added

- **Clear in the resource groups picker**, as subscriptions have: it unticks every group so you can tick only the
  ones to look at (**Clear shown** with a search typed). While none is ticked the scope bar says *None ticked*
  and **Apply** waits for one, since no picks means every group. Unticking the last group now does the same,
  instead of being refused.
- **Apps and managed identities in the access audit.** Security → Access audit has a **People | Apps & identities**
  switch: app registrations, managed identities (with the resource each belongs to, an Azure Policy assignment's
  too) and other tenants' apps with any Azure role, levelled like people. **Broad** flags one that
  manages access or changes everything on a whole subscription or management group, listed first; ones that only
  read are listed last as *Only reads*, so every app with a role can be searched. Role, Type and Kind count what
  each choice would show with the other filters; a managed identity's resource names its subscription. Assignments to
  deleted apps join the deleted users and groups. **Where it's assigned** starts on roles given in the scope;
  *inherited from above* shows those from a management group or the root. The export puts the list on screen first.
- **App registration secrets and certificates on Secrets**, for the apps holding a role in the scope's
  subscriptions (management group roles included): end dates on the same warning and critical days, each row opening
  the app's *Certificates & secrets* in the portal, plus **the app registrations you own** wherever they're used
  (marked *yours*), so one used only with a client secret isn't missed. A **Key Vaults | App registrations** switch
  keeps the two lists apart; **Show** picks with a role in scope, yours, or all in the tenant. The list has one row
  per app (its most urgent item, how many it has, sortable) with its secrets and certificates under *Show*; counts say
  whether they count apps or secrets and certificates. Names and dates only: the first characters of a secret that
  Microsoft Graph sends along are dropped on arrival and never kept or shown.
- **All app registrations in the tenant** under Secrets → App registrations → Show: read on demand from Microsoft
  Graph (names and dates only, with progress, kept 10 minutes), still marked *yours*, with its widest Azure access
  and where it holds roles anywhere in the tenant; the 500 most urgent are listed, the export has them all.
- **Every app's roles across the whole tenant, kept on this machine.** Access audit → Apps & identities → Where it's
  assigned → *whole tenant* lists every app and managed identity with a role in any subscription you can read, with
  no scope needed. Read once (about a minute for 150 subscriptions, with progress), kept like costs, read again in
  the background after `app_roles.refresh_hours` (12), with its age and *Read them again now*. Secrets and an app's
  check read the same list. Its search also finds every app with a role on a resource you name; 500 are listed at a
  time with *Show 500 more*, and the Type filter is now **Role given on**. **Subscription** and **Resource group**
  filters (People and Apps & identities) narrow any scope to roles given on one subscription or group, or inside it.
- **Sending and receiving messages count as changing data.** Service Bus, Event Hubs and Event Grid senders and
  receivers, Storage queue senders and processors and the like showed as *Sees data*: a data action named as an action
  (`…/send/action`) now changes data when its verb does. Saved audits and the kept app roles are read again once.
- **Check someone's access finds apps and managed identities** by name, app ID or object ID: their Azure roles
  anywhere in the tenant, directly or through a group, each levelled like the access audit, and their groups.
  **Its roles** on a Secrets app row, and *See its roles across the whole tenant* under an audit row's **Show**, open
  the whole-tenant audit on that app, with *Back to the full list*.
- **Who can act on it**, on a resource's Details: every app and managed identity with a role on it or above it,
  widest first and readers last, searchable by name, client ID or object ID, with a Role filter, next to the
  identities it signs in as; assignments to deleted apps fold into their own line. A resource group's and a
  subscription's pages have it too, with the roles given on what's inside them.
- **Apps from outside the picture on the graph:** a dashed box in a top band with arrows to the resources it holds
  roles on; more than 6 fold into one *N apps hold roles here* box. A click opens the audit on Apps & identities.

- **A node shows what runs on it and what Kubernetes said about it.** On the Nodes tab, clicking a node lists its
  pods (those not ready first, the ready ones folded behind one line), each opening like on Workloads with its
  events, logs and YAML, and the warning events about the node and the pods on it, newest first. Conditions and the
  node's own facts follow. The Nodes read now also reads the cluster's warning events, alongside the lists it read
  already.
- **The cluster now, at the top of a cluster's Overview:** where to start, ordered by impact. 1 Nodes (not ready,
  under pressure, cordoned, with warning events) with **Node VMs** under it (a node Azure will move off a failing
  server and by when, also in Needs attention; nodes with other Azure events; nodes replaced after them; one click
  opens Nodes on that node, read from Azure after the strip shows), 2 Pods (not ready and on how many nodes, Pending, crash-looping or
  unable to start), 3 Capacity (pools past the reserve rule or at the autoscaler's maximum, workloads using more
  memory than they reserve, and where HPAs are). Each
  count opens the tab that explains it, with a way back. It reuses the Nodes tab's read, so opening Nodes after it
  reads nothing again.
- **What it runs on, on every resource's Overview:** what sits in a resource group Azure manages for it (an AKS
  node resource group, a Databricks managed group) and the hosting its settings name (a web app's plan, a VM's
  disks), with Resource Health now and problems first; alert rules and identities are left out. An unavailable or
  degraded one joins Needs attention. Over virtual machines and scale sets (a cluster's are in Node VMs), Azure's own
  events about them follow, as on Nodes. Each row opens that resource, a scale set on its Instances tab.
- **← Back to the resource you came from.** A resource opened from another resource's page has the link in its
  header: it opens that one again on the tab you were on (a cluster's Nodes, say), one step at a time.
- **A node's name on Workloads opens that node** on the Nodes tab, its detail open, with a way back: in the pod list,
  the OOM kill tables (Container Insights and the monitoring tool) and node warning events.
- **Exports hold what the list shows.** Access audit (People and Apps & identities) and Secrets export only the
  rows and roles the filters keep, in the page's order, and the Export label says how many (*Export all 340 people*,
  *Export the 12 of 340 people shown*). The whole-tenant apps list exports itself; it exported the scope's audit before.
  **Every export says it's running:** its button reads *Preparing…*, a long one shows a notice in the corner with
  the seconds counting (seen from any view), and *✓ Exported <file>* says where it went.
- **AI agents** have a Kind of their own: agent identities (Microsoft Entra Agent ID) made when someone builds an agent in
  Copilot Studio, Azure AI Foundry or Security Copilot showed as *Service principal*.
- **No role doesn't mean unused.** Secrets → App registrations says once, above the list, that an app with no Azure
  role can still be trusted elsewhere (API Management `validate-jwt`, a SQL server's Entra admin, App Service sign-in,
  code outside Azure), so it isn't deleted on that alone.
- **Key Vault lists kept on this machine.** Secrets → Key Vaults opens from each vault's kept list (names, expiry
  dates and content types; never values) instead of reading every vault each time: 35 s became under a second on a
  31-vault scope, after a restart too. A vault is read again when Secrets opens once its list is older than
  `secrets.refresh_hours` (3, Settings → General), busiest first, with the kept list shown and filled in as vaults
  finish; **Read them again now** reads them all. Statuses and days are worked out from the dates each time.
- **Azure's own events about each AKS node's VM on Nodes.** A failing physical server, a redeploy, host maintenance
  and other Resource Health events Azure raises itself (cause *platform*) over `aks.host_events_days` (30, up to 90),
  with Azure's message. When Azure gives a date to move off a degraded server by, the node turns red, is listed first
  and says by when: Azure moves the VM itself then and the node restarts with every pod on it. Azure announces this
  about 30 days ahead and nothing on the node shows it. Nodes the pool has replaced since are listed too, with what
  Azure said about them. Its own read after the list shows (one Activity Log read per pool's scale set, which names
  each instance, ~5 s for 40 nodes), so the cluster's Overview doesn't wait for it.
- **A scale set's instances and its health day by day**, on a scale set's new **Instances** tab and under each pool
  on a cluster's Nodes tab: the instances now (node name, power, health now, their events), the ones removed in the
  last `aks.host_events_days` with Azure's events about them, and each day with a change: its health events (as the
  portal's Health history counts them), worst state, Resource Health's message, and which instance and what
  happened, Azure's own events first.

### Changed

- **An AKS cluster's node pools are drawn on the graph**, each scale set as its own box linked to the cluster, not
  folded into +N on it (its load balancer still is). **A scale set's graph shows the cluster** it's a node pool of,
  found by the cluster's `nodeResourceGroup` (one Resource Graph query).

- **The install line installs the Azure CLI too.** On a Mac with Homebrew (`brew install --cask azure-cli`) and on
  Windows with winget, so the console starts and signs you in from its page with nothing else to do; a chosen
  version (`AHC_VERSION`) on a Mac also gets pipx from Homebrew. Where it can't (it never runs `sudo`), the line
  ends with *Still needed: the Azure CLI* and the command, not a link easy to miss.
- **Homebrew installs it on Python 3.14**, not 3.13: the Azure CLI's Homebrew cask uses 3.14, so one Python serves
  both. The Windows hint for a missing Python names 3.14 too. Any Python from 3.11 still works.
- **Trying a release candidate next to a Homebrew install.** `upgrade --to <rc>` names `brew install pipx` first
  when pipx is missing (its pipx command alone failed with *command not found*), and the install line with
  `AHC_VERSION` stops and prints the same side-by-side commands instead of installing a second
  `azure-health-console` that took over Homebrew's on `PATH` without saying so. A copy installed that way
  (`azure-health-console-rc`) now upgrades under its own name, and its account menu names
  `azure-health-console-rc upgrade`: both used the plain name, which installed that second copy later, or
  upgraded the Homebrew one.
- **Azure Service Health sits under the scope bar.** The banner of active Azure service issues and planned
  maintenance was shown inside each resource check, so it looked like part of that resource. It is now one strip
  under the scope bar on every page, for the subscriptions in scope, says it is Azure's and not about one resource,
  names each event's regions and links to Service Health in the portal. It is read once per scope change and again
  every 15 minutes while the page is open. **✕** closes it until Azure posts an event it hasn't shown (events that
  end don't bring it back). Exports of a check still list the events in its regions.
- **Browse's fold and sort in one line.** A resource group's *fold all · open all* and *sort: busiest first | by
  service* links are now one **Fold all** button (it reads **Open all** once everything is folded) and a
  **Busiest / By service** switch, on one line, shown only for a group with 4 or more types.
- **Check someone's access finds any word of the name.** Typing `tibco` or `spn` finds apps and people with a word
  starting with it anywhere in the name (several words narrow the list together), not only names that start with
  it. A leading dash is ignored. When more match than the 10 of each shown, it says how many (*10 of 222 apps
  shown: type another word to narrow*). An app ID or object ID still finds exactly that one. It uses Microsoft
  Graph search, which needs one extra request header, and stays read-only.
- **Filters look like filters.** Every list's filters (Access audit, Secrets, Exposure, Vulnerabilities, Network,
  ServiceNow, the monitoring tool, PIM roles, Nodes, Check someone's access, Who can act on it) sit in one box headed
  *Filter the list*. A filter changed from its default is highlighted, and **Clear filters (N)** puts them all back
  (Vulnerabilities keeps its own *Show everything*). Sorting and grouping stay outside the count.
- **Long filter dropdowns can be searched.** A filter with more than 15 choices (Subscription, Resource group, Role,
  Group, Role given on, Kind, a vulnerability's type…) opens a list with a search box: type any part of a name, ↑ ↓ and
  Enter to pick, Esc to close; typing on the closed field opens it with what you typed.
- **The access audit's filter counts follow each other on People too**, as on Apps & identities: each Role, Group
  and Role given on choice counts the people it would show with the other filters as set, and a choice the others rule
  out stays in the list at (0), so a combination that shows nobody is seen before it's picked.
  The same on Vulnerabilities (each type counts the findings it would show with severity, *only running*, *has a fix*,
  CVSS and the search) and on Who can act on it (each role counts the apps that match the search).
- **A person's widest access follows the roles shown.** On Access audit → People, with Role or any other filter set,
  *Widest access* and the counters above the list come from the roles that pass the filters, as on Apps & identities;
  when the person's other roles reach further, the row says so underneath (*Manages access with all roles*).
- **Back to where you were after *Its roles*.** Opening an app's roles across the tenant (from Secrets, from Details →
  Who can act on it, or from the audit itself) adds **← Back to …** for the page or the list you came from; *Back to
  the full list* is now *Show every app*. Details → Who can act on it has **Its roles** for each app.
- **A Key Vault lists what needs action, once.** On a vault's Overview (Details now points there instead of listing
  them again), Secrets, Keys and Certificates list the expired, critical and warning items first, each with *Open in portal*; the ones that are fine, or have no expiry date,
  fold underneath (or read *✓ Nothing expired or expiring*).
- **Management groups by name.** Wherever a role's place is shown (access audit, Check someone's access, Who can act on
  it), a management group reads by its display name, *Management group Landing Zone (mg-landingzone)* or *Management
  group Tenant Root Group*, read once an hour from the subscriptions' ancestor chains in Resource Graph.
- **Open in Browse from the access audit.** In a person's or app's Show list, a role given on a resource, resource
  group or subscription has *Open in Browse* next to its portal link (a role on a storage container opens its storage
  account; a subscription opens its page with costs, your access and who can act on it). Every Show list has the same
  columns.
- **Nodes puts the nodes to look at first**: its own state, then a pod on it not ready, then warning events about
  it. Each row counts its pods not ready and its warning events (with their window); the line above counts the pods
  not ready across nodes. "Only nodes to look at" covers all three.
- **Signals fold on every Overview when all are fine**, with how many were checked; open when one needs attention.
- **"Pods and detectors" on a cluster's Overview is now "Azure's view of the cluster"**, saying it is Azure's view
  (state, Azure's pod counts, detectors on request) and that the Kubernetes API's is in The cluster now.

- **OOM kills and warning events are one list each on Workloads → Pods & events**, with *Seen by* naming the
  sources (Container Insights, the Kubernetes API, the monitoring tool). The monitoring tool's rows join the list
  instead of an "Also from" table under it; a kill or event both saw is one row with both badges. Its totals, notes
  and queries sent stay as one line under the list.
- **The pool table says when a pool is stopped and when a user pool has autoscaling off**, on Nodes and on
  Workloads → Capacity.

- **Release candidates can be tried before a release.** A run started by hand on a `release/*` branch publishes the
  next `X.Y.ZrcN` (PyPI and GitHub, marked pre-release; never Homebrew); merging it to main publishes `X.Y.Z` as
  before. Nothing installs a candidate unless it's named: `azure-health-console upgrade --to 1.7.0rc1`, or
  `AHC_VERSION=1.7.0rc1` before the install line. README → Upgrade → *Try a pre-release*.

- **A resource's identities and their roles are on Details, and user-assigned identities count.** The list read only
  the system-assigned identity, a cluster's kubelet one, and user-assigned identities in the same group, so a
  resource using a user-assigned identity from elsewhere (a usual setup) showed nothing. Details now lists every
  identity it signs in as (system-assigned, each user-assigned one attached, the kubelet identity) with the Azure roles
  each holds, searched across every subscription you can read (`GET /api/explore/identity-roles`). It was on Overview
  next to *Your access here* (your own roles), easy to mix up; Overview keeps one line, "It signs in as N identities
  (…) holding M Azure roles · see them in Details ›", or the list when your persona has no Details tab.

- **The console opens on each page's first view, unless you ask it to remember.** It reopened where you'd last been
  (Workloads on Pods & events, a workload on its last tab, sections as you folded them), which was confusing on the
  next visit. New setting `page.remember_views` (Settings → General → Page, "Open where I left off"), off by default:
  each opens on its first view, and a place is kept only while you stay on that resource. Your theme, layout, sorting
  and time windows are kept either way.
- **Overview's list is the Activity log.** "Recent events" read as Kubernetes events on a cluster; it's Azure's
  Activity log (alerts, changes, operations, Resource Health), now named so, with ServiceNow and the monitoring tool
  in its heading when they're connected.
- **Workloads moves like Investigate: the lists, then one workload's page, then back.** A workload opened in three
  places (under its row, under the toolbar from Go to workload, and Pods & events, where **details ›** typed its name
  into Filter and switched page), panels could sit on a sub-page you weren't on, and the filter stayed set. Now every
  way in (its name on any list, Go to workload, details ›) opens its page in place of the lists, full width, with
  its tabs; the pinned toolbar shows the trail (*Workloads › What's wrong now › shop / Deployment web*) and **← back**
  returns to the same list at the same place, the row marked **✓ followed**. details › opens it on Pods & events
  without changing the tab you open by default, and is shown only where a page exists (Deployments, StatefulSets,
  DaemonSets; a CronJob's line keeps its pods and logs). The **Open:** bar is gone, and Filter changes only when you
  type in it. Pods and logs still open under their row.
- **Signals read in plain words.** Each row shows Azure's name for the metric ("CPU percentage", not `cpu_percent
  (Average)`), how it was measured ("average over the last 15 min", "highest over the last 15 min") and whose rule
  judged it ("the console's rule for this type", "your team's alert rule"); units read as `%`, `ms`, `/s`, and the
  raw name is on hover. Needs attention uses the same name.
- **ServiceNow's tables are grouped in Settings** (Incidents; Changes with change tasks and affected CIs, which only add
  to change requests and are greyed out while it's off; Event Management alerts and events). **The ServiceNow page
  shows only the tables you read:** a table turned off no longer gets a section with a warning (it was never read);
  one line at the end names what's off. Triage's ServiceNow cards follow the same choice.
- **Investigate leads an exception with its cause.** It showed the outer message, often a host's wrapper ("Exception
  while executing function…", Functions' `RpcException`), and the stack as raw `parsedStack` JSON. Now the summary is
  the innermost exception (type: message), the chain is listed outer to inner, and the stack reads as `at method
  (file:line)` per exception.
- **Workloads' views read as part of Workloads.** What's wrong now, All workloads, Memory & scaling, Capacity, Setup
  risks and Pods & events looked like a second row of the cluster's tabs; they're now one strip of buttons labelled
  *Workloads ›*, so the one picked doesn't read as a tab beside Workloads and Nodes. A view's count is red only when
  something behind it is critical, amber for warnings (two warnings showed a red 2).
- **Workloads → Capacity says why a pool is flagged**, in one section folded under its pool table (*Why pools are
  flagged: 4 pools over 80% reserved · 3 workloads using more memory than they reserve*). Opened, each pool over the
  reserve threshold says why in words ("pods reserve 93% of its CPU (162 of 174 cores), over the 80% rule") and lists
  the workloads reserving most of it, with what each reserves and uses now, so a workload reserving 160 cores and
  using 7 is next to the flag it causes. One list names the workloads using more memory than they reserve (the first
  evicted or OOM-killed when a node fills), each once with the pools it runs in, also counted in The cluster now,
  whose Capacity counts open this page. **Top consumers** reads in words: "uses 4% of what it reserves", "uses more
  than it reserves: 118%", and its share of the cluster on the page instead of on hover. "Past the reserve rule" now
  reads "over 80% reserved". Nodes links here under its pool table. The Nodes read also reads pod usage from metrics-server (one more list), for those counts.
- **A SQL database on the DTU model is watched on DTU %** (highest over the window: warn > 80, crit > 90). Profiles
  take `when_present: true` for a metric only some tiers have: left out where the resource has none, instead of
  listed as "Metric isn't available".
- **The diagram's bar is easier to read.** Its controls sit in three groups (filter and Problems, Zoom, Full screen
  and Minimize) with words on every button. **Problems** says how many boxes it lights, tinted amber, or shows
  *✓ No problems* in green, and stays filled while it's on. ⤢ is now **Full screen** (*Exit full screen* while in
  it), and the re-check clock sits apart in smaller text. Pressing Problems again no longer says nothing is critical.

### Removed

- **The diagram's *Open in new tab*.** Its copy was view-only: clicking a box there opened nothing, with no word why.
  **⤢ Full screen** gives the diagram the whole screen with every box still clickable (Esc comes back), and the
  printable report and PDF still carry the diagram.

### Fixed

- **The whole graph drawn faded** after a box was clicked in one resource's graph and another resource was opened:
  the clicked box stayed chosen though the new graph didn't have it. It's now let go.
- **A resource's header names its resource group as Azure spells it.** Resource Graph gives it in lower case, so a
  scale set showed *mc_demo-shop-rg_…* under its name and *MC_demo-shop-rg_…* in the breadcrumb above. It's now read
  from the resource's ID, as the breadcrumb is (also in the graph's resource list and the report and PDF exports).

- **The access audit failed when a role assignment's service principal was deleted** (Azure's *Identity not
  found*): Microsoft Graph answers 404 for a whole batch of IDs when one of them is gone. The batch is asked again
  without it (or split until it's found), and the deleted one shows as deleted.
- **Signed in to a tenant with no subscription**, the page asked you to pick subscriptions from an empty list and
  showed no saved scopes, as if they were gone. It now says the tenant has none you can read and offers the Azure
  CLI's other tenants that have some, the ones holding your saved scopes first, each one click away (the
  Subscriptions picker too). The Tenant picker shows the tenant in use even when Azure doesn't list it, and the
  account menu names it by ID when it has no name.
- **A PDF of over 999 pages** warned that its page total didn't fit the footer (*'2188' is wider than the reserved
  alias width*): the footer now keeps room for six digits.
- **No negative days.** Secrets' Key Vaults list and its export showed *-424* under *Days left*, and a certificate's
  Details *(-424 days)*: they now say *expired 424 days ago*, *expires today* or *in 12 days* (the column is *When*,
  still sorted by date).
- **Cost and Summary no longer go stale in an open tab.** Coming back to Cost → Spend or Summary in the same tab
  showed the costs first read, however old; once they're past the cost store's 6 hours, the page asks again and
  the last days are read again, as a new page would.
- **Browse's filter tells Web Apps from Function Apps.** Azure files Web Apps, Function Apps and Logic Apps
  (Standard) under one type, so *web app* also listed every Function App. Each is now found only by its own name
  (*web app*, *function app*, *logic app*); *app service* still finds all three.
- **Subscriptions fold in Browse.** A subscription in the In scope list couldn't be closed while a filter was typed,
  or while it held the open resource group. Now its arrow always folds it, and a fold made while filtering lasts
  until the filter changes.
- **An open incident or issue is always in Needs attention.** Only critical and warning ones were; a P3 ServiceNow
  incident went to *Open elsewhere* as "info" while Needs attention said "Nothing needs attention". Now every open
  item that names the resource is there with its own badge (P3) and priority, state and group, and Overview shows it
  once (not again in the Activity log or Open elsewhere). An open incident is a problem whatever its priority: P1 and
  P2 are critical and the rest warning, the same on Overview, the timeline, the ServiceNow tab and Triage, whose card
  now lists open incidents of every priority (it was P1–P3).
- **Resolved incidents are left out.** ServiceNow keeps a Resolved incident `active` until it closes, so with the
  filter `active=true` one still showed as open. Resolved, Closed and Canceled incidents are now left out whatever the
  filter says, unless **Also list resolved incidents** is ticked (`include_resolved`); the default filter is `active=true`.
- **Cost no longer shows −100% after days away.** Costs kept from the last time Cost was opened were measured against
  today's dates, so with 13-day-old figures the last 7 days and this month read 0 and −100%. Kept figures whose last
  day is older than yesterday now wait for their reread (only the missing days); "as of" shows the date when it isn't
  today, and long ages read in days.
- **A cluster's Overview agrees with itself.** The cluster now said Pods critical while Needs attention led with a
  detector's best-practice note. Now the strip's critical counts (nodes or pods not ready, Pending, crash-looping) are
  also rows in Needs attention, opening the tab that explains them, and counts read "2 of 412 pods not ready".
  Azure's diagnostics (detectors, every resource type) left Needs attention for one folded line under it, *Azure's
  diagnostics found N things* (last 24 h, problems and best practices mixed), with a link to the Diagnostics tab.
- **Role assignment and PIM operations fold into one line** in Overview's Activity log ("6 role assignment and PIM
  operations by …"), each still on the Timeline. Marked by Azure's own operation names: `Microsoft.Authorization/role…`
  and PIM's audit events, which carry a plain-text name (a policy action isn't one).
- **The Diagnostics and Vulnerabilities tabs were missing on every resource** in the earlier 1.7.0 candidates: a
  comment added to the tab list swallowed them. They're back (and a test guards it).
- **What's wrong now is red when a workload is critical.** Its *One row per workload* pill and toolbar chip said
  *warning* next to *critical* rows. Its summary of workloads rolled out in the last 24 h names three and *and 23
  more* (all of them on hover), instead of a paragraph of names.
- **No "Pending pods: warning, 0" on a cluster's Overview.** Azure's pod-phase metric is a 5-minute average, so a pod
  Pending for a minute read as 0.2: kept as a Pending row, shown as 0. A phase now counts only when it rounds to a
  pod, on Overview and in What's wrong now.
- **A monitoring tool's count matches its list on Pods & events.** A warning event or OOM kill it found in a hidden
  system namespace was counted as *in the list above* while the list showed nothing, and "Needs Container Insights,
  the Kubernetes API or a monitoring tool" stayed after the tool answered. Those rows are now named apart (*1 more in
  system namespaces (kube-system), hidden*), the Namespace picker offers them, and the line goes once the tool answers.
- **Summary's card buttons name the view they open:** "Open Triage →", not "Open Problems now →".
- **OOM kills lists what What's wrong now counts, with no monitoring tool.** What's wrong now counts OOMKilled pods
  from the Kubernetes API, but the OOM kills list only had Container Insights and the monitoring tool: with New Relic
  turned off (and no Container Insights) it said "Container Insights isn't sending" next to a count of OOM-killed pods.
  It now also lists each container whose last stop Kubernetes recorded as OOMKilled (when, node, limit, probable
  cause), Seen by Kubernetes API, in the same list as the other sources (a kill two saw is one row), and says the API
  keeps only each container's last stop.
- **Access → Refresh reads your groups again.** The roles you have now include those held through your groups, and
  that list kept its cached copy of your groups, so a role through a group you'd just joined (or a PIM for Groups
  activation) only showed on the second Refresh. The button now says "Reading again…" while it works, and when the
  roles were read.
- **A release candidate sorts below its release.** The version check read `1.7.0rc1` as `1.7.1`, so on a candidate
  `upgrade` would have said there was nothing newer than the final `1.7.0`, and the account menu would never have
  shown its dot. Versions now compare as `a < b < rc < release`, and "the newest" is the newest final release on PyPI
  (never a pre-release or a withdrawn one).
- **About shows release candidates apart.** *Latest* is the newest final release, the count says "N release(s) and
  M release candidate(s)", and "you have …" compares a candidate the same way the server does (About had its own
  comparison, with the same 1.7.0rc1-as-1.7.0 slip).
- **The install line installs the version you set with `AHC_VERSION` on a Mac with Homebrew too.** It went to
  Homebrew, whose tap holds only the newest version, and quietly installed that instead.
- **`upgrade --to` on a Homebrew install says what to do instead of running `brew upgrade`.** A tap holds only its
  newest release, so `--to 1.7.0rc1` ran `brew upgrade` anyway and Homebrew answered that 1.6.0 was already
  installed. It now names the pipx line that installs the version next to the Homebrew copy.
- **The subscription filter matches what you see.** A few characters match subscription names only; the hidden
  subscription ID matches from 8 characters (a GUID's first block, for a pasted ID), and a row found by its ID shows
  the ID. Typing `046` no longer lists a subscription whose name doesn't contain it.
- **The Alerts history scrolls in the Panes layout.** Panes turned off its scroll box like the ones inside a pane, but
  the Alerts bar sits in the pinned bars above them, so a long history ran off the bottom of the window.
- **No way back from Access audit.** The graph's *N apps hold roles here* box and Details' *Security → Access
  audit* link opened the audit with no link back; it now shows *← Back to* the page you came from.
- **Against last week showed `&amp;`** for a metric value or unit holding `&` or `<`: it was escaped twice.

### Security

- **Read-only guards tightened** after a full-repository review (no exploitable finding; these close gaps no
  input reached). New Relic: a query must open with `query` or `{`, and a byte-order mark no longer hides a
  `mutation`. Kubernetes: each path segment must be a plain name, so no `%`-escape or `..` the API server would
  decode or resolve. Azure: the logs POST is matched segment by segment, and a POST path holding `%`, `.` or `..` is
  refused. A test pins that a connection test pointed at another ServiceNow instance gets none of the saved
  instance's secrets or sign-in token, whatever sign-in method it's switched to.
- **Commands to copy quote the names in them.** The Azure CLI lines on a scale set's Instances tab and the cluster's
  kubectl tab put the resource group and resource names in as they were, so a group named *web (prod)* gave a line
  that fails when pasted. A name with anything but letters, digits and `._-/:=@` is now single-quoted.
- **The page runs only its own script files.** It now sends a Content-Security-Policy (`script-src 'self'`, plus the
  print tab's one script, by hash) and can't be shown inside another site's frame. A missed
  escape would show as text, not run as script holding the launch key. The theme script moved to `theme.js` and the
  *Try again* button's inline handler into the page's script.
- **A quote can't end a query string.** The Activity Log filter and the Container Insights namespace query escape
  their values like every other query.

## [1.6.0] - 2026-11-28

### Security

- **The diagram's own tab and the printable report run only their own script.** Both open from a `blob:` address,
  which runs as the console, so each now carries a Content-Security-Policy that allows only its script's hash, images
  from `data:` and inline styles: a name that ever slipped past the escaping couldn't run or read the launch key.
- **Tables escape what they're given.** A cell is shown as text unless the code marks it as markup it built
  (`markup(...)`), so a value that reaches a table without escaping shows as text instead of running.
- **YAML & changes hides secret-looking arguments and annotations** until Show values, in the workload, its pod and
  the changes between versions: `--password x`, `--client-secret=…`, `-D…password=…`, `TOKEN=…` inside a shell
  command, and an annotation whose key names a password, token, secret or key. JVM flags such as `-Xmx` stay. The
  console's own log hides the same `key=value` shapes.
- The New Relic read-only check also refuses `,mutation` (GraphQL reads a comma as a space), and Microsoft Graph reads
  must be `https`.

### Changed

- **One colour rule everywhere: red is failing or blocked now, amber is close to a limit or worth a look.** Lists put
  a red or amber edge on the rows that need attention, so they show while scrolling; a list where every row is the
  same (a list of failures) gets none. Values that were red but only worth a look are amber now: restarts, cost up
  over 10% and cost spikes, memory above what a workload reserves or near its limit, PIM-eligible standing
  assignments, unsuccessful changes. Failed requests, failed jobs, refused calls and OOM kills stay red.
- **Nodes and Capacity say "reserved" and explain it.** One short explainer on both tabs: reserved is what pods have
  claimed, used is what they use now, a fully reserved but lightly used node is fine for the pods on it, and too
  little CPU slows a pod while too little memory stops it. Each pool and node shows *Reserved N%* with the amount,
  *Used now*, what's still free to reserve, and whether the autoscaler can still add nodes, with a two-layer bar
  (used now solid over reserved).
- **A pool or node past the reserve threshold is amber even when the pool can still grow** (a pod that doesn't fit
  waits as Pending until a new node is up). A full node was red on Nodes and the same pool blue on Capacity; both
  are amber now, and *at max* is amber only on a full pool. The finding for a full pool that can't grow is unchanged.
- **The Nodes tab uses Capacity's pool table**, with "N nodes ›" filtering the list below. Its node list sorts by
  any column (click a header; again to reverse; a third time for the original order), keeps a node's details under
  it, and reads *61 pods, max 110*, *image 29 days old*, *19 days ago* and *zone 2*. The node's pill says in its
  tooltip that it covers the node's conditions, not how full it is. The kubeconfig path moved to a tooltip.
- **Top consumers lead with what a workload reserves against what it uses**, with a bar; amber when it uses more
  than it reserves. Its share of the whole cluster moved to a tooltip.
- **A workload's details open in tabs:** *Overview*, *Pods & events*, *Memory & history* (now read when opened),
  *YAML & changes* and *Dependencies*; the one last picked opens next time. A pod's details get *Overview* and *YAML*.
  Switching tabs reads nothing again.
- **OOM kills in plain words:** *Hit its own limit* ("it used all the memory it's allowed, so it was stopped; the
  node still had memory free") or *Node out of memory* ("the whole node ran out… pods using more than they reserved
  are stopped first"). The kernel's own message stays under *Kernel's message*.

- **Coloured edges mean attention only.** Heading bars inside a resource are tinted, without the blue edge; an open
  panel's edge is grey. Messages quoted from Kubernetes or Azure ("Kubernetes says") read in the page's font, with
  monospace kept for commands and YAML. Grey *info* pills have an outline, and lighter text in dark mode. Under a
  check, *change* and *docs* are both plain links.
- **Without ServiceNow or a monitoring tool:** a resource's Overview drops the empty *Open elsewhere* card for one
  line linking to Settings → Integrations, and an alert rule's ServiceNow and monitoring-alert options are greyed
  out with the same link instead of advice about saved scopes (one already ticked can still be unticked).
- **Monitoring tools, under the hood:** a tool's queries carry their language (*NRQL*, shown in *Query sent*) and
  its own scope as text (New Relic's account ID), each tool tests its own connection, and a made-up second tool is
  checked in the tests, so another tool fits without changes outside its own files.
- README: *Install by hand* names this version (a test keeps it matched to `VERSION`), and says what a plain
  `pipx install` or `brew install` checks and what it doesn't.

### Added

- **YAML & changes, one place for a workload's YAML and what's around it**, read when the tab opens: chips pick the
  workload, its HPA and PodDisruptionBudget, a running pod, the ConfigMaps and ServiceAccount it uses (Secrets by name
  only), the Services that select it with the pods behind each (ready or not), the NetworkPolicies that apply to it,
  and the namespace's LimitRanges (with what a container gets when it sets no request or limit) and ResourceQuotas.
  Each has Find (marks every match), Copy, its `kubectl` command, and Show values; ConfigMap values are hidden like
  env values until asked.
- **Export a workload's details** (Markdown or PDF, next to its tabs): read again when clicked, every tab's numbers
  in one file with the queries sent and times in UTC, so they can be checked against the monitoring tool.
  Without the Kubernetes API (off VPN), the panel still opens: *Memory & history* and the export come from Container
  Insights or the monitoring tool, and the tabs that need the API say so.
- **Export all workloads** (Markdown, PDF or CSV, at the end of the Workloads toolbar): every workload in the cluster,
  one row each, read again when clicked: the *All workloads* and *Memory & scaling* lists with the queries sent.
- **Changes between versions:** the pod template now running against any older revision Kubernetes keeps
  (ReplicaSets for a Deployment, ControllerRevisions for a StatefulSet or DaemonSet), only the changed lines, with
  the `kubectl rollout history` commands. An env value that changed reads `‹hidden: changed›`, never the value.

### Fixed

- **"At max" says why an HPA sits at its maximum** (*Memory & scaling*, *All workloads*, a workload's export): an HPA
  at max whose metrics ask for no more read "–" next to a red *at max*. Now: *held for …* (red) when its metrics ask
  for more than max, *not held* (amber) when they don't, *fixed size (min = max)* with no pill. Its check follows:
  *At the maximum N replicas* stays HIGH only when held, is MEDIUM ("its metrics ask for no more") when not, and isn't
  raised for min = max, which *HPA min and max are both N* already covers.
- **Usage figures say where they come from:** a check's CPU or memory is its busiest pod's ("in its busiest pod"), the
  Containers table's is the average per pod; side by side they looked like two readings that disagree.
- **Removing an item on the Watchlist tab updates every "✓ Watching" button** (a resource's header kept showing it);
  it now goes the same way as the button itself.
- **A table's header no longer sits over a panel opened in one of its rows** (a workload's details under the
  Workloads list, in Panes especially); tables inside the panel keep theirs.
- **The Nodes list fits a narrow window** (850 px) in both layouts: long node and image names wrap, the bars shrink.
- **"warning events, last last hour"** reads "last hour".
- **Times read in this machine's time zone everywhere on the page:** Readiness's header ("generated …"), the
  Watchlist's *Checked* column and the *Show last check* tooltip showed UTC; hover a time for the UTC original.
  Exports keep UTC.
- **Readiness words Kubernetes findings like the Workloads tab:** a container's name says *(container …)*, and a full
  pool reads "85% of its CPU is reserved (pods' requests)" (also in Capacity and Triage) instead of "requests are
  85% of allocatable".
- **Memory over 7 days, pod by pod, no longer misdates or overstates:** a pod running before the 7 days reads
  *before these 7 days* instead of "started 7 d 0 h ago" (its first reading), and *Peak* is *Highest hourly
  average*, since each point averages an hour: a shorter spike is in the true maximum under *CPU and memory over time*.
- **A container's name says it's a container:** *(container ful-ops)* after a finding and *container ful-ops: /temp
  emptyDir* in Volumes, instead of a bare name.

### Removed

- **Copy link** from the Export menu. Links written by hand (`?id=`, `?rg=`, `?view=`, `&node=`, `&tab=`) still open
  that view.

## [1.5.0] - 2026-11-27

### Added

- **Investigate shows where a failing endpoint breaks.** In *By HTTP code* and *Its failing endpoints*:
  - **Backend:** what the failing requests called that failed too, each host with its status (*no response* for a
    timeout or a failed connection) and how many requests, and how many failed with no backend call failing, which
    broke in the service itself. An API Management 500 that is a backend's 502 now reads as that.
  - **Called by:** the API Management subscriptions that sent the failing requests.
  - Both read after the list draws (a code's when you open it), in one query for the endpoints shown.
- **Readable endpoints.** An API Management operation (`product;rev=1 - GetPrice`) shows as *GetPrice* with a recent
  failed request's method and path (`POST /public/v1/product/price`, never the query string) and *API product ·
  revision 1*; other apps' endpoints show their method and path too. The same reading is used in every Investigate
  table that names an operation (exceptions, search results) and in the latest-failures heading.
- **A service's name stays on one line** in Investigate's tables, with API Management's region (and a span's
  instance) under it, instead of breaking at every hyphen in a narrow column.

- **Memory and scaling facts for a workload, to read a leak or a misconfiguration from** (facts only, no verdicts):
  - **How long an HPA has been at its max**, from Kubernetes' own `ScalingLimited` condition, so it works on every
    cluster: in All workloads, the HPA panel and the finding ("At the maximum 50 replicas for 3 d 4 h").
  - **Memory over 7 days, pod by pod** in a workload's details: one chart with restarts, OOM kills and the last
    rollout marked; each pod's growth per hour since it started; the 24 hours before the last rollout against the 24
    after. From Container Insights, else New Relic (most clusters here have only New Relic).
  - **Runtime memory cap against the limit** for Java (or the JVM's 25% default when none is set), Node.js, Go and
    .NET, with the room left outside it. Read from the Deployment's env, command and args only (no exec): a cap set in
    the image or through `envFrom` isn't seen, and the page says so; its ⓘ gives the `kubectl` commands to check it
    yourself, including the `exec` ones the console will never run (they need `pods/exec`, which Reader doesn't have).
  - **Workloads → Memory & scaling**: one sortable row per workload with replicas against max, time at max (and its
    share of the week from New Relic), memory against request now and against limit over the week, restarts,
    OOM-killed pods and runtime caps. Read when opened.
- **A graph on screen checks itself again.** A resource's dependency graph or a group's Graph re-checks the same target
  in the background every `graph.refresh_minutes` (default 5; Settings → Dependency graph; 0 is off) and redraws only
  the graph, keeping zoom, scroll and filter. Its bar says *checked 12:08 · next in 4 min* with **Pause**. It waits
  while the graph is hidden, minimized or a table, and never runs on top of a check you started.
- **Problem boxes pulse in the graph:** a critical or warning box's colour pulses and its status dot blinks (red faster
  than amber), and one that turned critical or warning since the previous check pulses faster for a minute. With
  *reduce motion* on, a solid outline.

### Fixed

- **The graph missed findings the Diagnostics tab showed** (an AKS cluster's OOM-killed pods, for one). A check ran
  only Azure's health and risk detectors, the tab also availability and performance. Both now run the same set, and
  each detector's answer is kept 10 minutes per viewer and resource, so opening a resource reads it once (it ran 15 +
  28 detector calls on one cluster, now 28) and the box, the table, exports and the tab agree. A detector alone still
  turns a box amber, never red.
- In the Panes layout, a table inside Azure's detector text (Diagnostics) showed its header two rows down, over the
  rows: the text's sideways-scroll box held the sticky header. Panes turns that box off, as it does for the others.
- A workload's HPA showed a colour's name as its label: "healthy False" on ScalingLimited, and "info" next to the
  metric that sets the replica count. Conditions now read *within range*, *at min or max*, *OK* or *can't scale*, and
  the metric reads *sets the count* (or *holds it at max*).

### Security

- **Numbers on the page escape any text they're given.** The helper that formats a value for display passed
  anything that wasn't a number through as it was, into the page. Every caller sends numbers today, but a value read
  from Azure or the monitoring tool would have run as HTML. It now escapes text itself.

### Removed

- **Path** (a workload's Details · Dependencies · **Path**, Investigate → pod, an App Service's App Insights tab): each
  hop in front of a workload against last week, with *Link front doors*. The console shows data; it doesn't try to
  troubleshoot. Gone with it: its routes, its Settings (`path.*`), saved front-door links, and the monitoring tool's
  request and pod-restart reads it alone used. A config file that still has `path:` or `tenants.<key>.workload_links`
  loads as before; both are ignored and can be deleted. A workload's runtime memory now finds its monitoring-tool app
  by name only.
- **Would a change fit?** in an AKS workload's details (new requests per container checked node by node), along with
  its `/api/workload/fit` route. The CPU and memory history above it, with the request each HPA target needs, stays.

### Changed

- **Investigate's step 2 sections fold**, like Workloads': By HTTP code, Failing endpoints, Exceptions, Failing
  dependencies and Recent changes each open or close, with their count on the title, plus **Expand all** and
  **Collapse all**. Your choice is kept in this browser, and a closed section isn't read until you open it.
- **Each HTTP code's heading reads in two lines:** the code as a coloured badge, its name and a few words on what that
  kind of code means (*the service failed while answering*, *the service refused the caller's request*…), then its
  numbers, each labelled: failed requests in the window, share of all failures, endpoints, most recent.

## [1.4.0] - 2026-11-27

### Added

- **The Diagnostics tab says when Azure's detectors found something, for any resource.** Opening a resource runs its
  default detectors in the background (three at a time, once per resource per session) and the tab shows how many
  report a warning or critical finding, red when one is critical. The tab then opens at once, from the same reads.
- **★ Favourites at the top of Browse's tree.** ☆ on a resource keeps it there, in this browser; a click opens it from
  any group, and the filter box narrows them.
- **An × in every search box** empties it, and whatever it filters redraws.
- **Application Gateway scaling.** The Scaling tab was empty for every v2 gateway: it looked for an autoscale setting
  and a top-level SKU capacity, and a gateway has neither. It now shows the gateway's own range
  (`autoscaleConfiguration`) or its fixed instance count, and the instances now and at most in the last hour,
  estimated from the `CapacityUnits` metric (about 10 per instance), red at the maximum.
- AKS node pools are marked *System pool* or *user pool* on Capacity and on the Nodes tab.

### Changed

- **No more System namespaces checkbox.** *All namespaces* leaves system namespaces out; picking one (they're listed
  under *System*) or *All namespaces, including system* reads them in.
- **The namespace pick lasts while you stay on a cluster**, not across visits: opening a resource again starts with no
  namespace, no system namespaces and the default look-back.
- **Headings in a resource's tabs and opened panels are title bars** (Scaling: HPA, Containers, Pods, Events, YAML…),
  so a section is found by eye; Azure's own detector text keeps its small headings.

### Fixed

- The Workloads sub-tabs' counts and the kind buttons' counts stayed cluster-wide when a namespace or filter was
  picked; they now count what's shown.
- A monitoring tool's OOM kills and warning events showed system namespaces in What's wrong now while every other
  section hid them.

## [1.3.0] - 2026-11-26

### Added

- **One line installs it on macOS, Linux and Windows, and the same line upgrades it.** `install.sh`
  (`curl -fsSL …/install.sh | sh`) and `install.ps1` (`irm …/install.ps1 | iex`) check the release's signature
  before installing anything. With the console already installed they check it with the key inside that version
  (`azure-health-console verify`); otherwise with the key the script carries, the same as
  `healthconsole/release-signing.pem`. On a Mac with Homebrew the line uses Homebrew. Everywhere else it uses pipx,
  with pip refusing any file that isn't in the signed `constraints.txt`. If Python 3.11+ or pipx is missing it says the
  command for your system; on Windows it installs pipx for your user. No more `openssl` by hand, and no Git for
  Windows. `AHC_VERSION` picks a version other than the newest.
- **`azure-health-console upgrade`** downloads the newest release's signed file list from GitHub, checks it with the
  key in the version you have, and installs it the way this copy was installed: Homebrew, pipx or pip. `--dry-run`
  checks and shows the commands without installing; `--to 1.2.0` picks a version. A checkout is told to `git pull`.
  On Windows it gives the PowerShell line instead, because Windows can't replace the files of a program that's running.

### Changed

- **The "new version" notice gives one command for every install**, not just Homebrew: `azure-health-console upgrade`
  for pipx and pip on macOS and Linux, and on Windows the PowerShell line, with *stop the console first*.
- A pipx install is recognised by pipx's own `pipx_metadata.json`, so a custom `PIPX_HOME` no longer reads as pip.
- README *Install* starts with the one line per system, plus *Upgrade* per install method. The step-by-step commands
  moved to *Install by hand*. AZURE-CALLS lists the PyPI and GitHub reads under *Outside Azure*.

## [1.2.0] - 2026-11-26

### Security

- **The page sends its key as a header, not a cookie.** Opening the launch address once per browser still works the
  same, restarts included, and no longer expires after 30 days. The key is kept for the console's own address only, so
  a program on another port of 127.0.0.1 never receives it, and another site can't send it. A browser still holding
  1.1.x's cookie is handed the key on its next visit and the cookie is deleted; the cookie alone opens nothing.
- The API answers only its own page: requests another site or another local port starts (`Sec-Fetch-Site`, `Origin`)
  are refused, and actions take JSON only, so a plain form can't reach them.
- **Embedding the blueprint needs your own sign-in check:** `create_blueprint(..., authorize=fn)` is required; `fn()`
  runs before every request, None lets it through, a response refuses it.
- Dependencies have upper bounds (next major; next minor for 0.x), and the release carries `requirements-release.txt`
  with every dependency's exact version and hashes. Homebrew installs from it with `--require-hashes`.
- The README's *Check what you install* compares PyPI's files with the GitHub release's `SHA256SUMS.txt` before
  installing.
- Links built from outside data (an alert condition's runbook, ServiceNow records, Advisor, monitoring tools) open
  only when they are `http`/`https`; a `javascript:` or `data:` address is no longer a link.
- *Is this alert right?* reads a New Relic condition only in the connection's own accounts; another account the key
  can see is refused, on the page and in `alert-check`.
- `export`, `readiness` and `bench` write their reports readable by you only (0600) and refuse to write through a
  symlink or a non-file at the report's path.
- A health profile's `warn` / `crit` must be a finite number: `.nan`, `.inf`, `true` or text no longer loads (NaN
  compared false, so the metric read as healthy).
- **Releases are signed.** `SHA256SUMS.txt` lists every file of a release (wheel, sdist, `constraints.txt`) and
  `SHA256SUMS.txt.sig` is its signature, made with a key that never leaves Azure Key Vault. The pipx install in the
  README checks it with openssl and installs with `--require-hashes -c constraints.txt`, which names every package's
  exact version and hash, the console's own wheel included. **`azure-health-console verify [folder]`** checks a
  downloaded release with the key built into the version you have, before upgrading. The *new version* notice links
  to these steps instead of `pipx upgrade`, which checks nothing.
- The launch address carries the key after `#` (`/#key=…`), which the browser never sends, so it can't end up in a
  request log; a key in the query (`/?key=…`) no longer opens anything.
- The launch key is trusted only as a private regular file of yours, never through a symlink; anything else is
  replaced (in a folder others can change, the key lasts one start).
- Settings, health profiles, the Watchlist, the caches and the log are used only from files and folders no other
  account can change (macOS, Linux: yours or root's, folders above included). Yours lose others' write access; a
  folder of someone else's stops with the `chmod` to run. Settings over 1 MB and profiles over 256 KB aren't read.
- A health profile whose `crit` comes before its `warn` (e.g. `GreaterThan` with `crit` below `warn`) no longer loads.
- **ServiceNow:** a secret from the environment (`AHC_SERVICENOW_PASSWORD`, `AHC_SERVICENOW_CLIENT_SECRET`) is sent
  only to the instance `AHC_SERVICENOW_INSTANCE` names; it used to go to every ServiceNow connection, including an
  instance changed in Settings. The console never connects ServiceNow to an address on this machine or its link
  (`localhost`, `127.x`, `169.254.x`, checked on the connected socket, so a name that resolves there gets nothing);
  `user:password@` in an instance URL is dropped.
- Resource Graph values that come from a request (an AKS cluster's ID in dependency lookups, an alert's ID, a VNet)
  are quoted as KQL literals, and the cluster ID must be an AKS resource ID.
- Limits on work a caller can start: at most 8 checks run at once per person (24 per console); more answer "N checks
  are already running" instead of starting. A Kubernetes answer over 128 MB is refused while it's read. Readiness's
  certificate check reads at most `triage.secret_scan_max_vaults` vaults and names the ones left out, and lists keys
  only with *include secrets*.

### Added

- **Warning events without Container Insights** (AKS Workloads → Pods & events, and What's wrong now): from the
  cluster's own events (Kubernetes API, about its last hour, cluster-wide, Warning only) and from the monitoring
  tool over the look-back. Monitoring tools answer it through a new capability, `warning events` (New Relic first),
  so another tool can answer it too.
- **Layout: Classic or Panes** (account menu, kept in this browser). Panes keeps the top bars in place and gives each
  part of the window one scrollbar: a view's header stays pinned, table headers stick under it, and lists and tables no
  longer scroll inside their own boxes (Browse's tree and right side each scroll once). Classic is the page as before.
- **Settings → Logs: errors, what was done, and every request sent.** The console keeps a log on this machine (one
  file per kind and day, readable only by you, 30 days by default: `logs.dir`, `logs.keep_days`), never with tokens,
  keys or secret values. *Errors*: bugs in the console, failed checks and errors in the page itself (which only the
  browser saw before), each with an ID the page now shows ("error ID 7f3a2c1d"), a stack trace and *Copy for a bug
  report*. *What was done*: settings and connections changed, keychain secrets, Watchlist and alert rules, sign-in,
  reads started, Check someone's access (who was looked up), and requests refused for lacking the console's key.
  *Requests sent* answers first whether only reads left, then lists every request by service (its address and total),
  method and path, each POST named by the read it is (a Resource Graph query, GraphQL…), with refusals.
- **All workloads lists every kind, like the portal's Workloads:** one picker for Deployments, Stateful sets, Daemon
  sets, Cron jobs, Jobs and Pods (or All kinds), with counts, remembered in this browser; a kind the cluster doesn't have
  is greyed out, and the Namespace box narrows each. Pods shows
  every pod with its status and reason, ready containers, restarts, since when, node and workload, not-ready first and
  left-over Failed pods last; Jobs shows how each ended, its cron job, pods succeeded and failed, and how long it took.
  The Workloads list gains a Kind column.
- **Workload details** (AKS Workloads: click a workload on any line, or pick it and press Details): its HPA with
  each metric against its target and the pods that metric alone asks for, requests and limits against use, probes,
  scratch volumes, runtime memory flags (only the flags are kept), pods by node and zone, events; then its CPU and
  memory over 7 and 30 days (Container Insights, else the monitoring tool) with the request each HPA target needs,
  and the app's heap against the pod's memory when the tool reports it. Two new monitoring-tool questions
  (`workload usage`, `runtime memory`), answered by New Relic; five more namespaced reads on the Kubernetes guard.
- **Would a change fit?** (Workload details): new requests per container, or what its HPA targets need, checked
  against the nodes its pods run on: the replicas its HPA would ask for, the pools' requests before and after, the
  nodes missing and whether the autoscaler can add them, and the room a rolling update has next to the old pods.
- **AKS Workloads toolbar:** a namespace picker (namespaces with problems first, with counts; matches the Namespace
  column exactly; kept per cluster) and **Go to workload** (type part of a name, pick it, its details open under the
  toolbar).
- Lists over 15 rows scroll in their own box with the header row kept in view, and each cell's tooltip names its
  column.
- **Path of a workload** (AKS Workloads next to Dependencies, Investigate → pod, an App Service's App Insights tab):
  each hop in front of it (App Gateway routes, API Management APIs), its requests and its pods, the last hour against
  the same hour last week, per minute on one strip, and where it breaks (errors up, or traffic below half). Each hop
  is read from where its data is: gateway logs in Log Analytics, requests from the monitoring tool or App Insights,
  pods from Container Insights or the monitoring tool; a hop that can't be read says why. **Link front doors**
  suggests the routes, APIs, app and component from data, with why, and keeps what you confirm per tenant
  (`workload_links`). Monitoring tools answer two new questions for it (`app requests`, `workload pods`); New Relic
  answers both.

- Security → **Access audit**: the people (not apps or managed identities) who can change things or **see data
  without PIM** in the scope, directly or through a group: one row per person with their widest access (manages
  access, changes everything, gets keys or secrets or signs in, changes data, sees data, changes some things), worked
  out from each role's permissions so custom roles count; where each role applies and how they got it; who is also
  PIM-eligible for the same role (the standing one isn't needed); guests; an assignment's condition. Reader roles that
  show no data don't count: reads Azure names as actions are told apart by their verb, and `audit.ignore_actions`
  lists the rest (harmless writes, metadata, logs and metrics, Kubernetes objects, the AKS user credential except on
  clusters without Entra ID). The resource type each role is on; filters by name, role, group and type; tiles;
  Markdown/CSV/PDF export.
- Access audit **saved on this machine**: the last result per scope (and `audit.ignore_actions`) is kept in
  `cache_dir`, readable only by you, for `audit.keep_days` (default 7, 0 keeps nothing). The audit opens at once,
  even for a whole tenant, under a *Saved result from …* line with its age; Refresh reads it again. Clear cached data
  removes it.
- Investigate, HTTP codes: step 1's **Server errors (5xx)** shows the top three 5xx codes and, in amber, responses
  **not sent in full** (code 0, usually timeouts, which aren't 5xx); hovering **Last hour** lists the 4xx codes. Step 2
  opens with **By HTTP code**: each code with its count, share, endpoints and last seen, 5xx and cut-short first; a
  code opens to its busiest endpoints, whose **Samples** read only that code, and **Follow one** opens a request that
  failed with it. No extra reads in step 1 (the per-code split was already read for the 5xx count). Code 0 is told
  apart: *not sent in full* (API Management, the caller hung up) or *failed runs (no HTTP status)* (a function or job
  not called over HTTP); both groups show **Why**, the exceptions on those requests by reason and where it broke.
- `alerts.history_hours` (Settings → General → Alerts, default 24, 1 to 168): how long the Alerts bar and its export
  keep the console's own alerts. Still in memory; a change applies without a restart.
- Browse: a Refresh link next to Open in portal reads the open tab again from Azure (Workloads, Nodes and every other
  tab), instead of waiting for the cache.
- AKS Workloads: each section folds. Sections with problems open, quiet ones start closed, and your own open/close is
  kept in this browser. One filter searches every section (hiding the ones with no match), plus Expand all / Collapse
  all. The "include system namespaces" choice now survives a Refresh.
- AKS: a **kubectl** tab with the commands to run in your own terminal, in folding sections, this cluster's name,
  group and subscription filled in: connect (`az aks get-credentials`, kubelogin, contexts, `auth can-i`, `az aks
  command invoke` for private clusters), what each Workloads and Nodes section reads, finding your way, looking closer at
  one pod, deployment, HPA or node, network, config/secrets/storage, jobs, debugging inside a container or node, the
  cluster in Azure (`az aks`), and the usual changes (restart, roll back, pause, image, scale, HPA range, requests and
  limits, run a CronJob, clean up Failed pods, cordon/drain, node pool autoscaler, upgrade). The console still only
  reads. An ⓘ next to each Workloads and Nodes section shows its command, with copy.
- Vulnerabilities: a **By CVE** view, one row per CVE however many packages, images and image versions have it; an
  **Open Defender for Cloud** link, and a **Defender ↗** link on every finding to its page in Defender.

- Access audit reads **two sources**: Azure's PIM records and Resource Graph's role assignments, so subscriptions
  where you lack Reader at subscription level are covered (read resource group by resource group, where Reader on the
  group is enough) and so are the few assignments the PIM records leave out. Also: **Key Vault access policies**
  (vaults not on Azure RBAC), and
  **assignments to deleted users or groups** listed separately.
- **Longer history:** Investigate and the Application Insights tab look back up to 30 days (were 24 h); Timeline 3,
  14 and 30 days; Metrics 30 and 90 days; AKS Workloads' Container Insights gets a **Look back** (1 hour to 30 days)
  for restarts, OOMKilled and warning events; monitoring-tool logs 24 hours and 7 days. Changes stop at 14 days,
  which is all Azure keeps, and the page says so. README: *How far back you can look*, measured per source.
- Access → **What the console needs**: each feature's needs checked against your roles in the scope, by what they
  allow (custom roles count): what you have, what a PIM-eligible role would give, what neither does. **Download the
  custom role**: one role definition with everything the console reads.
- The kubectl tab remembers which sections you opened.
- AKS **OOMKilled**: one row per kill (was one per container) with its pod, owner, **node** and when it was killed,
  and its **cause**: *Container limit* (the container hit its own memory limit) or *Node memory* (the node ran out),
  from the kernel's own message on the node (*Memory cgroup out of memory* or *Out of memory*), else from memory just
  before the kill (*probable*), else *Can't tell* and why. Memory used against the limit (or *no limit*), the node's
  memory, and the kernel's line. A **logs** button reads the killed instance (`--previous`), 5 minutes either side of
  the kill, from Container Insights when the pod or that instance is gone.
- Investigate → pod: the pod's **OOM kills** from 30 minutes before the request to 5 after, the same way, with
  their logs.
- AKS Workloads: **OOM kills from the monitoring tool** picked in the Scope bar (New Relic with its Kubernetes
  integration), for clusters that don't send Container Insights: the node's OOM events (with the kernel's line)
  matched to the container that restarted just after, memory just before, the same causes. Kills Container Insights
  already lists aren't repeated. A kill with no container restart (a child process) says so. If the tool knows no
  cluster by this name, it lists the names it does know.
- AKS **Dependencies of a workload** (Workloads; Investigate → pod → *Depends on*): the Azure resources a workload
  uses, from Azure and the cluster, no monitoring tool needed. Its configuration: host names in its env and the
  ConfigMaps it reads, matched to resources by Azure's own DNS names (Redis, Cosmos DB, SQL, Storage, Service Bus, Key
  Vault, …) or by the custom domains of API Management, App Service and Front Door. Values are scanned on your machine
  and never shown; Secrets are only named, never read. And its workload identity (service account → managed identity
  through the cluster's OIDC issuer): the roles it holds on each resource, including Cosmos DB's own data roles.
  Without the Kubernetes API (a private cluster off VPN) the list comes from the identity alone and says so. Services
  in the cluster and other hosts are listed apart.

### Changed

- **Network:** a VNet without subnets (info) is listed after the healthy ones, not before them.
- **Sign out is its own item in the account menu**, under the account's name, one confirmation away. It was at the
  bottom of the *Sign in or out* panel, under the tenant choices; that panel is now **Switch account or tenant** and
  only signs in.
- **The page's script is 33 files instead of one** (`web/static/js/`, one per area: Triage, Investigate, AKS
  Workloads, Cost, Settings…), loaded in order. Nothing the page does changed: joined, they are the old `app.js`.
  A test fails if code that runs at load uses something only a later file declares.
- **Unknown sorts last.** Lists that go worst first now read critical, warning, info, healthy, then unknown (couldn't
  be read: no access, a timeout), so what's really wrong is no longer pushed down by what couldn't be checked. A
  resource's own status is unchanged: unknown still outranks healthy there. A pod in Kubernetes' Unknown phase (its
  node lost) stays with the warnings.
- **AKS Workloads opens on "What's wrong now":** one row per workload across the Kubernetes API, Container
  Insights, platform metrics and the monitoring tool's OOM kills, with the sources that saw each signal, ready
  replicas, its pods (with logs) and a recent rollout (when, revision, images changed). A verdict line on top counts
  the workloads with problems, names the cluster's own, rollouts in the last 24 h and Failed pods over a day old, and
  says which sources were read and how long each took. The per-source lists stay below, closed. Container Insights'
  lists now carry each pod's controller, so rows group by workload without the Kubernetes API too.
- One panel per workload with **Details · Dependencies · Path**, from Go to workload or a workload's name on any row;
  the separate Dependencies picker is gone. Go to workload also lists workloads other sources named, reads a picked
  namespace's names when the cluster-wide list can't be read, and takes a typed namespace/name.
- **Pod details:** any pod name on AKS Workloads opens the pod under its row: phase, node, pool and zone, owner,
  conditions, each container's state, last exit, requests, limits, use and probes (init and sidecars too), events,
  scheduling and volumes (names and types only), with current and previous logs. Without the Kubernetes API it comes
  from Container Insights and says what that leaves out.
- **Real YAML** for the pod, the workload and its HPA, as `kubectl get -o yaml` shows them, with Copy and the command.
  Env values come hidden; **Show values** reads them on request, for that fold only.
- A resource's tabs are folder tabs, like Triage's and Investigate's.
- AKS Workloads toolbar: every control has its label (Namespace, Go to workload, Filter, Look back, System namespaces,
  Sections). An opened panel (a workload, a pod, logs) starts with where it was opened (*What's wrong now ›*), and the
  toolbar names the open panel with **Back to it** and **Close**, which returns to the row it came from.
- AKS Workloads: **All workloads** replaces the HPAs section: every Deployment, StatefulSet, DaemonSet and CronJob,
  problems or not, with ready replicas, its HPA (min–max, now, targets), last rollout and its checks; each name opens
  its Details, Dependencies and Path. *What's wrong now* folds like the other sections (its verdict stays).
- **Each AKS check says what it rests on:** a Kubernetes rule, a recommended practice, or the console's threshold
  (with its value and setting), and links the official Kubernetes or AKS page that explains it. Advisor
  recommendations link Microsoft's own page (else Advisor's reference list for their category), and Defender
  findings their page in the portal.
- **The console's rules of thumb are settings:** Settings → AKS (memory and CPU near limits, CPU against the request,
  HPA target, near max and overshoot, node pool requests, restarts, leftover pods, recent rollouts, node image age)
  and Settings → Thresholds (cost spike, metric baseline, runtime end of support); Triage's autoscale near max and
  how long resolved Service Health issues stay are under General. Node image age was defined twice and now has one
  setting for Nodes and Security.
- **System namespaces are found in the cluster**, not listed in the code: Kubernetes' own, and those whose every
  workload carries a label AKS or its add-on manager sets. The tab names what it hid and why, and hides them in
  every source's rows, not only the Kubernetes API's.
- Actions written as links (a workload, a pod, logs, Reset…) look like small buttons.
- **AKS Workloads is split into pages**, with the toolbar (namespace, Go to workload, filter, Look back) above them
  all: *What's wrong now*, *All workloads*, *Capacity* (node pools and the cluster's own findings), *Setup risks* and
  *Evidence* (each source's raw lists: Container Insights, the monitoring tool's OOM kills, the Kubernetes API's
  Pods not running and Happening now). Each page shows its count; the last one opened is kept in this browser. The
  platform-metrics *Pods* section is gone: a bare count per namespace said less than *What's wrong now* (it still
  answers there when nothing else can be read).
- **Settings say where they're used, and the page says where to change them:** where a setting decides what the
  page concludes (a check's threshold, a Triage card, budget and node colours, an OOM kill's probable cause, Path's
  rising and drop, Security's ports) a link opens Settings on that setting, highlighted.
- **More of the console's judgement is settings:** App Insights' failure rule (Triage's spike card, Investigate, and
  Path's requests, which now share it), Path's traffic drop and pod restarts, an OOM kill's probable cause, and the
  ports that are a warning when open to the internet (now any list; known ones keep their names).
- Path matches front doors to workloads by the words their names share, ignoring the words most names carry (an
  environment, a company prefix, a region code) as found in the names themselves, not from a fixed list.
- AKS Workloads: Look back's first choice is **default**, and says what it means (restarts 1 h · OOM kills 24 h ·
  warning events 1 h) in its tooltip and the Showing line. Those windows are settings now (Settings → AKS), chosen
  from Look back's own list; New Relic's OOM kills follow the OOM one too.
- AKS Workloads → Capacity: requested and used now say they're shares of the nodes running **now**, and where a
  pool can still grow they add the same requests **at its maximum** ("80% of 8 nodes now · 32% at max 20"). A full
  pool is amber, and a finding, only when it can't grow (fixed, or at its maximum); while the autoscaler has room it
  isn't, since it adds nodes as pods need them.
- AKS Workloads → Capacity: **Top consumers**: the workloads using the most CPU or memory now (metrics-server), each
  against what it requests and its share of the cluster, with its busiest pods.
- AKS Workloads: *Evidence* is now **Pods & events**, grouped by what happened instead of by source: pods not running
  (the Kubernetes API's and Container Insights' merged, one row per pod with who saw it), OOM kills (Container
  Insights, then the monitoring tool's), restarts, containers near their limits and warning events. Happening now
  is gone: every line of it is in What's wrong now. Each line there has **details ›**, which opens Pods & events
  filtered to that workload.
- AKS Workloads → Capacity reads as sentences: each pool shows its VM size and spec once ("Standard_D32s_v5 · 32 vCPU ·
  64 GiB per node", the reserve kept for Kubernetes in its tooltip), and CPU and memory as amounts ("150 of 190 cores
  requested (79%)", used now, "if it grows to 20 nodes: 24% requested"). Top consumers say what they add up (every
  pod of a workload, wherever it runs), "24 cores used (2% of the cluster)", "70% of the 34 cores its pods request",
  and the pools it runs on. Small amounts keep their decimals (0.04 cores, not 0).
- AKS Workloads → Capacity: each pool's **N nodes ›** opens the Nodes tab filtered to that pool, and a *Not ready*
  count opens it on that pool's nodes that need a look; **← back to Capacity** returns.
- AKS Workloads → Capacity: each node pool shows its **VM size**, what one node has (CPU, memory) and what pods can use
  of it, with the same spelled out in the tooltip, and its **autoscaler range** (or *fixed*), flagged *at max*. Sizes
  come from the nodes themselves; the range from the cluster's own record, read alongside the rest.
- Notes about partial results (subscriptions Azure didn't answer for, lists that were cut) have a **×**. A closed note
  stays closed until its text changes (Refresh brings another answer) or the page reloads.
- Browse: **«** folds the list of groups and resources to a strip on the left for more room, kept in this browser.
  The strip reads *In scope (N groups)* down its length, plus *● filter: …* when the list is filtered, and the
  whole strip brings the list back.
- The **Top** button shows on every page as soon as its header has scrolled away (200 px); it waited for 900 px, so
  on most pages it showed only near the end.
- AKS Workloads with only platform metrics says "Only pod counts could be read" and why each other source wasn't,
  and counts them amber instead of critical (a bare count can't tell new failures from leftovers).
- AKS Workloads: Failed pods over a day old fold apart in *Pods not running*; node pools show requested and used as a
  share of allocatable; findings lists no longer stop at 200 rows.
- Investigate reads every API Management service in scope (it stopped at 10), and asks only the log table the
  service writes to.
- **Menu order:** Browse moved after Cost; it's where rows open, so Investigate now sits next to Triage.
- **Summary's What changed fills in as each card answers** instead of waiting for all of them, so a slow Cost on
  a big scope holds up only Cost's part; it says what's still being read. A scope with no earlier summary says so
  straight away.
- **Settings: Save and Discard sit at the top**, next to **Reload from file**, and stay there as you scroll, with the
  unsaved changes listed beside them (they were in a bar at the bottom that appeared only after a change).
  Integrations and Alerts say that they save as you make changes, since their switches and cards never used Save.
- **Logs open under the row you clicked** (AKS Workloads, Investigate → pod's OOM kills, the monitoring-tool tabs),
  one at a time, with **✕ Close**; Esc or the same button closes it too. Log lines are easier to read: a JSON line
  (structured logging) shows as time · level · message with its other fields folded under **fields**, errors and
  warnings are tinted, and each panel has a filter, **errors and warnings only**, **wrap** (remembered) and **copy**.
  Investigate → pod shows its logs the same way.
- AKS Workloads: one **toolbar that stays at the top** as you scroll, with the filter, **Look back**, *include system
  namespaces* (moved up from the Kubernetes section) and Expand/Collapse; a **Showing:** line says what's in effect,
  with **Reset**; a **jump bar** lists every section with its count (problems outlined) and opens and scrolls to it.
  Empty sections are one grey line saying *none*. Look back is hidden when neither Container Insights nor a monitoring
  tool can use it.
- AKS Workloads → Pods: `Succeeded` pods (finished Jobs) are no longer a warning; they're counted as *completed*,
  and the table lists only Failed, Pending and Unknown, by namespace.
- AKS Workloads → **Dependencies of a workload**: pick the namespace, kind and workload from lists of the cluster's
  own Deployments, StatefulSets and DaemonSets (with counts per kind) instead of typing them. They come from the
  Kubernetes read Workloads already does, so no extra call. When that read can't list them (a private cluster off VPN,
  or a role on some namespaces only), picking a namespace reads just that namespace: the Kubernetes API in it, else
  Container Insights' pods, else the monitoring tool (New Relic's container samples), each over the last hour; the
  page says where the names came from. Only when none can list them is the name typed, and the page says why.
- **Every page's sections are boxes** with a header bar: the title, where the data comes from as a small label
  (*Kubernetes API*, *platform metrics*), an **ⓘ** that opens the longer explanation (it no longer sits above every
  table), and the section's own controls on the right (Dependencies' pickers). A section with a critical or warning row
  has that colour down its side. Folds inside a section are rows with an arrow. Cards (Triage, Summary), Investigate's
  steps and Settings' panes have the same header bar, so a section always shows where it starts and ends. Pages with
  four or more sections get a jump bar to them. New colours for section headers, table headers and row hover, in light
  and dark.
- A resource's tabs are grouped **Health**, **Tools** and **Configuration**.
- A **↑ Top** button appears once a long page has scrolled.
- Settings → Integrations offers only New Relic under *Add connection*: Datadog and Grafana are hidden until they
  connect. A Datadog or Grafana connection already in the config file still loads and shows its card.
- Access audit: *Also PIM-eligible* is now **Could use PIM instead** (column, tile, filter, export), and a row says
  "yes: they can also activate this role through PIM, so this standing assignment can be removed".
- Access → Check someone's access: an **Order** choice for the subscription headings of both role lists, by
  subscription name or most roles first, remembered in this browser.
- Vulnerabilities opens on **only running + has a fix + High**, what to act on now; **Show everything** clears the
  filters, and your own choice is kept in this browser. Exports follow the filters on the page.
- AKS: a Failed pod is a warning, as on Triage (it was critical in Browse). Pods not running show **In this state
  since**: for a Failed pod, when it stopped (it was when it started), and one that stopped over a day ago is marked
  *leftover*.
- Rows and cards no longer open Browse on any click (a misclick or selecting text used to jump away). Each has an
  **Open in Browse** button instead (Summary's view links say **Show**): Triage cards and the AKS sweep, Secrets,
  Readiness, Summary, Watchlist and the alert history. Links and buttons that were already explicit stay as they were.

### Fixed

- **AKS Workloads → OOM kills said "none" above the monitoring tool's kills.** The header counted Container Insights
  only; it now counts every source. New Relic's kills were cut at the newest 25 without a word: every kill in the
  look-back is counted now (header, What's wrong now per workload), the newest 200 listed, the newest 25 with memory
  readings, and a read that reaches New Relic's limit (5,000) says so. Two OOMKilling events on one node seconds apart
  were taken for one kill; only an OOMKilling and its SystemOOM are.
- A Key Vault item that expires at Unix time 0, or whose expiry isn't a number, no longer stops the Secrets scan and
  Readiness with an error; the first reads as long expired, the second as an expiry Azure returned that isn't a date.
- **Signing in no longer loops when `az login` skips your tenant.** Without `--tenant`, `az login` can't show a
  tenant's multi-factor prompt: it warns, saves no account and still succeeds, so the page said "Signed in." and came
  back to the sign-in screen. The console now reads the skipped tenants: with nothing saved it says so, and each
  skipped tenant gets a **Sign in to …** button that signs in to it directly. The sign-in screen has a **Tenant** box
  too (it was only in **Switch account or tenant**). A page refused for its key no longer keeps sending error reports.
- **AKS Failed pods no longer warn forever.** Kubernetes keeps a Failed pod until someone deletes it, so Check and the
  AKS card warned about pods that failed weeks ago. Both now read the platform metric's last `aks.leftover_hours`
  (24 h): only pods that failed within it are a warning ("4 failed, 1 in the last 24 h"); the rest are info, left
  over, as on Workloads. When that history can't be read, every Failed pod stays a warning. Pending and Unknown pods
  are unchanged. *Pods not running* folds them apart at the same age, and says it (it always read "over a day old").
- Browse → a checked resource group: the way back to its page (cost, access) was a small *group summary* link easy to
  miss, so the cost seemed gone after **Check this group**. It's a button, **‹ Group page (cost, access)**.
- Browse → a resource group's **Check** list sorts by any column (click its header), remembered in this browser like
  every other list. It was fixed at worst first.
- Investigate's list of components: a row listed for its server errors alone showed a bare "–" where the status goes.
  It reads "no worse than last week · listed for its 5xx", and step 1's intro says how the list is ordered (status,
  then most 5xx) and that a column header re-sorts it.
- Investigate's list of components: one component with dozens of reporting apps widened *Apps that report to it* for
  every row and crushed the number columns. It shows three names and "+N more" (all on hover; the filter still finds
  every name), and so does the *Investigating* line.
- **Investigate counted sampled requests once each.** App Insights keeps one row for many requests when telemetry is
  sampled (API Management, for one, can send a share of requests but every failure), so totals came out low and
  failure rates high in Failing endpoints, Dependencies, Exceptions and requests by service. Every count now weighs
  each row by its `itemCount`, as Azure's own metrics do (checked live: the counts now match the request metric).
- An App Insights component's **warning** or **critical** says why under it, with a *change* link to the setting that
  decided it: "failing more: 60.0% of requests vs 20.0% last week (60 of 100 failed)", "exceptions 3.0× last week
  (300 vs 100)". A component **failing a lot as it did last week** (at the critical rate and count) is now amber with
  "failing a lot, as last week …" instead of showing nothing; Triage's spike card still lists only what got worse.
- Investigate, step 1 is **Pick the app**: it lists the components that need a look (a red or amber status, or server
  errors in the last hour) with the quiet ones counted and one click away (*Show all*), and **Go to a component or app
  by name** searches every component and the apps that report to them.
- Investigate, after **Follow** on a sample: the sample list folds to "you're following …", and **Back to the
  samples** (there and on the request's step) reopens it at that row. Samples already opened are marked ✓ followed.
- Investigate keeps a trail in the sticky bar (app › what you picked › its latest failures › the request › the pod);
  each crumb jumps back to its step. Going deeper from step 2 folds it to one line saying what you picked, so the next
  step opens right below; *Show all again* reopens it at the row you came from, still marked.
- Investigate's *Recent changes* shows each changed field before → after ("sku.capacity 3 → 4", API Management
  scaling), and an empty window says when the last change was and what it was, from the same single read of the 14
  days Azure keeps.
- Investigate's counts say their window: "500s in the last 30 days", "Failed in the last 7 days", and *Last* became
  *Most recent*, so a count beside "3 min ago" no longer reads as 3 minutes' worth. A code's share reads "of all
  failures".
- *Moved against last week at* (`health.baseline_change_percent`) had no effect: a group's comparison and the "N×
  last week" note on a metric still used a fixed 2×. Both follow the setting now, and the page says "moved 3× either
  way" instead of "doubled or halved" when it isn't 200%.
- *Against last week* names a metric the way the portal does ("Overall Vault Saturation", not "SaturationShoebox";
  the raw name on hover) and shows both values ("0.4% now, 0% last week").
- Checking a resource group, and the Watchlist's check of one, failed with `'int' object has no attribute
  'window_minutes'`: both still passed the old argument to last week's comparison after its change became a setting.
- Settings kept saying "1 unsaved change: Ports that are a warning when open to the internet" after saving: a list
  setting was compared by reference, so it never matched what was saved. Lists compare by their contents now.
- Settings → Thresholds never drew the cost spike, metric baseline and runtime end-of-support settings (they
  worked from the file only); the pane now draws every section it holds, and a test keeps it so.
- Lists cut short without saying so: Triage's cards stop at 100 and now say there are more; AKS Workloads' Container
  Insights lists stopped at 25 or 50 silently, now read up to 200 (500 pods not running) and say when cut, on What's
  wrong now and Pods & events.
- The Cost page turned a budget yellow at a fixed 80% while Summary used `summary.budget_warn_percent`; both use the
  setting now (and a forecast past 100%). The Nodes tab's requested colour follows `aks.pool_requests_percent`, as
  Capacity does.
- A panel opened under a row (logs, a pod, a workload) no longer widens its table or the page: a long log line
  (a token, a URL, JSON) wraps anywhere, or with *wrap* off scrolls sideways inside the log box only.
- A resource's Recommendations: Advisor's newer recommendations (mostly reliability) came with an empty problem
  and solution, because they carry a label and description instead; they're read now. A solution that only repeats
  the problem is shown once.
- AKS Workloads: there was no way back to the default section folds once you opened or closed one, and **Collapse
  all** kept everything closed on every later visit. **Reset** now shows as soon as a section was opened or closed by
  hand and puts the folds back to the default (sections with problems open) along with the namespace, filter, look
  back and system namespaces; **Expand all** and **Collapse all** last for that visit only.
- Paged Azure reads whose next-page link names port 443 (API Management's API and backend lists) were refused by the
  read-only guard as another host; `management.azure.com:443` is accepted now, any other port still isn't.
- Investigate: API Management services without an App Insights logger showed as checkboxes that couldn't be ticked.
  The line now splits them by what a request can use: spans to tick, gateway logs in a workspace (step 4's
  **Gateway logs**), or nothing readable.
- Investigate and Triage's *App Insights: failure spikes* measured only the first 50 components A–Z, so on a big scope
  every busy one could be left out. Every component is measured now; Investigate shows the list at once and fills it
  in, 25 components at a time, re-sorting as numbers arrive.
- AKS OOMKilled counted kills from any time: a pod reports OOMKilled as its last state until it stops again, so a
  kill from months ago showed in *last 24 h*. The look back now counts kills by when they happened.
- Investigate: **Look back** never changed step 1, which is always the last hour. There is now one Look back at the
  top for steps 2 to 4 and Search logs, a *Showing:* line saying what each step covers, step 1's heading says *last
  hour, always*, and step 2's heading shows the window in use.
- AKS Workloads: with no Container Insights the notice said *no data in the last 30 minutes* under a Look back of 30
  days. It now says Container Insights isn't sending for this cluster (checked over the last 30 minutes).
- App Insights queries (Investigate, a resource's Application Insights tab) may take 90 seconds instead of 30: a first
  query over 30 days of a busy component timed out. Other Azure reads keep 30 seconds.
- Investigate step 2 said "✓ No failed requests" (or exceptions, dependency calls) under a read that had just failed,
  e.g. timed out: the all-clear now shows only when every read worked, and a failed section has its own **Try
  again** button that reads only that section again.
- Application Insights (a resource's tab, Investigate): a few failures among many requests read as **0%** (220 of
  671,061 rounded to 0.0); they now read *under 0.1%*. Durations past a second show in seconds, past a minute in
  minutes and seconds (91,136 ms is *1 min 31 s*), and still sort by their value. The same in Investigate: its
  share of 5xx in scope and the request timeline's offsets.
- The **Last 24 h** sparkline (Investigate, a resource's Application Insights tab) was red even with no failures in the
  last hour, and drawn against its own peak with no number. It's grey now, with its peak beside it; the newest point
  turns red only when the last hour had failures.
- About's PyPI numbers on machines behind a company proxy that inspects HTTPS: HTTPS is now checked against the
  operating system's trusted certificates (`truststore`), as the browser does, so the company's root certificate is
  trusted.
- Access audit at 850 px wide scrolled sideways; its tables now scroll inside their box.
- Refresh access (top menu) keeps the scope you're using and reloads the page you're on. Before, it applied
  Settings → Open with again (so a changed Open with replaced your scope), and only reloaded Triage or the resource
  open in Browse, so on Settings and other pages nothing changed, or it jumped to Browse.
- About: when PyPI or pypistats.org can't be reached, it says why Python couldn't (an HTTPS certificate it doesn't
  trust, as behind a company proxy that inspects HTTPS; the proxy; a timeout; DNS). A browser on the same machine can
  still open the page, because it has its own certificates and proxy settings.

## [1.1.2] - 2026-11-18

### Added

- Security → Exposure: Service Bus and Event Hubs namespaces and SQL servers with public access are judged by their
  firewall rules (one read each, in parallel, only on Security and a resource's Overview, not Triage) instead of
  "firewall rules aren't read here". A namespace whose default action is Allow is open even with rules stored
  (Azure keeps them but doesn't apply them); a SQL rule for every address is a warning, *Allow Azure services* is named.
- AI Search is judged by its IP rules; Recovery Services vaults say they have no IP firewall; Arc private link
  scopes are no longer listed (they aren't endpoints).
- **A new version is out**: an installed copy (pip, pipx or brew) asks PyPI every 6 hours; a newer release puts a dot
  on the account button and a line in its menu, and About gives the upgrade command for how it was installed
  (`brew upgrade`, `pipx upgrade` or `pip install -U`, from where its Python lives) and links to the release notes.
  **Not now** hides the dot until the next version (per browser). A checkout never asks. Setting `updates.check`
  (on); copies older than this one can't tell.
- About → **On PyPI**: the latest release (and "you have …" when it's newer than yours), downloads for the last day,
  week and month and in all (pypistats.org, without mirrors), with links to the project page and pypistats. Three
  public GETs, guarded to those URLs, only when About opens; kept 6 hours (a failure 10 minutes), **Read again**
  reads now. About's "Stays on your machine" now names the public pages the console reads.
- Diagnostics: for a type without detectors (SQL databases, say) or whose detectors API doesn't answer (Storage), the
  tab shows Microsoft's troubleshooting guides: service, then problem type, as in the portal's form, then that
  problem's self-help guides, read on the page, and its solutions and checks, listed with the portal link (Microsoft
  opens those by creating a Help resource, a write). Tenant-level reads of Microsoft.Support and Microsoft.Help, kept for a day.

### Changed

- Graph and a group's Table: **Minimize** in the bar folds it to that bar (room for the tabs below); **Show graph** /
  **Show table** brings it back. Each view keeps its own choice until a reload; a folded panel is outlined and
  tinted in the accent colour and says it's minimized.
- Browse → a group's page: each type tile opens just that type (or the types behind "other" / "supporting") in the
  tree on the left, the others folded.
- Diagnostics: a type whose detectors API times out or answers 5xx (Storage, Event Hubs, Service Bus, Container
  Registry: 503 after ~41 s on every API version) counts as having no detectors, instead of "didn't answer, tries
  again in 15 minutes", which never came true. A 401 is still named.
- Scope bar: the tag filter's key and value pickers show at most 32 characters (the full text on hover) and stay
  18em wide, like the Cost view's tag picker; a long tag key no longer stretches the list across the screen.
- Subscriptions picker: with a filter typed, **All shown (N)** ticks just the subscriptions it shows (keeping the
  others ticked) and **Clear shown** unticks just those; with no filter they work on every subscription as before.

- Graph: a group is a diagram drawn by the console (`core/diagram.py`, inline SVG): bands by role (Ingress,
  Compute, Hosting, Data & messaging, Identity & secrets, Observability, Network), each box near what it links to,
  right-angle connectors with lanes for long jumps, Azure's icons (`healthconsole/diagram_icons`), a health colour and
  dot per box, names cut in the middle. Drawn at 100% in a taller, scrolling box with zoom, Fit, full screen and
  **Open in new tab**; click a box for its details. Hovering or clicking a box lights its connectors and what they
  reach and fades the rest (also in the new tab). An identity one resource signs in as folds into it as 🔑 with its
  role arrows starting there (an AKS cluster's AcrPull on its registry is one arrow); unused identities sit in a small
  row; container registries are drawn with Hosting; a legend explains the marks; boxes sit near what they link to
  in both directions. A single resource's dependencies are laid out by ELK's layered
  layout (bundled, `static/vendor`), left to right.
- Graph: role assignments are drawn as dashed amber arrows, from an identity (or the resource that signs in as it) to
  a resource it holds a role on, labelled with the role, e.g. an AKS kubelet identity's AcrPull on its registry. One
  Resource Graph query per check; roles on a whole group or subscription aren't drawn.
- Graph: plumbing is left out unless it joins two other resources (network interfaces, private endpoints, Event Grid
  system topics, API connections, autoscale settings, registry replications; links to the Network band don't count);
  a private endpoint shows as 🔒 on what it serves and an AKS cluster's node pools as +N on it; anything critical or
  warning is always drawn; a line names what was left out, with **Show everything**. On an 81-resource group: 34
  boxes. The Table, exports and Browse still list every resource.
- A group's summary lists its workloads first, by role (compute, hosting, data…, the diagram's bands) then by count,
  up to 8 types; network interfaces, private endpoints, system topics and the like share one "supporting" tile at the
  end (hover lists them).
- A group's summary offers **Show last check** (its kept check, without checking again) beside **Check again**.

- Diagram: a filter box lights the boxes whose name or type matches every word typed, with what they connect to,
  and scrolls to the first; it uses search's type names, so "k8s" finds an AKS cluster. In the new tab too.
- A group check opens on Table each time (Graph with `graph.auto`); the Table/Graph choice is no longer remembered.
- Diagram: connectors run along the gaps between boxes on a grid, so none passes behind a box (no side lanes);
  **Problems** lights every critical or warning box and what it connects to; a problem box shows its worst signal on
  a third line, the hover text up to three; connector labels sit beside the arrow into a box, the role only (the
  identity it goes through is in the hover text).
- A single resource's dependencies are the same diagram (bands, icons, focus, the resource outlined) and include
  what its identities hold a role on, e.g. an AKS cluster's registry. Cytoscape and ELK are no longer bundled.
- Roles held on a whole group, subscription or management group are listed in the box's hover text and in the
  resource's Overview (**Roles it holds**, with roles on resources and which identity holds them).
- The printable report draws the same diagram (PDF and Markdown keep their simpler graph).
- Security → Exposure: API Management is judged by its virtual network mode, Data Explorer (Kusto) by its allowed IP
  ranges, Synapse by its firewall rules (read like SQL's); Databricks and Data Factory say they have no IP firewall
  in ARM instead of "not read". Measured: "not read" went from 38 to 8 resources.

### Fixed

- Overview → Needs attention: a monitoring tool's entity in critical or warning with no matched open issue (New
  Relic's alert state on the entity itself) is listed, as Triage's alerting card already did; it said "Nothing needs
  attention" before. The tool's tab badge counts it too. An entity an open issue already covers (by guid, or New
  Relic's entity for the issue itself, same name) isn't listed twice.
- ServiceNow → **OAuth sign-in** is now offered in Settings (it was hidden). On SSO instances that block basic auth
  over the REST API, pick *OAuth: sign in with your own ServiceNow login*, enter the Application Registry client ID
  and secret, Save, then **Sign in with ServiceNow**: the browser does the login (MFA included) and the console keeps
  a refresh token. One app registration by an admin, then every user self-serves; the backend already existed. The
  app's **Scope Restriction** must be **Broadly scoped** (the default Securely scoped issues a token that 403s every
  table, even as admin), and its Redirect URL must match the console's host:port exactly. See the README.
- ServiceNow and monitoring matches: a name glued to more text by an underscore (`my-rg_prod query result…`, a
  condition name pasted into the incident) matches the resource; the whole word is still tried for names with `_`.
- Graph and Dependencies: a nested resource is linked to its parent by its ID ("part of"), so a SQL database whose
  `managedBy` is empty is no longer drawn alone; a parent's Dependencies list its children.
- A resource group check stopped at `graph.max_nodes` (60) resources and dropped the rest from the Table and the
  graph, in type order (storage accounts and scale sets went first), saying so only in Notes. It now reads every
  resource in the group; `max_nodes` limits only what's added from outside it.
- Security → Exposure & configuration showed at most 1,000 resources with findings, a different 1,000 each time,
  and didn't say so: a Resource Graph query ending in `take` gets no next page. The queries now page up to the
  10,000 cap, and a query cut that way is an error instead of a silent cut.

## [1.1.1] - 2026-11-16

### Changed

- README: Homebrew is the recommended install on macOS, with when to use brew, pipx or pip, and how to remove
  everything (settings, cache, Keychain secrets) for a fresh start.
- README: Prerequisites per OS (Azure CLI, Python 3.11+, pipx on macOS, Windows and Linux), pipx as the way for
  Windows and Linux (not tested there yet), and Uninstall and Remove everything for each OS.
- `serve` no longer prints a line for every page request; `-v` shows them again. Warnings and errors still show.

### Fixed

- Homebrew: the formula no longer depends on `azure-cli`, which Homebrew moved to a cask (a formula can't depend
  on one), so `brew install` failed. Install it with `brew install --cask azure-cli`; the formula's notes say so.
- pipx/pip on the newest Python (3.15 on Windows): the install failed building PyYAML, which has no ready-built
  package for it yet. PyYAML is gone; every YAML file is read and written with ruamel.yaml in pure Python
  (`core/yamlio.py`), with the same rules as before (`yes`/`on` are booleans). Files are now read as UTF-8 on every OS.

### Removed

- Chocolatey and the Windows executable: never published. `packaging/chocolatey/`, `scripts/build.py`,
  `scripts/launcher.py` and the `build` (PyInstaller) extra are gone; Windows users install with pipx.
- A stray file named `0` at the repo root, left by a shell redirect.

## [1.1.0] - 2026-11-16

### Security

- **The console's page and API need your key.** The command prints (and with `--open`, opens) an address carrying
  it; it becomes a private cookie for 30 days and the address is cleaned at once, so after opening it once per
  browser `http://127.0.0.1:8765` works as before, restarts included. Another user or program reaching 127.0.0.1 gets
  nothing (before, the loopback and JSON checks were the only guard). The key is in `cache_dir/launch-key` (0600).
- Redirects are no longer followed blindly: every client follows one only for a read, and only after its own host and
  path checks allow the new address; a redirect answering anything else (the ServiceNow OAuth token call) is refused.
- Test connection sends saved or environment secrets only to the instance they were saved for; testing another
  instance needs its secrets typed on the form.
- Kubernetes requests go only to the cluster's own server over https; a kubeconfig context with an http server is
  skipped with its reason.
- CSV exports can't carry a live spreadsheet formula: text starting with `=`, `+`, `-` or `@` gets a leading `'`;
  numbers stay numbers.
- An alert rule's dimension values are quoted safely in the metric filter *Is this alert right?* reads, and a dimension
  name that could carry filter syntax is refused.
- Settings, their backup and the watchlist are written readable by you only (0600) whatever your umask; a symlink or a
  non-file at those paths is refused rather than written through; a cache folder others could write to loses that.

### Fixed

- **Is this alert right?** on New Relic failed on every condition with "syntax error before:": the condition lookup
  was missing a closing brace. A test now checks every NerdGraph query the console builds.
- **Is this alert right?** on New Relic now reads the condition's own window (several queries when 366 buckets
  aren't enough) instead of hourly buckets, so short spikes count. A `rate()` over a level (`rate(latest(…), 1
  minute)`) is scaled to the window when a bigger bucket is used. Before, such a rule read about 12× too low and
  showed "never true" while its issue was open. The function is found when the query starts with `FROM` too.
- Last week's value is the nearest bucket within one bucket when the exact one is empty.
- A failed history query says the NRQL it sent.
- The New Relic tab showed "Can't find variable: kind" when it had an open issue.
- The Cost view could finish while a subscription's last month was still being read, leaving its comparison at
  *reading…* until a reload; it now finishes once last month is in too (refused or failed subscriptions don't hold it).
- A change under 1% read "−0%"; it now shows one decimal (−0.3%), and 0% when nothing moved.
- Cost grouped by tag counted only the groups with costs ("1 group" for a value with two); it now counts every group
  with the value, and says how many had costs.
- A resource's Overview showed the same New Relic or ServiceNow item up to three times. Now it's shown once: an
  urgent one in Needs attention (labelled "New Relic issue" or "ServiceNow incident"), and Recent events and Open
  elsewhere leave it out; Open elsewhere says how many each tool has in Needs attention and lists only the rest.
- A New Relic issue from a query condition (its entity is "Metric query", with no ID) didn't show on the resource
  it's about, so it couldn't be checked there. Its condition name and title are now matched too, by full distinctive
  name or Azure ID only.
- *Is this alert right?* names `filter(max(…), WHERE …)` as a max.

### Changed

- **Cost compares like with like.** This month is compared with the same days of last month (Nov 1–16 against Oct
  1–16), on the Cost view, Summary and the Cost card. The Cost view's **Last month** column shows all of last month,
  with this month's change against the same days under it.
- **Purchases are kept apart from usage.** A purchase (a reservation's monthly payment, billed on one day outside any
  resource group) counts in This month, but not in the 7-day change or the spikes, so a payment no longer reads as a
  spike and then a −100% fall. Where the month is heading counts each purchase once, and expects last month's later
  ones again.
- **A shorter Cost view:** this month, last month, the last 30 and 7 days, and spikes. Costs outside any resource group
  are named **Subscription-level charges** (hover for what they are). The Spike column is gone: the Spikes card lists
  them, and a row with one has a ⚠ that names it on hover.
- **The cost store keeps cost by charge type**, so it's read again once after updating. The scope in use is read
  first, last month included; until a subscription's last month is in, its comparison says *reading…*, not 0.

### Added

- **Summary's Cost card reads at a glance:** how many subscriptions it covers (and how many aren't readable) first,
  then one labelled line each for this month (against the same days last month), where the month is heading (against
  last month), the last 7 days and the spikes (named); the biggest subscriptions under a heading; budgets list only
  those that need attention. The Cost view's header says how many subscriptions its figures cover. Every cost chart
  draws today, still filling in, lighter and labelled "today, so far".
- **Cost view subscription filter:** with several subscriptions in scope, pick one to narrow the counters, spikes and
  table to it (Summary keeps the whole scope).
- **Amortized cost:** an Actual / Amortized switch on the Cost view (remembered), used by every cost page.
  Amortized spreads reservations and savings plans over their days and charges them to the resources that use them;
  it's kept in a store of its own, read the first time it's picked.
- **Logs** finds Azure diagnostic logs forwarded to New Relic with no entity: lines whose `resourceId` is the
  resource's Azure ID, in any case. A tick box in the log panel, on by default, includes them; untick it to leave
  them out. An Alerts row's
  **Logs** reads the Azure resources the row matched.
- **Open New Relic ↗** and **Open ServiceNow ↗** on the New Relic and ServiceNow tabs, and on a resource's tabs for
  them: the connection's own console (on its region) or instance, in a new tab.
- More links to the tools themselves: a New Relic issue's title opens New Relic's own link for it (the condition's
  query charted around when it fired), so an issue with no entity has a link too; *Is this alert right?* links the
  rule in its tool (the condition in New Relic and its runbook, or the alert rule in the Azure portal); each list on
  the ServiceNow tab opens in ServiceNow with the very query the console sent, read with your own access there; a
  resource's ServiceNow tab links each record's configuration item to its CMDB record.

## [1.0.0] - 2026-11-16

1.0.0 is the first release meant for teams. It turns the console from a health checker into an on-call workspace:
end-to-end request tracing (**Investigate**), a **Security** view, **Cost** kept on disk, role-based **Personas** with a
one-page **Summary**, a wider **Azure service status** on Triage, and **Is this alert right?**, which checks any alert
against the history of what it watches. It also reworks the layout and navigation, makes slow Azure reads stop holding
up the page, and was tested end to end, live, before release. Everything stays read-only and uses the viewer's own
access. (It was developed as 0.6.0, which was never released.)

### Highlights

- **Is this alert right?** For an Azure metric alert or a New Relic condition: how much of the last week the rule was
  true, now against last week and against the usual, and a verdict whose rule and setting are shown with it. Tells a
  new problem from a threshold set inside normal values, for any resource and any source that can give its rule.
- **Investigate:** follow one failing request end to end, across API Management, the app, its dependencies and the
  pod that served it, and copy a ready-made summary into the incident.
- **Security:** exposure and configuration checks across every resource in scope, with Vulnerabilities alongside.
- **Cost:** subscription, resource group and resource costs in Browse, a Cost view across the scope, and a list of
  resources billed while idle.
- **Personas and Summary:** Manager, SRE, DevOps and Security views of the same data, and a short summary to copy
  into a status update.
- **Azure service status:** Azure-wide outages from the public status page, together with your subscriptions'
  incidents, maintenance and advisories.
- **Faster pages:** costs are kept on disk and answered in milliseconds, a resource's health shows in seconds, a read Azure throttles stops waiting after 20 s, and a read
  your access can't make returns at once.

### Public release

- **Open source** under the MIT license, on GitHub (`RafaelSonego/azure-health-console`).
- **Install with Homebrew** (`brew install rafaelsonego/tools/azure-health-console`), **Chocolatey**
  (`choco install azure-health-console`) or **pipx from PyPI** (`pipx install azure-health-console`); the Windows
  executable and checksums are attached to each GitHub release.
- `azure-health-console --version`.

### Upgrade notes

- **Favourites and default tag filters become saved scopes.** Existing configs keep working: the old keys show up as
  a saved scope called *Favourites* until **Move them into saved scopes** (on Triage, in Settings or in the Saved
  scopes menu) rewrites them. Moving keeps a `.bak` of the config file and its comments. `triage.scope` is replaced by
  the tenant's `open_with` (**Settings → General → Open with**: nothing, every subscription, or a saved scope). No
  saved scope can be called `none` or `all`.
- **New settings:** `persona` (the persona to open with), `personas:` (define or override personas),
  `triage.azure_status_feed` (on by default), `cache_dir` (where costs are kept, `~/.cache/azure-health-console`) and
  `alert_check.*` (the limits behind *Is this alert right?*'s verdicts; README → Is this alert right?) and
  `summary.*` (items per card, Readiness's quick checks, the budget warning share, what What changed compares with
  and how long summaries are kept). A persona can take a `summary` list of cards.
- **New outbound requests,** both listed in `AZURE-CALLS.md`:
  - Cost Management's query, the fourth read-only `POST` the guard allows. It runs only when a cost page is opened.
  - The public Azure status feed (`azure.status.microsoft`): no token and nothing about the viewer is sent. Turn it
    off with `triage.azure_status_feed: false`.
- **Signing in from the page** now passes `--allow-no-subscriptions` to `az login`, so accounts without a
  subscription (a personal tenant, say) can sign in.

### Added

**Is this alert right?**
- A button under a fired Azure metric alert (a resource's Needs attention) and under every open New Relic issue (the
  New Relic tab, and a resource's Needs attention). It reads the alert's rule and the last `alert_check.days` (7) of
  what the rule watches, then shows: how many buckets the rule was true in, now against the same time last week,
  the usual (median) value and the threshold against it, a chart with the threshold, and verdicts (*not new*,
  *unusual*, *rare and cleared*, *higher or lower than last week*), each with its numbers, its rule and the setting
  that sets it. *How it was read* shows the rule as the source defines it, the query sent and any scaling; **Copy**
  puts the whole check in a ticket.
- Tool-agnostic: Azure Monitor and New Relic both implement one interface (`AlertHistory`: the rule, and its
  history), and the arithmetic is the same for both. A source that can't answer is named on the page.
- New Relic: the condition is found by name in the issue's account (its issues don't carry a condition ID); when
  several share the name, the check says so rather than guessing.
- `azure-health-console alert-check` runs the same check from a terminal.
- Measured live: 1 to 1.5 s per Azure alert. Runs only when clicked, and is kept 15 minutes.

**Investigate (new view)**
- Step 1 lists every Application Insights component in scope, worst first. Each row shows its last hour against the
  same hour last week, a 24-hour trend of failed requests, and its server errors (5xx) with their share of all 5xx
  in scope.
- Step 2 shows the failing endpoints, exceptions by type, failing dependencies and recent changes to the component,
  its apps and its gateways.
- **Follow** a request (or paste an operation ID) to see every span, dependency, exception (with its stack) and log
  line of that request, nested under its parent. When API Management logs to Application Insights, the gateway span
  is shown on top.
- **Gateway logs** shows the gateway's rows in a Log Analytics workspace. **Pod** finds the AKS pod that served the
  request and shows its state, its logs around that minute, warning events and the cluster's recent changes.
  **Search logs** searches a component's logs and exceptions.
- **Copy for incident** copies a plain-text summary for the ticket. **Refresh** rereads every open step, and every
  query is shown as KQL.
- Opens from a failing operation on a resource's Application Insights tab. Web Apps, Function Apps and API Management
  services get that tab with the same *Last hour* line.

**Security (new view)**
- *Exposure & configuration* checks every resource in scope by setting:
  - open to the internet: public network access with no firewall, open AKS API servers, anonymous blob access,
    inbound NSG rules (risky ports flagged), public IPs;
  - keys used instead of Entra ID: local auth, shared keys, admin users, SQL logins;
  - TLS below 1.2 or HTTP allowed;
  - Key Vault purge protection;
  - Web App and SCM (Kudu) access restrictions.
- Each finding says what to do and who changed the setting in the last 14 days. Findings are grouped by resource
  type, or listed one per row.
- Vulnerabilities moved here as the second tab, and old links still work. A resource's Overview gets a Security card,
  Browse marks public resources, and Triage's *Exposed to the internet* card matches this view.

**Cost**
- In Browse:
  - Subscriptions and resource groups get a **Cost** card: month to date against last month by the same day, the
    projected month, 30 days by day, cost by service, the top groups or resources, and budgets.
  - Resources get a **Cost** tab.
- **Cost** view across the scope: read as a background job that fills in as it goes. Group by subscription, resource
  group or tag, sort by spend or by the biggest weekly change, see spikes, and export to Markdown or CSV.
- **Billed while idle:** resources that are billed while doing nothing, grouped by kind, with what to do about each.
- **Cost store:** every subscription's costs are read once and kept on disk (`cache_dir`, one file per tenant and
  account, readable only by you), so subscriptions, resource groups, Summary and the Cost view answer in milliseconds
  instead of asking Azure each time. The first read runs in the background once a cost page is opened: the scope in
  use first, every subscription's last 30 days before the rest. After 6 hours only the last 3 days are reread, and
  **Clear cached data** (account menu) forgets everything. The page says what's happening: a card read for the
  first time says so (5–15 s, then instant), a card updated by Refresh says "updated just now", a Cost view Refresh
  counts the subscriptions actually reread with the time left, and figures older than 6 hours say they're being
  updated in the background.
- Cost is read only once a cost page is opened, never by Triage or a timer. A missing cost role is named.

**Personas and Summary**
- **Personas** (View as, top right): Manager / lead, SRE / on-call, DevOps / platform, Security and Everything. Each
  persona sets the home page, which views lead the menu, the order of Triage cards and resource tabs, and how much
  detail is shown. It never changes what you can read. The persona is picked on first run or set in Settings, and a
  team can define its own.
- **Summary:** each view's headline for the scope in use, written for someone who won't open the views:
  - A **status line**, one colour per card, also the first line of **Copy summary**. Clicking a chip outlines its
    card for a moment (scrolling to it when needed) and keeps the chip marked.
  - **Problems now** with the worst items, each one opening the resource.
  - **What changed** since the summary from at least a day ago: new or worse, and resolved, per card. Summaries are
    kept on this machine for a week, readable only by you.
  - **Cost:** where the month is heading at its rate so far against last month, 30 days by day, and every budget in
    scope (spent and forecast). A 7-day change that includes charges booked on the 1st of the month says so.
  - **Security:** a tile per area, the first warnings, and Defender's vulnerability totals with the resources to fix
    first.
  - **Readiness:** its quick checks run on their own (no Kubernetes or Key Vault reads), or the last full report.
  - The persona picks the cards and their order (`summary` in `personas:`); Manager swaps Your access for What
    changed.

**ServiceNow incidents**
- Incidents are read a page at a time up to **Incidents: most records** (`incident_max_records`, 2,000; per
  connection), instead of one read of 500. Measured on a large instance: 4.9 s instead of 1.9 s, and every P1–P3
  incident the account can see, where 500 left most of them out. The tab says when the cap is reached and how many
  of the incidents read ServiceNow's read rules hid from the account.

**ServiceNow changes**
- Changes cover the last 30 days (closed, with their outcome), in progress, past their window, scheduled in the next
  14 days, and open with no dates; both spans are per connection (`change_history_days`, `change_ahead_days`).
  ServiceNow filters to the span itself, and changes are read a page at a time (four pages at once) up to
  `change_max_records` (5,000); the tab says "Only 5,000 of 7,812 closed changes were read" when that's reached.
  Closed changes are kept for 15 minutes, open ones for a minute.
  Triage's card is **ServiceNow: changes** over that span (it showed only changes in progress).
- A change names Azure resources through its **affected CIs** (`task_ci`) and its **change tasks** (`change_task`) as
  well as its own fields, and through more of them (`change_match_fields`: justification, implementation, backout
  and test plans, business service). The ServiceNow tab lists each change's affected CIs and tasks, and a resource
  chip says where it was found. An affected CI with the resource's Azure ID counts as the CMDB mapping it.

**Triage and alerts**
- **Azure service status** (replaces the Service Health card):
  - Azure-wide outages from the public status page come first. The card also shows your subscriptions' incidents,
    planned maintenance, security advisories, incidents resolved in the last 24 h, and a count of health advisories.
  - Each line links to Service Health in the portal. A line under the card's description says what the public feed
    showed and when it was read.
  - Links to the public Azure status page and to Microsoft 365 service health sit under the card. The console
    doesn't read Microsoft 365 health, because the Azure CLI's sign-in can't.
- Fired alerts are explained in words, for example "Average CapacityUnits was 92.3, alert when > 80 (over 5 min)",
  with links to the alert, its rule and, for log alerts, the query results.
- A problem that changed recently shows what changed and who changed it.

**Access**
- **My access** lists the Azure roles you hold now, as well as the ones you can activate.
- **Your access here** says what you can do ("read everything · change some things · can't manage access"), and
  which PIM role to activate for more.
- **Check someone's access** has the same layout. Roles are grouped by subscription on both tabs.

**Navigation and lists**
- Every table sorts by its headers. Long lists show 100 rows, then *show more*, and large tables get a filter.
- **Back and Forward** move between views and tabs, and **Copy link** includes the open resource and tab.
- Links to the Azure portal (↗) appear next to resource names across Triage, Security, Vulnerabilities and
  Investigate.
- **Sign in / out** to another tenant or account. The tenant menu lists every tenant the Azure CLI is signed in to.
- Every view says how old its data is. A notice appears when a background read finishes while you're elsewhere.
- New Relic: Query starts from an entity or app name, shows the exact NRQL before it runs, and can **Load older**
  logs.
- Browse: a group's type headings sort **busiest first** or **by service**. By service keeps related types together
  (SQL Server before SQL Database, App Service plan beside Web App, a VM beside its disks and extensions). The browser
  remembers the choice.

### Changed

**Layout**
- New look: a dark header, a views band, a scope strip, and content cards on a canvas, in light and dark themes. The
  alerts bar sits at the very top of the page.
- The layout follows the window size. The header and menus wrap, and Browse fills the height, stacking below 900 px.
- Refresh access, Sign in / out, the theme and About moved into an account menu under your name.

**Browse**
- The filter finds resources by name or type across the whole scope.
- Resources fold under one heading per type, busiest first. Alert rules and similar resources are listed last.
- Each group's last check is kept when you come back to it. The breadcrumb opens the group and subscription pages.

**Resource pages**
- A resource's Overview leads with *Needs attention*, then the last 24 hours of events with their days.

**Scope bar**
- The Scope bar labels each control and names what's in the scope. It also shows how many groups a tag filter hides,
  and **Clear filters** resets the filters.

**Triage**
- Cards with something to show come first, including cards that load late.
- Triage's Recent changes card was folded into the problems it explains.

**ServiceNow**
- ServiceNow shows changes from the last 30 days, including closed ones with their outcome.

**Speed**
- A resource's health shows in 3–6 s, while Azure's detectors fill in afterwards.
- Access and the Activity Log read in parallel. Secrets scans only when opened.
- A read shown on screen stops waiting on Azure throttling after 20 s and says when to try again.
- A refused read (403) is remembered for 5 minutes, and an unreachable cluster for 2, so reopening them is instant.
  **Refresh access** asks again.
- **Refresh** always reads Azure afresh instead of a cached answer from the last minute.
- Buttons use one word per action: **Refresh**, **Check again**.

### Changed (ServiceNow sign-in)

- Settings offers only **Username and password** for a new or changed ServiceNow connection. The OAuth sign-ins need
  an OAuth app on the instance, so they're hidden for now; one already saved keeps working.

### Removed

- Favourite subscriptions and resource groups, and default tag filters (replaced by saved scopes; see Upgrade notes).
- Triage's *Recent changes* card (its information now sits on the problems it explains).

### Fixed

**Alerts and times**
- A resource's **Needs attention** said "✓ Nothing needs attention" while a monitoring tool or ServiceNow had an
  alert open on it. Their open alerts are listed there now (with *Is this alert right?*), and the line reads
  *Azure's own signals: nothing needs attention*.
- Times written into item text (fired alerts, Service Health, "Checked …") were in UTC while the rest of the page used
  your local time. They now read in local time, with the UTC original on hover; exports keep UTC.

**Sign-in and access**
- Signing in from the page with an account that has no subscription appeared to work, but every read then failed.
- Signing out while a read was running showed the Azure CLI's error text instead of the sign-in screen.
- In a tenant without Entra ID P2, My access showed no roles. Roles you already hold are no longer offered as
  "eligible".
- A missing cost role read as a bad sign-in.

**Page responsiveness and links**
- The page stayed locked for up to 25 s after opening a resource while Azure's detectors ran.
- Clicking a group check's row seemed to do nothing, because its details opened off screen.
- The breadcrumb's group link did nothing.
- Cost lines and pod results looked clickable but weren't.

**Scope and settings**
- Apply right after changing subscriptions could apply the previous selection's resource groups.
- Browse could get stuck on "Loading resource groups…".
- Investigate ignored a new scope until the view was reopened.
- A new saved scope was missing from Settings → Alerts until the next alert check.
- Saving a scope named `all` or `none` (reserved for Open with) seemed to do nothing; the name prompt now says why
  and suggests another.

**Investigate and integrations**
- Investigate's queries failed on real Application Insights components (reserved column names).
- Search logs didn't say it needs a component first.
- New Relic's partition list stayed empty or stale.
- "Gateway logs" was offered for API Management services with no gateway logs.

**Display**
- Times showed "NaN h NaN min ago" on Application Insights, ServiceNow and monitoring tabs.
- The **logs** buttons on AKS Workloads didn't appear.
- Failed pods were only counted; they're now listed with their reason.
- The header, settings rows and Browse's pane overflowed in narrow windows or with long names.
- After an update, the browser could keep an old script or stylesheet.
- A card's list could stop scrolling mid-line, cutting text.
- A refused request showed "400 BAD REQUEST" instead of the reason.
- Cost's tiles put the currency on a line of its own, and on a zoomed or narrow page the amount ran past the tile.
  The figure now stays on one line, shrinks with its tile, and shows the currency as a small prefix.
- Settings in a mid-width window (about 760–1000 px) squeezed each setting's help into a column one letter wide;
  the help now moves under its control when the pane is narrow.
- The Cost and Vulnerabilities headers could split their Export buttons and Refresh across two lines.
- Settings listed *Is this alert right?*'s settings under Files; they're under Thresholds now.
- A Summary item could open a page that didn't show it: a vulnerable resource opened on Overview, whose Security card
  said "✓ Nothing in its settings". Each item now opens where its finding is listed (a vulnerable resource on its
  Vulnerabilities tab, a Readiness finding on Readiness, which shows Summary's quick report), and Overview's Security
  card gives the resource's vulnerability totals with a link to the tab.
- A resource's Vulnerabilities tab counted the findings it listed (at most 300) instead of all of them; it now gives
  the total and says the list is the highest CVSS.
- Overview's Recent events could draw a status over its time ("Yesterday 03:03 PM").
- A ServiceNow instance that stopped answering (a developer instance asleep or reclaimed answers 500 with a web
  page) looked like an empty one: the ServiceNow tab, the Triage cards and a resource's ServiceNow tab said "✓ Nothing"
  while each table's error sat in grey text. It's now one notice everywhere, "ServiceNow (…) isn't answering (500
  Internal Server Error)", with the hint that a developer instance sleeps, and Test connection says the same. A single
  table that can't be read is a warning in its place, never followed by a ✓.
- ServiceNow changes were read at most 500 at a time, without saying so: on a busy instance the newest 500 closed
  changes hid the rest, and open changes were read oldest first, so long-forgotten open ones could push current ones
  out. Closed changes were also picked by planned start, which can be empty; they're now picked by when they closed.
- An account that ServiceNow's read rules keep from seeing a table's records looked like an empty table: ServiceNow
  counts the matches before its read rules, then returns no rows, so the tabs said "✓ No changes" and Test connection
  said "readable". It's now "ServiceNow has 7,511 matching change_request records but shows none to <account>…", with
  the roles that would allow it, on the tab and in Test connection, and once for the whole connection when no table
  is readable. Some rows hidden is said too ("read rules hid 4,100 of 6,363"). A fully hidden table is judged on its
  first few pages and remembered for 15 minutes, so it doesn't cost a full read each time. "Only N of M were read"
  now appears only when the cap was reached. README → Permissions lists what a ServiceNow account needs.
- A personal Microsoft account (or a guest from another directory) was named `live.com#me@example.com` in the top
  bar, reports and the CLI; it's now just the address.
- On Python 3.11 the console failed to start: one line used syntax only Python 3.12 accepts. The tests now also pass
  on 3.11, the oldest version supported.

**Found by the release's end-to-end test** (every view, tab and route, live and read-only, on a large tenant)
- Opening a resource that no longer exists in Azure, though Resource Graph still lists it, said "✓ Nothing needs
  attention" and its recent events spun forever. It now says the resource can't be read and may no longer exist.
- A Key Vault was listed twice each time its page opened (the same path in two letter cases missed the cache, now
  case-insensitive for every Azure read), and a vault with thousands of secrets never finished. Its page now reads the
  first 1,000 of each list and says when there are more; Secrets & certificates still reads them all.
- When Azure answered with a web page instead of an error (a gateway's 502 page), the page printed its HTML. It now
  names the page by its title.
- PIM's **Activate in the portal** links had no tenant, so with two tenants signed in the portal could open PIM in the
  other one.
- Narrow windows: the Settings paths, the "as of" line, Triage's cards and wide tables pushed the page sideways at
  390–1024 px. They now wrap or scroll inside their own box.
- Snoozing an alert rule by a name that doesn't exist reported success. It now says nothing was snoozed.
- The browser asked for a site icon on every page load and got a 404; the page now has one.

### Known issues

- **Is this alert right? doesn't read everything yet:** Azure log alert rules, New Relic APM and infrastructure
  conditions, and other monitoring tools say they can't be checked. The New Relic part was built from New Relic's
  documentation and tested with recorded answers; its first live run is on the release checklist.
- **The cost store's first read is limited by Azure.** About 20 subscriptions a minute for their last 30 days, then about
  as long for the rest, in the background; while it runs, a resource's Cost tab can be told to try again in a few
  seconds. A billing-account query (one query for every subscription) would remove the wait but isn't used yet.
- **Azure's detectors are slow for some types** (Function Apps' Diagnostics about 50 s, one Logic App detector timing
  out at 30 s). The page shows each detector as it answers and the rest of the page doesn't wait.
- **At phone width** the header, menu and Scope bar take most of the first screen; the console is built for desktop.

### Security

- Every outbound request still goes through one guarded client per service, and that client refuses anything but a
  read before sending. The two new requests (Cost Management's query and the public status feed) are allow-listed by
  host, path and method. Tests fail if either guard is loosened.
- *Is this alert right?* adds no new host and no new kind of request: Azure `GET`s (the alert rule, its metric) and
  New Relic queries (a condition search, one NRQL query), which the existing guards already allow; a NerdGraph
  mutation is still refused before it is sent.
- Secrets stay in the OS keychain or `AHC_…` environment variables. Tests never touch the real keychain, Azure or the
  public status feed.

### Internal

- Shared core: one base class or helper per repeated idea (outside-service errors, "connection unavailable"
  answers, browser storage, notices, list sorting), and Investigate behind a trace-source interface that New Relic
  can implement next.
- A test fails if `app.js` declares a top-level name twice, which caused two of the bugs fixed above.
- 529 tests, plus an end-to-end test of every view, tab and route against a live tenant.

## [0.5.0] - 2026-11-10

### Added

- **Sign in from the page** (local console only): **Sign in** runs `az login` (your browser opens), **Use a code
  instead** shows the device code to enter at microsoft.com/devicelogin, with progress, Cancel and what `az login`
  said if it fails. **Sign in again** (top right) does the same for this tenant or your default one, to switch account
  or after activating a PIM group. The command is fixed; only a validated tenant ID or domain is passed in. A hosted
  app never gets these routes.
- **About** (top right, a popup): what the console is and how it works, its version, where your settings and Watchlist are kept, and who made it (Rafael Sonego da Silva, rafaelsonego.com).
- **What each alert check saw**, in one line per rule in Settings → Alerts and in the heartbeat's tooltip: "nothing
  new · tracking 2 red, 4 yellow · 1 open incident". An empty History no longer looks the same as a rule that isn't
  working.

- **Triage auto-refresh and "what's new":** Settings → General → Triage → *Refresh Triage by itself* (off, or every 1, 2,
  5, 10 or 15 minutes; `triage.auto_refresh_minutes`), and the same choice in the Triage header for that tab. It runs
  only while Triage is visible. After any refresh of the same scope, new rows are marked **new** and cards that got
  worse are outlined; Refresh now keeps the cards up while it loads.

- **Vulnerabilities tab:** Microsoft Defender for Cloud's findings for the scope (summary, by resource ranked by
  reachable / running / fixable / CVSS, by software, filters, CVEs), what Defender isn't scanning, and platform checks
  that need no Defender: AKS version support and patches against Azure's list, node image age, App Service and
  Functions runtimes against Azure's end-of-life dates, TLS below 1.2 and plain HTTP. Export to Markdown, CSV or PDF,
  and a Vulnerabilities tab on each resource.
- **Nodes tab on AKS clusters:** each node's pool, VM size, zone, readiness (with the reason), pressure, cordoned state,
  taints, CPU, memory and pods requested and used against what it holds, kubelet and node image versions with the
  image's age, and the pools in total; worst first, filterable, a click for conditions and OS details. Falls back to
  Container Insights' node inventory when the Kubernetes API can't be reached.
- **Your access here** on a resource's Overview, a resource group's summary and a subscription's (click its name in
  Browse): PIM roles active there with time left, standing roles and where they come from (direct or through a
  group), and the PIM roles you could activate there. One `roleAssignments?$filter=assignedTo(<you>)` read.
- **Check pods and detectors on an AKS cluster's Overview:** Triage's AKS check, for that one cluster.
- **Search vulnerabilities** by CVE (an exact match for a full ID), package, resource, container or image, or version,
  with an **only running** filter; a CVE search says where it is and what fixes it, and highlights it in drill-downs.
  Findings without a package name show Defender's title instead of "(unnamed)".
- **Which image a vulnerability is in:** registry findings show their repository and digest (with copy), **find tags**
  asks the registry which tags point at it, and **running image** reads an AKS cluster's pods for the `image:tag` a
  vulnerable container runs. A refusal is an answer: the registry's firewall (VPN needed) or a missing role (AcrPull,
  a Kubernetes read role), with any PIM role that would cover it. The registry is reached through its own allow-list
  (two sign-in POSTs, one manifest GET); Kubernetes gains one read, a namespace's pods.
- **README → Requirements:** what the console needs to run, and for each feature what it needs on top (Defender plans
  for vulnerability findings, Container Insights, connections…) and what you see without it.

### Changed

- **One core for what every feature shares** (no behaviour change beyond the fixes above): every outbound client
  extends `GuardedClient` (one allow-list check before sending, one log line for each request, including Kubernetes,
  Graph, ServiceNow and New Relic, which `--log-calls` now shows too); one `TtlCache` instead of seven hand-written
  caches; one card and item builder; one way to name scopes and roles; in the page, one way to wait for a job and to
  copy text. Tests now check each client refuses before sending, and the suite fails if any allow-list is switched off.
- **Theme switch** (top right: ☀ light, ◐ system, ☾ dark), like rafaelsonego.com: it follows the system theme
  until you pick one, which this browser remembers. The graph and an open chart repaint with it.
- **Tabs and menu items show they're clickable:** on hover the text brightens, a blue tint and a soft underline
  appear (the selected tab keeps the solid one), with a pointer cursor and a visible focus ring for the keyboard.

### Fixed

- **Refresh access now clears everything that depends on your access**, not only PIM and Graph: the scope's inventory,
  ServiceNow and New Relic records, Kubernetes clients, registry tags and reused jobs, so a PIM activation shows at once.
  Reference data (built-in role names, runtime lists, AKS versions, VM sizes) is kept.
- **A refused ServiceNow or New Relic request** is handled like a refused Azure one (it was an unhandled error).
- **The Vulnerabilities tab said "✓ No open findings" where Defender isn't on** (a personal tenant, for example). It now
  says Defender's scanning plans are off, or don't answer at all, and that only the platform checks apply.
- **A resource's Overview cards overflowed** (seen on AKS: "Why it's critical" ran into the next card) when a detail
  held a long name or ID with no spaces. The cards wrap such text now, and each "why" line stops at four lines, with
  the full text on hover and in the Signals table.

## [0.4.0] - 2026-11-09

### Added

- **Alerts** (phase 13a): Settings → Alerts holds rules per tenant (`alert_rules` in config.yaml), each watching a
  saved scope or the Watchlist on an interval (2–30 min; 5 or more for a scope). The server runs them in the
  background, from start and with no page open. A rule alerts on a change only: a status that gets worse, a new red
  resource, a new Service Health event. A bar on every tab shows new alerts until dismissed, a heartbeat and the rules
  that can't run (and why); History keeps 24 hours in memory; browser notifications are optional per rule. A check
  that starts failing raises one alert, and one more when it works again. An alert resolves itself once what it was
  about is back to how it was (leaving the bar, marked resolved in History), with a "Recovered" entry and an optional
  notification per rule (`notify_recovered`).
- **Alerts from ServiceNow and monitoring tools** (phase 13b): scope rules can alert on a new ServiceNow incident at or
  above a priority (`servicenow_priority`, P1–P2 by default) and on a New Relic issue opening, when either names a
  resource in scope by ID or a distinctive name. They use the saved scope's connections and say when it has none.
- **Phase 13c:** Watchlist rules can alert when a metric doubles or halves against last week; **Acknowledge** and
  **Snooze 1 h** per alert; **Snooze 1 h** per rule (still checking, quiet); **Export** of the alert history as
  Markdown, CSV or PDF.

- **Access → Check someone's access:** search the directory as you type and pick a user to see their groups and their
  active and PIM-eligible roles in the scope's subscriptions, with the group each comes through and roles held at
  management groups. Built for few requests: one Resource Graph query for active roles, one ARM read per parent
  management group, one per subscription for eligibility (8 in parallel, asked first above 100), built-in role names
  read once a day. Microsoft Graph's allow-list gains the user search and a user's groups, `GET` only.

### Changed

- **The title "Azure Health Console" goes back to Triage**, keeping the scope; Ctrl/Cmd-click opens a fresh console.
- **Search ranks the scope in use:** exact name, then in scope, then names starting with the text, then favourites,
  with an *in scope* / *outside scope* mark on each result and an **only in scope** toggle. Ranking now happens in the
  query, before the result cap, so a common word can't push an exact match out.
- **The Watchlist's Auto-check is an alert rule** with the Watchlist as its scope, instead of a timer in the page
  stored in the browser. The page offers to set one up from an old Auto-check setting.

### Fixed

- **Settings → Save failed with a 500** when only general settings changed (not favourites or tag filters): the
  tenant ID the page sends with every request was read as the tenant's settings.
- **Diagnostics said "Azure doesn't offer detectors" when Azure only failed to answer** (Event Hubs, Service Bus,
  Storage, Container Registry answer 500/503 on every API version) and remembered it for an hour. Now a type is
  "not offered" only on 400/404/405; anything else says what Azure answered and is retried after 15 minutes. For types
  without detectors in the read API (API Management), the tab explains that the portal's page runs through Microsoft's
  Help service, a write, and links to it.
- **Recommendations missed everything on resources inside the one opened:** an API Management service's APIs, a SQL
  server's databases. They're included now, grouped by finding with a count, after the resource's own.
- **The Timeline was buried by routine operations:** on API Management, ~100 "Get subscription keys" per page pushed
  everything else out. The Activity Log is read up to ~2,000 events, and repeats (and alerts that keep firing) fold
  into one row with a count.
- **A resource's Diagnostics tab failed with a 500** (seen on Redis) when a detector answered an error with a bare JSON
  string instead of an object. Any error body shape is read now, so that detector shows its error and the rest run.

## [0.3.0] - 2026-11-05

### Added

- **Pipeline** (`.azuredevops/pipeline.yaml`, shared template `python_ci` 1.1.0): tests and lint on every run;
  on `main`, the wheel is published to the `platform/platform-tools` feed and the commit tagged with `VERSION`.
  The Windows executable is still built by hand (`scripts/build.py` on Windows).

### Changed

- **Interface rework** (from a review of the pages):
  - Top bar grouped: Triage, Browse, Readiness, Sweeps ▾ (Secrets, Network), Tools ▾ (ServiceNow, monitoring
    tools), Watchlist, Access, and Settings on the right.
  - Browse is one tree (groups open in place, resources by type, one filter); a group shows a summary with
    **Check this group**; the toolbar is Re-check, Dependencies ▾, Export ▾ (with Copy link) and Watch.
  - A resource's Overview leads with why it has its colour, the latest timeline events and what's open in
    ServiceNow and monitoring tools; tabs reordered (health first, configuration last) with red counts.
  - New Relic (any monitoring tool) has Alerts and Query sub-tabs; Query is three steps beside its results,
    suggesting the resources the tool is alerting on, and an alert row's **Query** opens it with that resource.
  - Settings has a section menu, plain names (config keys in small print), starred favourite subscriptions
    (patterns under Advanced) and a save bar with Discard.
- **Access tab** (PIM moved out of Settings): active roles with time left and the group they came through, roles
  refused this session with the role that would open them, eligible roles filtered to the scope in use, and the
  groups you're in (one new read-only Graph `GET`), with a link to the portal for PIM groups.
- **Scope changes wait for Apply.** Subscriptions, resource groups, tag filters and connections picked in the
  Scope bar are a draft until **Apply**, which reloads every tab once; **Discard** goes back to the scope in use.
  Before, each tick reloaded Triage, ServiceNow, New Relic, Secrets and Network. A saved scope still applies in
  one pick.

### Added

- **Timeline** tab on a resource (replaces Activity): alerts fired and resolved, changes, Activity Log operations,
  Resource Health, ServiceNow incidents and changes and the monitoring tool's issues in one list, newest first,
  over 6 h, 24 h or 7 days, with each source switchable. Activity Log events of one operation are one row.
- **Against last week** on a resource group check: the metrics that doubled or halved against the same window a
  week earlier, as a panel above the table, a column per resource, and a section in its Markdown and PDF export.
  No extra calls.
- **PIM hints**: wherever a read is refused, the eligible PIM roles that cover that resource, with a link to
  activate in the portal; **Settings → PIM** lists every eligible role. Two read-only GETs on your own
  eligibilities and activations; the console never activates anything.

- **Pre-peak readiness** (Triage → Pre-peak readiness, or the `readiness` command): one report over the scope,
  judged against the day the peak ends: scaling headroom (autoscale, AKS pools, App Service plans), vCPU quota per
  subscription, region and VM family against what the scope could add at its maximums, subnet IPs including
  whether each AKS subnet holds its pools at their maximum, single points of failure, HPAs, and certificates that
  expire before the peak ends. Kubernetes and Key Vault are an optional deep part. Each section names what it
  couldn't check and why; exports to Markdown and PDF. Two new GETs (`Microsoft.Compute` usages and skus).

- **Query a resource** bar on a monitoring tool's tab: find a resource in scope by name, pick **Logs**,
  **Errors** or **Slow transactions**, and run; the query is built from the pick and shown with the results.
  Errors and slow transactions are new provider reports, so another tool can answer them later.
- **Application Insights** tab on a component (Browse): requests by role against the same window last week,
  failing operations, exceptions, failing dependencies and availability tests, over 1 h, 6 h or 24 h. GET-only
  queries on the component's own endpoint, so the read-only guard needed no new exception.
- The same tab on **Web and Function Apps**, through the app's component: its `hidden-link` tag, else a related
  name in its resource group, else your pick (remembered per app in the browser).
- Triage card **App Insights: failure spikes**: components whose last hour fails or throws more than the same hour
  last week, from metrics, loaded after the other cards.
- **Load logs** reads lines from the matching entities **or** mentioning the resource's name in any attribute
  (`allColumnSearch`), with no setup, so logs with no entity ID (e.g. AKS container logs, labelled `cluster_name`)
  show too; each line says whether it came from an entity or only mentions the name. Generic names aren't
  searched. Optional `log_attributes` per connection in config.yaml adds an exact attribute match.
- New Relic entities with the same name in the same account (an AKS cluster seen by the Azure and by the
  Kubernetes integration) are one row, listing each source with its own type, state and link.
- Logs read every NRDB data partition (`Log`, `Log_<name>`) by default, found per account; a **Partition**
  picker narrows it. Before, only `Log` was read, so partitioned logs never showed.
- **New Relic** tab (one tab per monitoring tool; Datadog and Grafana get theirs when they connect), showing the
  connection picked in the Scope bar: activated issues (last 7 days) and entities in critical or warning, each
  with the Azure resources it matches: exact through any tag holding an Azure resource ID, name through the
  entity's name; no tag names assumed. A connection that can't be read says why. Filters for text, critical
  only, and only what matches resources in scope (on by default).
- A Triage *alerting* card per tool, and a tab per tool on each resource: the entities that match it, alerting
  or not, and the open issues touching it.
- **Logs** on a resource's tool tab, only on request: New Relic lines from the matching entities
  (`entity.guid`), last 15 min to 6 h, optional text, with every attribute and the NRQL sent. Also a **Logs**
  button on every open-issue and alerting-entity row of the New Relic tab, opening that entity's logs under the row.
- **Several ServiceNow connections** per tenant (e.g. prod and non-prod instances), each named, like monitors.
- **Connection pickers** in the Scope bar: which ServiceNow connection and which connection of each monitoring
  tool the tabs and Triage use, remembered per tenant.
- **Saved scopes** per tenant (Scope bar → Saved scopes): subscriptions, resource groups, tag filters and
  connections under a name, applied in one pick; save, rename and delete from the same menu.
- Settings lists what each tool answers (alerts, entities, logs).

- ServiceNow tables sort by any column (click the header).

### Changed

- The page opens with **no scope selected** and queries nothing until you pick one; Triage offers your saved
  scopes as buttons. `triage.scope` gains `none` (the new default); `favourites` and `all` still work.
- Browse's left side follows the resource opened from the Watchlist, search or a link: its group opens with
  the resource highlighted, a breadcrumb sits above it, and one outside the scope is marked as such, with **Show
  its resource group** and **Back to scope**. The scope is never changed for you.
- The Triage ServiceNow card lists P3 incidents too (P1–P3); it stays red with any P1, amber otherwise.
- Keychain items are named for what they hold (*Azure Health Console - NR Prod (API key)*) instead of all being
  `azure-health-console`, which made separate keys look like one being overwritten. Existing items are renamed
  on first read, nothing to re-enter.
- **Integrations are per tenant.** ServiceNow and monitoring connections live under
  `tenants.<domain or ID>.integrations`; Settings → Integrations edits the current tenant's, and switching tenant
  switches the ServiceNow and Monitors tabs and Triage cards. Never taken from `"*"`. Monitoring keys are kept in
  the keychain per tenant. A global `integrations:` block from 0.2.0 is used by no tenant until Settings moves it
  (with its keys) to the tenant you choose.
- `integrations.servicenow` is a list of named connections; a single block from before is read as one connection
  called "ServiceNow" and written as a list on the next save.
- The default incident filter is `active=true^state!=6`: ServiceNow keeps Resolved incidents active until they
  auto-close, so `active=true` alone listed incidents already fixed. Saved settings keep their own filter.
- Monitoring tools sit behind one provider interface (`core/integrations/provider.py`); New Relic is the first
  provider (`nr_data.py`), so another tool adds a provider, not page changes.
- Matching records to Azure resources moved to `core/integrations/matching.py`, shared by ServiceNow and the
  monitoring tools.

### Fixed

- Matching missed a resource named only inside a hostname (`myapp-prod.azurewebsites.net`) and anything that
  named a subscription. A dotted word's parts are now tried too, and the subscriptions in scope are matched like
  resources (an ID exactly, a name by the name rule), without a CMDB note. Applies to ServiceNow and New Relic.
- Updating a saved scope took Save current as… with the same name and a confirm. While the applied scope shows
  "(changed)", the Saved scopes menu now offers **Update "<name>"** and **Revert**.
- Service Health listed one row per Azure tracking ID, and Azure often raises several with the same title, so
  Browse, the Triage card and the reports looked duplicated. Events with the same type and title are now one row
  naming its tracking IDs (Triage: "N events"). The Browse banner collapses to one summary line, remembered.
- The ServiceNow tab could show incidents matched against an earlier scope: a Triage ServiceNow card still loading
  when the scope changed replaced the tab's results, so a resource in the new scope showed no match.
- New Relic entities showed only their broad class ("Generic Infrastructure"), so two different entities with
  the same name looked like a duplicate; they now show the specific type, with the class underneath.
- Connection names are checked on Save: a name that clashes with another ignoring case, spaces or punctuation
  ("NR Prod" / "nr-prod", which share an environment variable), contains `|` (the keychain account separator),
  or runs past 40 characters is refused with a plain message on the card that was edited, not one carrying the
  config file path.

- After `az logout` / `az login` to another account or tenant in a terminal, the page kept the old tenant: it
  wrote the first session's tenant into the address bar and kept its cached token. It now follows the CLI on
  reload (unless a tenant was picked or linked), and notices a changed session while open (tab focus, every
  2 minutes) with a **Switch to it** bar.

- Links in tables were the browser's dark blue in dark mode; they now use the accent colour.

## [0.2.0] - 2026-11-03

### Added

- **Settings → Integrations**: read-only connections to ServiceNow and monitoring
  tools, off until enabled. ServiceNow signs in with a username and password, OAuth
  with your own login (PKCE, works with single sign-on), or OAuth client
  credentials; tables `incident`, `change_request`, `em_alert`, `em_event`. New
  Relic connects through NerdGraph queries (mutations refused); Datadog and Grafana
  can be configured and connect later.
- **ServiceNow** tab: active incidents (priority first), changes in progress or
  starting within 24 hours, Event Management alerts and events when the instance
  has them, each with the Azure resources it names (exact, name or possible
  match; no CMDB needed) and a ⚠ CMDB note when its configuration item doesn't
  map them. Triage cards for P1/P2 incidents and changes in progress, and a
  ServiceNow tab on each resource. A table the instance lacks is reported, not fatal.
  By default the tab and the cards show only records naming Azure resources in
  scope (an exact or name match), and count the rest.
- Secrets live in the OS keychain (`keyring`) or `AHC_…` environment variables,
  never in config.yaml, logs, exports or the page.
- Each integration card is one form: connection, sign-in with the password or key
  inline, then Test connection (checks what's typed, saves nothing) and Save. A
  status on every card says what's still missing. The instance URL is accepted as typed (`dev123`,
  `dev123.service-now.com`); Save also stores a secret typed on the same card.
- **Secrets** tab: every Key Vault secret, key and certificate in scope, plus App
  Service certificates, with Expired / Critical / Warning / Healthy counters that
  filter a sortable table (subscription, resource group, vault, type, name, expiry,
  days left), a red-count badge on the tab, and Markdown, CSV and PDF export.
- **Network** tab, from azure-subnet-check: every VNet in scope ranked by its
  fullest subnet; per VNet, address space bars, subnet IP usage (Azure's own
  usage list), free ranges and the subnet sizes that still fit; exports.
- Triage card **Subnets running low**; `network.subnet_warning_percent` (80) and
  `subnet_critical_percent` (90).
- `health.expiry_critical_days` (7): secrets, keys and certificates turn red this
  many days before expiry, not only once expired.
- Cancel for a running check, in the page and on the server: the check's
  remaining Azure requests stop. Starting another check, or closing the tab,
  cancels the previous one.
- `bench` command: times Triage, Search, a resource with and without
  dependencies, its resource group, the AKS fleet and Network (secrets opt-in),
  and reports the slowest kinds of Azure call. `--log-calls` lines now include
  status and duration.

### Changed

- One check at a time: while a check runs, whatever would start another is
  dimmed and says what is still running.
- Clicking a resource checks only that resource; **Show dependencies** draws the
  graph (`graph.auto: true` restores the graph on every click). A resource group
  check opens as a table, worst first, with a Table | Graph switch.
- Secrets and certificates moved from Triage and Checks to the Secrets tab.
- The Checks tab is gone: its AKS sweep (pods by phase, optional detectors) is the
  **Check pods and detectors** button on Triage's AKS card.
- Triage no longer loads twice when the page opens.
- Signed out of the Azure CLI (or never signed in): one sign-in screen with the command
  to run and a Copy button, for signed out, not installed or wrong tenant, which
  carries on by itself once `az login` has worked, instead of an empty Browse page
  with a raw error. Loading the page re-checks the CLI session, so `az logout` takes
  effect on refresh.
- AKS Workloads: findings split into **Happening now** and **Configuration risks**
  (yellow at most). A Kubernetes list the identity can't read (e.g. nodes) no longer
  hides the whole layer or silently skips checks: a note names the checks that didn't
  run and the role they need.
- Key Vault certificates are recognised from their backing secret and listed once.
- The page always opens on Triage: the address bar no longer carries the last
  resource, so a reload doesn't reopen Browse. **Copy link** still builds the full link.
- Favourite subscriptions are listed first in the Subscriptions dropdown (as resource
  groups already were), with a divider after the last favourite in both dropdowns.
- Secrets: a **Needs action** counter (expired, critical and warning together) is the
  default view and the way back after filtering by another counter.
- Secrets: expired is red and critical (within 7 days, still valid) is orange, on the
  tab, its badge and in the exports, so the two read apart at a glance.
- Network: a VNet's subnets are listed by name (exports too); click a column header to
  sort by status, CIDR or usage.

## [0.1.0] - 2026-10-30

### Added

- Local web UI: tenant, subscription, resource group and resource pickers,
  an interactive dependency graph (Cytoscape.js) and a detail panel for each
  node.
- Read-only ARM client: GETs and Resource Graph queries only, rejected
  before sending otherwise; throttling retries; a per-identity cache.
- Dependency discovery from one resource, both outbound and inbound, using
  Resource Graph. Shared network containers are treated as leaves, and AKS
  links to its node pools and load balancer.
- Layered health: provisioning state, Resource Health, fired alerts,
  existing metric alert rules, curated profiles for 18 resource types, a
  heuristic fallback, recent changes, Service Health and a last-week
  comparison.
- Markdown (Mermaid graph) and PDF (fpdf2: pure Python, so it installs the same
  on Windows, macOS and Linux) export, plus a printable HTML report, from the UI or the
  `export` command.
- Resource group filters by tag: keys and values are discovered from the
  loaded resource groups, filters stack, and per-tenant defaults are
  optional. Select shown / Clear for subscriptions and resource groups.
- Explore panel for every resource type: metrics charts with dimension
  splits, type-specific details, scaling (autoscale and node pools vs max),
  Azure "Diagnose and solve problems" detectors, activity (alerts, changes,
  Activity Log, Resource Health history), and Advisor/Defender
  recommendations.
- AKS workloads: pods by phase (platform metrics), Container Insights
  findings, aks-check's checks as a current-status snapshot through a
  GET-only Kubernetes client, and opt-in pod logs.
- Snapshot signals for autoscale/node pool at max, pending or failed AKS
  pods, and Critical health/risk detectors (`health.detectors`).
- Access errors name what was being read, the role that grants it and
  Azure's own message, plus a PIM hint (`core/access.py`).
- `--log-calls` prints every Azure and Kubernetes request as it's sent.
  `AZURE-CALLS.md` lists every request the console can make.
- Kubernetes list calls use `resourceVersion=0`, served from the API
  server's cache rather than etcd.
- AKS uses a matching local kubeconfig context first (`$KUBECONFIG`,
  `~/.kube/config`, AKS desktop's folder, `aks.kubeconfig_paths`), falling back
  to the cluster user credential (`aks.fetch_credentials`).
- Key Vault: secret and key expiry (expired = critical, within
  `health.expiry_warning_days` = warning) in the snapshot and the Details tab.
  Read from Azure Resource Manager's metadata list, which never returns values.
- Loading indicators: a spinner with elapsed seconds wherever data loads, and a
  "checking" panel in the graph area that follows the snapshot's progress.
- Triage-first interface: a **Triage** page ("What's wrong now": fired alerts,
  Service Health, failed deployments, AKS, autoscale near max, private endpoints,
  certificates, recent changes), **search** across every subscription, a
  **resource group graph**, **Checks** (Key Vault expiry scan, AKS fleet) and a
  **Watchlist** with auto-check, plus links that reopen any view.
- Favourites per tenant (`favourite_subscriptions`, `favourite_resource_groups`,
  `*` patterns; tenant keyed by ID, domain or `"*"`) drive the default scope.
  `config` command shows what they resolve to.
- Graphs appear as soon as discovery finishes and colour in as checks complete.
- One **Scope bar** for every page (subscriptions with Favourites/All/Clear,
  resource groups, discovered tag filters), replacing Browse's pickers; Browse
  lists the resource groups in scope and the resources of the one you open.
- **Settings** tab: every setting with its help and default, a live preview of
  favourite patterns, and Save and apply. It validates, edits `config.yaml` in
  place keeping comments (`ruamel.yaml`), keeps `config.yaml.bak`, and applies
  without a restart. Settings now have their types checked.
- The graph and chart libraries ship in `web/static/vendor/`, so the page loads
  nothing from the internet (corporate proxies blocked the CDN).
- Triage **Secrets & keys** card: a background vault scan (limit
  `triage.secret_scan_max_vaults`, reused for 10 minutes) listing what expires
  soon and what expired recently; long-expired secrets are folded away. Vaults
  whose firewall blocks trusted services are named as such.
- Resource group favourites: ☆ in the Resource groups list and a ★ Favourites
  shortcut; no longer applied automatically when the page opens.
- Watchlist: a row turns red and a browser notification fires when an item
  gets worse during auto-check; one Watchlist per tenant.
- Diagnostics shows each finding's **View details** like the portal
  (sections, troubleshooting, data tables), rendered from plain text only.
  Detector findings colour a resource yellow at most, and say where they come
  from (Diagnose and solve problems > category, last 24 h).
- Fixed: tables inside detector details showed as a stray "0" (the
  placeholder used a NUL character, which HTML parsing replaces), and
  line-separated names in a table cell ran together.
- Fixed: values in HTML attributes weren't quote-escaped, which broke the
  Watch buttons and clicking Triage/Checks/Watchlist rows ("JSON Parse error").
- `scripts/build.py`: a single-file executable for the current OS (PyInstaller;
  no Python needed to run it) and a wheel for `pipx install`. Run with no
  arguments, the console starts and opens the browser; a busy port falls back
  to a free one.
- Fixed: connections to Azure are pooled (32, reused) instead of opened and
  discarded past 10; this also caps concurrent requests per session.
- `profile-draft` and `whoami` commands. User config and profiles live under
  `~/.config/azure-health-console/`.
