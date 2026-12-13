# A resource

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

| Colour | Meaning |
|---|---|
| 🔴 critical | broken or about to be (expired secret, Sev0–1 alert, failed state, at max capacity) |
| 🟡 warning | worth a look (Sev2 alert, near a limit, expiring soon) |
| 🟢 healthy | everything Azure reports is fine |
| ⚪ unknown | not readable with your access, or nothing reported for this type. Never assumed healthy |

Its header says where it is and what you can do, once, in two rows. First the breadcrumb (subscription › resource
group), led by **← Back to** the page you came from (see *Getting there and back* below), with when it was checked
and by whom on the right. Then its name, status and type, with the actions on the right: **Check again**, **Refresh this tab** (reads the open tab again from Azure instead of the cache),
**Dependencies**, **Export**, **Watch** and **Portal ↗**. A resource opened inside a resource group's check (a row
of its table or a box of its graph) keeps a header of its own under the group's: **Refresh**, **Open in portal**,
**Check from here** and **+ Watch**, since the row above acts on the group. Elsewhere in the console a row or card that leads to a resource opens it only
from its **Open** button (Summary's view links say **Show**), so selecting text or a stray click never
jumps away: Triage cards, Secrets, Readiness, Summary, Watchlist and the alert history. In the **Panes** layout the
header and the tabs stay pinned at the top and only the tab's content scrolls, under the tabs.

**Tab counts:** a number on a tab counts what needs a look there: red when one of them is critical, yellow otherwise.
Timeline's counts warning or critical events in the last 24 hours (hover it for how many are critical), ServiceNow's
and a monitoring tool's what they have open, Diagnostics' what Azure's detectors found.

## Getting there and back

**Getting there:** pick it in Browse's list, search for it, press **Open** on a Triage card, Secrets,
Readiness, Summary, the Watchlist, the alert history, Access or Security, or follow a link from another resource's page (a scale set
under *What it runs on*). The address bar then names the page, tab and sub-page
(`#/resource?id=/subscriptions/…&tab=nodes&pool=web`): bookmark it, or reload, and the same page opens again; the
resource is checked again first.

**Each step opens a page**, never a longer page: a tab, and on a cluster the Nodes tab's pages (a pool, a node,
every node) and a workload's page. Where a tab has pages of its own, a trail above them says where you are
(*Nodes › Pool - web › aks-web-vmss000001*) and each step in it opens that page.

**Getting back:** **← Back to …** at the start of the breadcrumb names the page you came from before this resource
(Triage, Summary, another resource) and goes straight there, however many tabs you opened in between. The browser's
Back and Forward go page by page, tabs included. A resource checked in the last 5 minutes
opens from that check; an older one is checked again. Back on a list, the row you opened is outlined for a moment;
a link or jump within a page outlines where it landed the same way. Opened from another view, the page starts at its
top with nothing outlined: on Overview, or on the tab the row is about (a vulnerability on Vulnerabilities).
Back to it from another resource, or to a tab from its own page (Nodes › a pool), outlines the link you followed, and Back to the view
outlines the row you opened it from. A link to another tab (**Open the timeline**, **see them in Details ›**) is a
step too: Back returns to the tab it was on, with the link outlined. On a node's page, a pod's workload opens the
workload's page on Workloads (its pods outlined and kept under the pinned header as the page fills in, like a
Workloads row naming pods), and its **← back** returns to the node.

```mermaid
flowchart LR
  T[Triage, search, a list] -->|Open| O[Cluster · Overview]
  O -->|a count in The cluster now| N[Nodes]
  O -->|What it runs on| S[Scale set · Instances]
  N -->|a pool's nodes| P[Pool page]
  N -->|a node to look at| D[Node page]
  N -->|All nodes| A[Every node]
  P --> D
  A --> D
  O --> W[Workloads]
  W -->|a workload| WP[Workload page]
  D -->|a pod's workload| W
```

## The tabs

In order (a red count means something is open there):

### Overview

On a cluster it opens with **The cluster now**, where to start, ordered by impact: *1 Nodes* (not
ready, under pressure, cordoned, with warning events) with *Node VMs* under it (what Azure itself raised about the
node virtual machines over `aks.host_events_days`: a node Azure will move off a failing server and by when, nodes
with other Azure events, nodes replaced after them; read from Azure after the strip shows, so it's there without
the Kubernetes API too), *2 Pods* (not ready and on how many nodes, Pending,
crash-looping or unable to start), *3 Capacity* (pools over the reserve threshold or at the autoscaler's maximum,
workloads using more memory than they reserve, and where HPAs are). Counts only, each opening the tab that explains it with a way back; it shares the Nodes tab's read
from the Kubernetes API. Then, on every resource,
**Needs attention** lists only what's critical or warning, each saying what it is: for a fired
alert, its severity, how often it fired and when, what fired in words ("Average CapacityUnits was 92.3, alert when
> 80 (over 5 min)"), and links to the alert, its rule and (log alerts) the query results in the portal, plus
**Is this alert right?** (see [below](alerts.md#is-this-alert-right)). What ServiceNow or a monitoring tool has open on the
resource is listed here too, whatever its priority (P1–P2 critical, the rest warning), so the page never says
"nothing needs attention" while another tool has something open; on a cluster, so are The cluster now's critical
counts (nodes or pods not ready, Pending, crash-looping, a node Azure will move off a failing server), each "N of total" (it then says *Azure's own signals: none
past its threshold*). Azure's diagnostics (detectors) aren't in it: they look back 24 hours and mix problems with best
practices, so they're one folded line under it, *Azure's diagnostics found N things*, which says how many happened
(with the latest time) and how many have no time (settings, best practices). Under it,
its **Activity log** (Azure's alerts, changes, operations and Resource Health history; with ServiceNow and a monitoring
tool's items when they're connected, as its heading says) from the last 24 hours with their day and time (role
assignment and PIM operations fold into one line, each one on the Timeline), leaving out
the alerts already listed. A cluster's Kubernetes events are on Workloads → *Pods & events*. Then
*Your access here*, what's open in ServiceNow and monitoring tools, and every signal (folded when all are fine,
with how many were checked). On a cluster, *Azure's view of the cluster* checks power and provisioning state and,
on request, Azure's detectors. If you can't read it, the
roles you could activate through PIM are listed with a link.
**What it runs on**, on any resource that has something underneath: every resource in a resource group Azure
manages for it (found by the group's `managedBy`: an AKS node resource group, a Databricks managed group) and the
hosting its own settings name (a web app's plan, a VM's disks), each with Resource Health now, problems first.
Alert rules, identities and other resources it doesn't run on are left out. One that's unavailable or degraded
joins Needs attention, so a broken scale set shows on its cluster. Where it runs on virtual machines or scale sets
(not a cluster, whose are in *Node VMs*), **Azure's own events about its virtual machines** follow over
`aks.host_events_days`, as on Nodes: one Azure will move off a failing server and by when (in Needs attention too),
others with events, ones replaced since, and each scale set's day by day. A click opens what's underneath, a scale
set on its Instances tab. Nothing underneath: the card doesn't show.

### Timeline

What happened in the last 6 h, 24 h, 3, 7, 14 or 30 days, newest first (changes stop at 14 days,
which is all Azure keeps, and the page says so): alerts fired and resolved, changes,
Activity Log operations, Resource Health, plus ServiceNow incidents and changes and the monitoring tool's issues.
Tick sources on or off. Built to answer "what came first": the deploy, the alert, or the incident. The same
operation by the same caller with the same outcome 3 or more times is one row with a count (API Management logs
hundreds of "Get subscription keys" a day), and so is an alert that keeps firing; up to ~2,000 Activity Log events
are read, and the tab says when the window held more.

### Metrics

Any metric over 1 h to 90 days (Azure keeps platform metrics 93 days), split by any dimension
(status code, instance, namespace…).

On a cluster, **system namespaces** (Kubernetes' own, and those where every workload carries a label AKS or its add-on manager
sets) are left out of *All namespaces*. Picking one in the namespace picker shows it, and *All namespaces, including
system* shows everything; either reads the cluster again with them in.

### Nodes (AKS)

In pages. **The tab:** how the nodes are (*every node Ready*, pods on them not ready, cordoned),
**Azure's own events about the nodes' virtual machines** (Resource Health, cause *platform*, over
`aks.host_events_days`, 30: a failing physical server, a redeploy, host maintenance; when Azure gives a date to move
off a degraded server by, that node is red and first: by then Azure moves the VM itself and the node restarts with
every pod on it), the nodes the pool has replaced since with what Azure said about them, and **each pool's
health** (its scale set's health events; a click opens the scale set's **Instances** view). Then **Node pools**: each
pool's size and autoscaler range, CPU and memory reserved (the pods' requests) and used now against what its nodes
give pods, what's free to reserve and whether it can grow (amber past `aks.pool_requests_percent`, 80; the same
table as Workloads → Capacity, linked for why a pool is flagged; *What Reserved and Used mean* folded above it).
Then only **the nodes to look at** (its own state, a pod on it not ready, warning events, or Azure's), and **All N
nodes ›** for every node with a filter. **A pool's page** (its nodes' count opens it): the pool and its nodes.
**A node's page** (click its row, or its name on Workloads or in *The cluster now*): its row (pool, VM size, zone,
Ready or NotReady with the reason, pressure, cordoned and taints, CPU and memory reserved and used now, pods placed,
kubelet, node image and its age), then what runs on it: its pods, those not ready listed and the ready ones folded,
each opening like on Workloads (events, logs, YAML); the warning events about the node and its pods, newest first;
Azure's events about its virtual machine; its conditions, OS, kernel and runtime. A node's Reserved isn't amber:
the scheduler fills nodes on purpose, so the rule is the pool's; *Used now* past it is. A healthy node with pods on
it not ready says so under its state. Azure's events are read after the page shows (one Activity Log read per
pool's scale set, ~5 s for 40 nodes), so neither Nodes nor the cluster's Overview waits for them; nodes that
couldn't be read are said, never shown as clear. Without the Kubernetes API (a private cluster off VPN, a missing
role), it falls back to Container Insights' node inventory (readiness, pool, versions) and says so.

### Instances (scale sets)

For virtual machine scale sets, AKS node pools included: first its health now, from Resource Health
(**Unavailable now · since 12 min ago** and Azure's message), then **Instances now** (each VM with its node name,
power, health now, its health events and Azure's own), **Removed since**, folded to one line (instances replaced in
`aks.host_events_days`, 30, one row each with what Azure raised about them: a degraded host, its redeploy date, the
host failure), and **Day by day**: its health over those days in one line, then each day with a change, its health events (the count the
portal's Health history shows), the worst state and Resource Health's message, opening to which instance and what
happened, Azure's own events first. Resource Health keeps history only for the scale set, never naming the VM; the
instance comes from the scale set's Activity Log, which keeps removed ones too.

### Workloads (AKS)

Pods by phase, Container Insights, and checks through the Kubernetes API, with pod logs on
request. **Happening now** (HPAs at max, replicas not ready, pending pods, OOMKilled, nodes NotReady) and
**Configuration risks** (single replicas, missing requests or limits, HPA and PDB settings). A part your role
can't read is named with the role it needs. Each section folds (ones with problems open, your own open/close kept
in this browser; empty ones are one grey line). A toolbar that stays at the top holds one filter over every
section, a **namespace** picker (namespaces with problems first, with their counts; kept while you stay on the cluster, so
opening it again starts on *All namespaces*), **Go to
workload** (type part of a name; its page opens), **Look back** (1 hour to 30 days, for restarts, OOMKilled and warning events; the workspace keeps 30 days
by default) and **Expand all / Collapse all**, with a *Showing:* line (and Reset) and a
jump bar to each section with its count. **logs** opens under the row you clicked, one at a time (✕, Esc), JSON
lines as time · level · message, with a filter, errors-and-warnings only, wrap and copy. **OOMKilled** lists each kill (Container Insights over the look-back; the Kubernetes API's record of each container's
last stop, so without either a tool or Container Insights the kills What's wrong now counts are still listed) with its pod, node and time, and whether the container hit its own memory
limit or the node ran out (the kernel's message on the node, else memory just before), with the killed instance's
logs around the kill. With a monitoring tool picked in the Scope bar (New Relic's Kubernetes integration), its
kills join **the same list**, matched by the cluster's name, and *Seen by* says which source saw each one (a kill
both saw is one row with both): every kill in the look-back is counted (in the section's header and in What's wrong
now), the tool's newest 200 are listed and its newest 25 get memory readings. **Warning events** (BackOff,
FailedMount, a node's OOMKilling…) come from Container Insights over the look-back; without it, from the cluster
itself (what Kubernetes still keeps, about an hour); the monitoring tool's join the same list, with *Seen by*.
**Capacity** holds the node pools (reserved against what they hold, used now) with **Why pools are flagged** folded
under them: each pool over `aks.pool_requests_percent` says why in words ("pods reserve 93% of its CPU, over the 80%
rule") with the workloads reserving most of it, what each reserves and uses now, then one list of the workloads
using more memory than they reserve, each once with the pools it runs in (the first evicted or OOM-killed when a
node fills); then cluster-wide problems now (a Pending count names its pods, each opening its events), and **Top
consumers**: the workloads using the most CPU or memory now, against what they reserve, and the share of the
cluster they reserve and use; one using less of its CPU reservation than *CPU unused below* is amber. A read that reaches a tool's own limit says so. The views
(*Workloads ›* What's wrong now, All workloads, Memory & scaling, Capacity, Setup risks, Pods & events) and the kind
buttons count what the namespace and the filter leave; a view's count is red when something behind it is critical,
amber for warnings. On *Pods & events*, **OOM kills** are one line per workload (how many, the last, on how many
nodes, its page one click away) with each kill folded under it.
**A workload's details** open in tabs (the one last picked opens next time): *Overview* (state, checks, HPA,
containers), *Pods & events*, *Memory & history* (read when opened), *YAML & changes* and *Dependencies*. *YAML &
changes* is read when opened and shows one thing at a time, picked from chips: the workload, **changes between
versions** (its pod template against any older revision Kubernetes keeps, only the changed lines; an env value
that changed reads `‹hidden: changed›`, never the value), its HPA and PodDisruptionBudget, a running pod, the
ConfigMaps and ServiceAccount it uses (Secrets by name only), the Services that select it with the pods behind
each (ready or not), the NetworkPolicies that apply to it, and the namespace's LimitRanges (with what a container
gets when it sets no request or limit) and ResourceQuotas. Each has Find, Copy, its `kubectl` command, and Show
values for env and ConfigMap values and for secret-looking arguments and annotations (`--password x`,
`-Dspring.datasource.password=…`, an annotation key with *token*), which are hidden until asked; JVM flags such as
`-Xmx` stay visible. A pod's details have *Overview* and *YAML* tabs.
**Export Markdown / PDF** next to the tabs reads the workload again and saves every tab's numbers (overview,
checks, HPA, containers, pods, CPU and memory over 7 and 30 days, the requests its HPA targets need, runtime memory,
the pods' memory week) with the queries sent, times in UTC, to compare with the monitoring tool. Without the
Kubernetes API (off VPN), a workload opened from **Go to workload** still has *Memory & history* and the export,
from Container Insights or the monitoring tool; the other tabs say what they'd need.
**Dependencies of a workload** (namespace and Deployment, StatefulSet or DaemonSet, picked from the cluster's own, or for one namespace from Container Insights or the monitoring tool; also Investigate → pod): the
Azure resources it uses, from the host names in its env and ConfigMaps (scanned on your machine, values never
shown, Secrets never read) and from what its workload identity holds roles on, Cosmos DB data roles included.
Without the Kubernetes API it shows the identity part alone and says so. **A workload's page**: click a workload on any line that names one (What's wrong now, All workloads, Pods not
running…), pick it in **Go to workload**, or press **details ›** on a line of What's wrong now (it opens on *Pods &
events*). The page takes the lists' place, full width; the pinned toolbar then shows only where you are
(*Workloads › What's wrong now › namespace / Deployment name*), and **← back** (or the browser's Back) returns to
the same list at the same place, the row marked **✓ followed** (as in Investigate). The page has its own address,
so a reload or a bookmark opens it again. Pods and logs still open under their row. It's read
then: rollout and images; the checks for it; its **HPA** with each metric now against its target and how many pods
that metric alone asks for (so *held at its maximum by memory* is shown, not guessed), how long it has been at its
maximum (from Kubernetes' own `ScalingLimited` condition, so no history tool is needed), its conditions and behaviour;
each container's requests and limits against use now, probes, scratch volumes, and its **runtime memory cap**
against its limit: Java's heap max (`-Xmx`, `MaxRAMPercentage`, or the JVM's default 25% when none is set), Node.js's
`--max-old-space-size`, Go's `GOMEMLIMIT`, .NET's GC heap limit, picked out of its env and arguments (the rest of a
value is never kept), with its share of the limit and the room left outside it. Only the Deployment's own env, command
and args are read (the Kubernetes API, no exec): a cap set inside the image (its `ENV` or entrypoint) or through
`envFrom` isn't seen, and a container with none says only that. The ⓘ on that table gives the commands to check it
yourself, the workload's names filled in: the spec's env names (a read), and what the running process got, image
included (`kubectl exec`, which needs `pods/exec`: the console never runs it, and Reader doesn't allow it); its pods with node, zone, restarts and last exit; its events. Below that, its CPU and memory
over 7 and 30 days (Container Insights, else the monitoring tool) with the pod request each HPA target needs to be
reachable (memory from its 30-day max, CPU from its 7-day p99), and, when the monitoring tool reports it, the app's
heap and process memory against the pod's, which shows memory held outside the runtime. Then **Memory over 7 days,
pod by pod**: each pod's working set hour by hour (its containers added up) on one chart, with ▲ restarts, ✕ OOM kills
and the last rollout, the 40 most recent pods drawn and every pod in a table with when it started, memory now and at
its peak, **growth** (MiB per hour since it started) and its restarts and OOM kills; and, for a Deployment, the 24
hours before its last rollout against the 24 after (memory per pod, pods running, restarts). From Container Insights,
else the monitoring tool; facts only, the console doesn't call anything a leak.

#### Memory & scaling (a Workloads sub-tab)

Read when opened: one row per workload, sortable by any column: replicas
against the HPA's max, how long at max (and, from the monitoring tool, its share of the last 7 days), memory now as a
share of its request, its peak against its limit over 7 days (monitoring tool), restarts and OOM-killed pods over 7
days, and each container's runtime memory cap. Workloads gone since are listed under it. The ⓘ next to a section shows the kubectl command for the same list, with copy. A Failed pod is a
warning, dated by when it stopped; one that stopped over a day ago is marked *leftover* (Kubernetes keeps Failed
pods until someone deletes them).

### kubectl (AKS)

The commands to run in your own terminal, this cluster's name, group and subscription filled
in, in ten folding sections (remembered in this browser): connect, what the console shows, find your way, look
closer at one workload, network, config and storage, jobs, debug inside a container, the cluster in Azure, and
making changes (restart, roll back, scale, clean up Failed pods, cordon and drain…), under a warning that the next
deploy undoes a change made by hand. The console itself still only reads.

### Application Insights

For a component, or a Web or Function App through its component: the last 1 hour to 30
days, by role, against the same window a week ago for windows up to 7 days; failing operations, exceptions, failing dependencies,
availability tests, and the queries sent. On an app it says which component it used and how it found it.

### ServiceNow and monitoring tools

**ServiceNow** and one tab per **monitoring tool:** the records and entities that name this resource.

### Details

Type-specific facts, e.g. Key Vault expiry (names only), SQL usage and replication, Redis patch
schedule, private endpoint state. A **Service Bus** namespace starts with **Needs attention**, one row per queue,
topic or subscription with its problems joined, the most urgent first: not Active, nearly full (senders are refused
once it is), messages waiting with nothing sent or read for an hour (is the reader running?), messages that couldn't
be forwarded, then dead letters, the most first. What a dead letter is is said once, behind the card's ⓘ: they stay
until someone clears them, so a count can be old. Below it the
queues, topics and every topic's **subscriptions** (where a topic's messages wait and dead-letter), each with how
full it is and when it was last used, and **Delivery rules**: after how many tries a message is dead-lettered, the
lock, what happens to expired messages and where messages and dead letters are forwarded. The thresholds are
settings (Thresholds → Service Bus). Reader can't look inside a dead-letter queue, so the reason a message was
dead-lettered isn't shown. A check (Overview, a group check, the Watchlist) turns a namespace yellow when any of it
has dead letters, from Azure's metric for the whole namespace; Details says which queue or subscription. An alert
rule of your own on that metric decides instead. Nothing on Triage reads queues: alerting on them is a monitoring
tool's job. Then the identities it signs in as (outward) and
**Who can act on it** (inward): every app and managed identity with a role on it, its resource group, subscription
or management group, widest first and those that only read last, each with its client ID and object ID. A search
box finds one by name, client ID or object ID, and a **Role** filter narrows to one role.
Assignments to deleted apps fold into their own line under it. One Azure read per resource (management group roles
included), Microsoft Graph for names. A resource group's and a subscription's own pages have the same card, which
also lists roles given on anything inside them (marked *inside*), always read fresh for an incident.

### Scaling

Autoscale settings, AKS node pools and App Service plans against their maximum. An Application
Gateway v2 shows its own range
(`autoscaleConfiguration`; it uses no autoscale setting) or its fixed instance count, and the instances now and at
most in the last hour, estimated from capacity units (Azure reports no instance count; one instance is about 10).

### Diagnostics

Azure's "Diagnose and solve problems" checks over the last 24 hours, with the same details as
the portal. Findings come in three groups. **Happened in the last 24 hours**, newest first, is every detector whose
finding carries its own time, from its details ("App crashed at 08:42") or from a short event list next to it (an
event list has 20 rows or fewer and a count above zero; a metric series has a row every few minutes, so it doesn't count).
**Critical, without a time** is the rest Azure rates critical: a setting (a trigger connection another app shares), or
a count over the whole 24 hours (HTTP 4xx). **Warnings without a time** (Health Check off, sampling on, "no data
in the last 3 hours") are folded. Opening any resource runs its default detectors in the background (once per
resource per session), and the tab counts the first two groups (red when one is critical), so a problem is seen
without opening the tab; untimed warnings aren't counted. Opening the resource again within 10 minutes (from Triage's
button, Back, another check) draws the tab from the answers already read. A detector Azure didn't answer (a 30 s
timeout) is kept as failed for 5 minutes, with the time it failed, so a visit doesn't wait for it again; the tab's
Refresh asks Azure again. A check (the graph, the table, exports) runs the same detectors, and each answer is kept 10
minutes, so whichever reads first, the others reuse it: what the tab shows is what colours the box. A detector alone only turns a resource yellow. Azure's read API has detectors for App Service, AKS,
Redis, Logic Apps and Batch; for other types (API Management among them) the portal runs its checks through
Microsoft's Help service, which starts a diagnostic run, a write the console doesn't make, so the tab links to the
portal's page. A type whose detectors API never answers (Event Hubs, Service Bus, Storage and Container Registry
answer 503 after ~41 s on every API version) counts as having none; only a refusal (401) is named, with Azure's
reason. Either way the tab then offers
Microsoft's **troubleshooting guides** for the type: pick a service and a problem type, as in the portal's form, and
read its self-help guides there; its solutions and checks are listed with the portal link, since opening one is a write.

### Vulnerabilities

**Platform checks** first, when any apply to its type: on a Web or Function App, its runtime and the date its
support ends (yellow `vulnerabilities.eol_warning_days` before, 90), elsewhere the same checks as Security's
platform cards for this resource. Then **Defender for Cloud findings**, counted in the heading and listed by CVSS,
highest first; past the list's cap it lists the highest and says how many there are in all (Security →
Vulnerabilities groups every finding by software). Defender refreshes them up to once a day, and no findings can
also mean the resource isn't scanned: Security → Vulnerabilities → *Not scanned* lists those.

### Recommendations

Azure Advisor and Defender for Cloud, for the resource and the resources inside it (an API
Management service's APIs, a SQL server's databases): the resource's own first, then one row per finding with how
many it's on and a few examples.

### Cost

What the resource cost **this month** (up to the last day Azure has) and over the **last 30 days**, a bar per day
for those 30 days, and **By meter** (what it was billed for), with **Cost analysis ↗** for its resource group in the
portal and the query sent. Actual cost, as invoiced, unless the Cost page is set to amortized. On an AKS cluster it
says that the nodes, disks and load balancer are billed in the node resource group (`MC_…`), whose Cost card has them.
