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
opens from that check; an older one is checked again. A read Azure refused, or didn't answer within 30 s, isn't asked
again for 5 minutes, so the next tab says so at once instead of waiting again; **Refresh** asks now. A type Resource
Health doesn't cover (virtual networks, private endpoints…) says *Not reported for this resource type* without asking
Azure again for an hour, as does a subscription where Resource Health isn't registered (*isn't registered in this
subscription*). Back on a list, the row you opened is outlined for a moment;
a link or jump within a page outlines where it landed the same way. Opened from another view, the page starts at its
top with nothing outlined: on Overview, or on the tab the row is about (a vulnerability on Vulnerabilities).
Back to it from another resource, or to a tab from its own page (Nodes › a pool), outlines the link you followed, and Back to the view
outlines the row you opened it from. A link to another tab (**Open the timeline**, **see them in Details ›**) is a
step too: Back returns to the tab it was on, with the link outlined. On a node's page, a pod's workload opens the
workload's page on Workloads, at its top, with the pods you came from first in its list and marked *✓ followed* (like a
Workloads row naming pods), and its **← back** returns to the node, its list of pods open again. A tab opens at its top too, even when
you had scrolled down the one before.

```mermaid
flowchart LR
  T[Triage, search, a list] -->|Open| O[Cluster · Overview]
  O -->|a line in Needs attention| N[Nodes]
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

**Needs attention**, alone across the top, lists only what's critical or warning, each saying what it is: for a fired
alert, its severity, how often it fired and when, what fired in words ("Average CapacityUnits was 92.3, alert when
> 80 (over 5 min)"), and links to the alert, its rule and (log alerts) the query results in the portal, plus
**Is this alert right?** (see [below](alerts.md#is-this-alert-right)). What ServiceNow or a monitoring tool has open on the
resource is listed here too, whatever its priority (P1–P2 critical, the rest warning), so the page never says
"nothing needs attention" while another tool has something open (it then says *Azure's own signals: none
past its threshold*). Red comes first, wherever it was read from. Azure's diagnostics (detectors) aren't in it: they look back 24 hours and mix problems with best
practices, so they're one folded line under it, *Azure's diagnostics found N things*, which says how many happened
(with the latest time) and how many have no time (settings, best practices). Under it,
its **Activity log** (Azure's alerts, changes, operations and Resource Health history; with ServiceNow and a monitoring
tool's items when they're connected, as its heading says) from the last 24 hours with their day and time (role
assignment and PIM operations fold into one line, each one on the Timeline), leaving out
the alerts already listed. A cluster's Kubernetes events are on Workloads → *Pods & events*.

**On a cluster**, *Needs attention* also says what's wrong inside it, each thing once, from the Kubernetes API. Red first,
then by impact: nodes (a bad one takes every pod on it), pods, capacity, then what the other tabs found.

| About | Red | Yellow |
|---|---|---|
| Nodes | not ready; one Azure will move off a failing server, with the date | under memory, disk or process pressure; cordoned; with warning events; other problems Azure reported with their virtual machines |
| Pods | not ready, of how many, with how many are crash-looping or Pending and the nodes they're on; at their CPU or memory limit, by name | one far busier than the rest that its HPA won't act on, by name |
| Capacity | | pools over the reserve threshold that can't grow; workloads using more memory than they reserve |

Each line opens the tab that explains it, with a way back. One line above the list says what's fine (*✓ 41 nodes ready · ✓ 9
pools with room for new pods*), only for what was read. Under the list, in plain text: nodes healthy again after a problem Azure
had, nodes replaced since, and what couldn't be read. "Nothing needs attention" shows only once everything was read and is fine.
Azure's events about the nodes' virtual machines (over `aks.host_events_days`) are read after the rest shows, and don't need the
Kubernetes API. The Nodes tab's badge counts its *Nodes to look at* (red when one isn't ready or Azure will move it), and
Workloads' its workloads with problems.

**What the tabs found** joins Needs attention too, read after the page shows (*Checking Details and Network for
problems…*): every red or yellow on its **Details** and **Network** tabs, red first, five per tab and then *N more on
Network ›*, each saying which tab and section it's on and opening that tab. Those tabs then carry a red or yellow
count badge (also when you open them directly). Left out: colours about how it's set up rather than wrong now (no
health check path, Always On off, no patch schedule, a WAF only detecting, an app skipping the firewall route, a
route that could change where calls leave), NSG rules and ports (the Security card covers exposure), key vault expiry
(its own card below) and a state the signals already list. Scaling's red and yellow are already signals. The
resource's pill next to its name takes the worst of its signals and these findings, its tooltip naming the one that
set it (*Details: Runtime: NODE|14-lts reached end of life…*); Browse's list and Triage keep the signals' colour,
since they read no tab. Then what
it runs on, and every signal (folded when all are fine, with how many were checked). What isn't an error is at the end of the
page: *Your access here*, *Security* and *Open elsewhere* (ServiceNow and monitoring tools). If you can't read it, the
roles you could activate through PIM are listed with a link. If it was deleted (Resource Graph keeps listing a deleted
resource for a while, so a search or a card can still lead to it), Overview and its tabs say it no longer exists,
not that you lack access.
**What it runs on**, on any resource that has something underneath: every resource in a resource group Azure
manages for it (found by the group's `managedBy`: an AKS node resource group, a Databricks managed group) and the
hosting its own settings name (a web app's plan, a VM's disks), each with Resource Health now, problems first.
Alert rules, identities and other resources it doesn't run on are left out. One that's unavailable or degraded
joins Needs attention, so a broken scale set shows on its cluster. Where it runs on virtual machines or scale sets
(not a cluster, whose are already in *Needs attention*), **Azure's own events about its virtual machines** follow over
`aks.host_events_days`, as on Nodes: one Azure will move off a failing server and by when (in Needs attention too),
others with events, ones replaced since, and each scale set's day by day. A click opens what's underneath, a scale
set on its Instances tab. Nothing underneath: the card doesn't show.
**What runs on it** is the same card the other way round, on a host: an App Service plan's apps, an App Service
Environment's plans and apps, a Container Apps environment's apps and jobs. That's everything whose own settings
name it as where it runs, each with Resource Health now, problems first; one that's unavailable or degraded joins
Needs attention, so a broken app shows on its plan. A click opens it. Hosting nothing: the card doesn't show.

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

### Network

**Problems come first:** the parts of the path with something red are at the top, then yellow, then the rest in their usual
order, and so are the rows inside each. Security rules and routes keep their own order, because it decides which one
applies; yellow about how something is set up (open ports, for example) moves nothing. *Changes on the path* and the commands stay last.

On anything with a network path: a network resource itself, a resource with private endpoints or a firewall, or one
whose settings name a subnet, network interface or other network resource (a VM, a scale set, an AKS cluster, an App
Service with VNet integration, a database in a delegated subnet…), an App Service plan (through its apps), what's
reached over a public endpoint or a private link scope rather than a subnet (Log Analytics, Application Insights,
Front Door, WAF policies, Logic Apps, network security perimeters), and a resource with no network settings of its
own, which shows the one that carries its traffic: a SQL database its server's (*Reached through its SQL Server …*,
said first), a SQL VM its VM's. How traffic reaches it and leaves it, on one page
instead of a portal blade per piece, for "we can't connect" during an incident. **Red** marks two values that should
agree and don't, or a part of the path that is down; each red or yellow value says what it means beside it.

**What sits in a network** gets the network around it, read a hop at a time (interface, virtual network, its NSG and
route table):

- **Its network settings**, by type:
  - **AKS:** network plugin, policy, outbound traffic, pod and service ranges, API server access and name, and node
    pools with their subnets. Red when outbound is set to the route table but the node subnet has no `0.0.0.0/0`
    route, or to a NAT gateway the subnet doesn't have. Yellow when outbound goes through the load balancer but the
    subnet sends `0.0.0.0/0` to an appliance: replies come back another way and connections drop.
  - **Scale set:** the network settings every instance gets (subnet, NSG on the interface, accelerated networking,
    load balancer pools) and each instance's private IP.
  - **App Service:** the VNet integration subnet and **Outbound internet traffic**, on or off, named as on the
    portal's VNet integration page (off: only private and service endpoint traffic goes through the network). Yellow
    when it's off and the subnet has a `0.0.0.0/0` route: internet-bound calls skip the firewall. Then **Internet calls
    come from** and **Its public addresses**: where its calls to the internet really leave, so you know which
    addresses a partner allowlists (worked out as for the plan, below).
  - **App Service plan:** its outbound: the plan's own outbound addresses and how many of its apps really call out
    from them, the more addresses they can move to after a scale up or down (marked *not used now* when no app calls
    out from the plan's addresses), and the subnets its apps integrate with
    (each plan instance takes an address there), with those subnets' NSG, routes and peerings below.
    **Where its apps' internet calls come from** groups the apps by the way out, with its public addresses: an app
    that doesn't send all its traffic through the network uses the plan's addresses; one that does follows its
    subnet: a `0.0.0.0/0` route to a firewall or appliance first (its public IPs, or its own subnet's NAT gateway's
    when it has one; when that subnet sends `0.0.0.0/0` on to a gateway or another appliance, *then your own
    network*), then the default route a Virtual WAN hub sends the network (when its hub connection takes it: the
    hub's firewall and its public IPs), then the subnet's NAT gateway (its public IPs), else the plan's addresses
    again. A route to a VPN or ExpressRoute gateway says *your own network*, one that drops the traffic is yellow.
    Routes a gateway announces aren't kept anywhere the console reads, so an answer is **yellow** where one could
    change it: the network uses a VPN or ExpressRoute gateway (its own, a peer's, or its Virtual WAN hub's) and the
    subnet's route table doesn't turn off gateway route propagation, or its Virtual WAN hub can't be read (Reader on
    the hub's subscription is needed). An answer a route on the subnet or the hub's own route table gives is never
    yellow: those win. Then **Apps on this plan**: each app's outbound subnet, its *Outbound internet traffic* (yellow
    as for App Service), where its internet calls come from, public access and private endpoints; an app's name opens
    its own Network tab. A setting every app has the same value for is said once instead of on every row: the subnet
    in *Virtual network integration* (*every app on the plan uses it*), *Every app's outbound internet traffic*
    above the table, the way out in the summary; the table then keeps only the columns where apps differ.
  - **API Management:** network mode and its private and public addresses. **Container Apps environment:** internal
    or not, its address and default domain; yellow when it's internal and no private DNS zone has its domain.
  - **App Gateway:** state (red when stopped), tier, WAF, listeners with their frontend and host names, backend pools.
    Backend health is a POST Reader can't make, so Details shows each pool's healthy hosts from Azure Monitor instead.
  - **PostgreSQL / MySQL flexible server, SQL Managed Instance:** delegated subnet or public access, private DNS zone,
    public data endpoint.
- **Network interfaces** (a VM's, or the interface itself): private and public IP, subnet, the NSG on the interface
  and its rules (an NSG there applies on top of the subnet's), accelerated networking, load balancer pools.
- **Load balancer** in front: its rules (frontend, backend port, health probe) and whether each backend's health probe
  answered in the last 30 minutes, for this resource's own addresses. Red at 0%, yellow when some probes fail.
- **Private endpoints:** each one's connection state and sub-resource (blob, vault, sqlServer…); a rejected or
  disconnected one says why: the service it reached no longer exists, or its owner's note. Then every name
  callers use with the endpoint's IP next to the IP its **private DNS zone answers**. Red when the zone answers another
  address (a record left behind when the endpoint was recreated) or has no record; info when the endpoint registered
  no zone record at all: many companies answer these names from their own DNS servers, so it says which IP that DNS
  must answer with.
- **Private DNS zones** (an endpoint's, a private AKS cluster's, a database's): the virtual networks linked to each.
  Red when a zone is linked to no network: nothing resolves through it.
- **Network** (each subnet it sits in): address range, **addresses in use** (red when full: new instances, nodes or
  endpoints can't get one), NSG, route table, NAT gateway, delegation, network policies for private endpoints, the
  virtual network's DNS servers, then the NSG's rules, inbound and outbound in their own tables, each by priority
  and followed by what Azure's default rules do (Deny in yellow; an Allow from the internet to a port in *Ports
  that are a warning when open to the internet* too, saying which), then **What these ports are** (see below), the routes (yellow when the next hop is an
  address nothing you can read holds; otherwise it names what holds it, such as the hub firewall) and the peerings
  (red when not Connected, yellow when not in sync).
- **Firewall** (what has one): whether it's reachable from the internet (the same reading as Browse's and Security's),
  public network access, default action, trusted Azure services, and every rule: IP and virtual network rules, a SQL
  server's ranges, a Web App's access restrictions (site and SCM), a Service Bus or Event Hubs namespace's rule set.

**A network resource** gets what it does and what it applies to:

- **Virtual network:** address space, DNS servers, every subnet with how full it is and what's attached, peerings,
  and the private DNS zones linked to it (none means private endpoint names resolve only through forwarding DNS).
- **NSG** and **route table:** the rules (inbound, then outbound) or routes, and every subnet and network interface
  they apply to.
- **Private DNS zone:** its A records with what holds each address. In a `privatelink.` zone, red when no endpoint
  holds it (left behind when one was deleted or recreated). The first 200 records.
- **Load balancer:** backend pools, rules, each backend's probe, and whether the frontend answers (data path).
- **Public IP:** its address, DNS name and what it's attached to: yellow when nothing (a DNS record or allow list
  still naming it points at nothing), red when its last change failed.
- **NAT gateway:** public addresses, idle timeout, the subnets using it, and connections that failed for lack of SNAT
  ports in the last 30 minutes (red above zero).
- **Azure Firewall:** private and public addresses, policy, threat intelligence, health now and peak SNAT port use
  (yellow under 100% health or at 80% ports).
- **VPN or ExpressRoute gateway** and **connection:** each connection's status as Azure reports it now (red when not
  connected) and the data through it.
- **Traffic Manager:** DNS name, routing, health check, and each endpoint's health (red when it fails its check).

**What isn't in a subnet** but still decides who gets through gets its access settings and what they apply to:

- **Log Analytics workspace, Application Insights:** whether data can be sent and queried from public networks, the
  workspace an Application Insights stores its data in, and each Azure Monitor private link scope it's in (its modes
  and private endpoints; a scope's name opens its own tab). With public access off and no scope to come in through:
  red for querying (nobody can) and for Application Insights' telemetry (refused), yellow for a workspace's
  ingestion (agents can't send it data).
- **Data collection endpoint:** public network access, its scopes, **What sends through it** (each data collection
  rule naming it, the workspace it sends to and how many machines are on it, then how many machines use the endpoint),
  and its ingestion and configuration names in *Check it from where you are*. Red when public access is off and it's
  in no private link scope: agents can't send through it, and the note says how many rules and machines depend on it. A **data collection rule** shows its endpoint's tab, or its workspace's when it has
  no endpoint (*Reached through …*).
- **Azure Monitor private link scope:** its access modes (*Private only*: networks using its endpoint reach only what
  it covers) and everything it covers, each opening its own Network tab; its private endpoints and their DNS as for
  any resource.
- **Front Door profile:** routes (domains, paths, origin group, protocol, HTTPS redirect); origins with their health
  probe and how many probes each answered in the last 30 minutes (red at 0%, yellow when some fail), and a private
  link origin's approval when Azure reports it; custom domains with their validation (yellow while pending or due for
  revalidation, since the certificate isn't renewed until it passes; red when rejected), certificate and minimum TLS;
  and the WAF policy on each domain. Red when every origin in a group is disabled. An endpoint shows its profile's
  tab; a classic CDN profile names its SKU only.
- **WAF policy** (App Gateway's or Front Door's): mode (yellow in Detection: it logs attacks and blocks nothing),
  state (yellow when off), managed rule sets, request body checks, exclusions, custom rules by priority, and what it
  protects (gateways, listeners, path rules, Front Door security policies).
- **Logic App:** who may call its triggers, read run inputs and outputs, or manage it (any address unless ranges are
  set; an empty list on triggers means only other Logic Apps), the addresses its actions and the region's managed
  connectors call out from (what partners allowlist), and its trigger endpoint in *Check it from where you are*.
- **Application security group:** the network interfaces in it and every NSG rule naming it. Yellow when rules name it
  and no interface is in it: they match no address. NSG rules everywhere show a group they name as their source or
  destination, e.g. `web-asg (group)`.
- **Network security perimeter:** its resources with their access mode (yellow in Learning or Audit: it logs what it
  would block and blocks nothing; red when Azure couldn't apply it) and each profile's access rules.
- **SQL virtual machine:** its VM's tab (*Reached through …*).

**What these ports are** follows every NSG's rules, wherever an NSG shows (a VM's, a scale set's, a subnet's, the
NSG's own page): each port or range in its rules once, what it is, where that comes from, and what it means. A name
comes from the first that knows it:

1. **Your settings:** *Port names* (`network.port_names`), for ports only your organization knows.
2. **This cluster:** when the NSG covers an AKS cluster's nodes (on their subnet or in the node resource group), the
   console asks the cluster which Services (port, NodePort, target port) and pods (container and host ports) use
   each port, e.g. `shop/payments (NodePort)`. If it can't reach the cluster, the table says why and shows the rest.
3. **Well-known:** a table of about 230 ports and ranges: internet basics, Azure services (SQL redirect, App Gateway
   infrastructure, API Management), Kubernetes and its networking, Istio and other meshes, monitoring tools, data
   stores. A port two tools commonly share names both.
4. Otherwise **Not a well-known port**, with where to name it and IANA's registry to look it up in (IANA lists who
   registered a port, which often isn't what runs on it in a cloud).

A range shows its own name (NodePorts) or the known ports it includes. Ports that need guarding (the kubelet,
read-only kubelet, Envoy admin, the Docker API, SMB…) say why, and are yellow when an inbound Allow rule lets them in.

And on every one:

- **Changes on the path:** what changed in the last 6 h to 30 days (changes stop at 14 days) on the resource and every
  network resource read for it, newest first, each naming where it happened. The window is the Timeline's, so
  picking one here changes both.
- **Check it from where you are:** one block per address and port: each name it goes by with what it should answer,
  then one test that the port opens, to copy for macOS or Linux (`nslookup`, `nc -vz`) and Windows
  (`Resolve-DnsName`, `Test-NetConnection`). Run them on the machine that can't connect; the console never runs them.

Something you can't read (a DNS zone in another subscription) is named under the page, and the rest still shows. Each
piece links to the Azure portal (↗).

### Nodes (AKS)

In pages. **The tab:** how the nodes are (*every node Ready*, pods on them not ready, cordoned), then
**the nodes to look at** first (its own state, a pod on it not ready, warning events, or Azure's), with **All N
nodes ›** for every node with a filter. Below them, **Azure's own events about the nodes' virtual machines** (Resource Health, cause *platform*, over
`aks.host_events_days`, 30: a failing physical server, a redeploy, host maintenance; when Azure gives a date to move
off a degraded server by, that node is red and first: by then Azure moves the VM itself and the node restarts with
every pod on it; once Azure says a VM is healthy again, with no date ahead, its node goes back to plain and is only named, with when),
the nodes the pool has replaced since with what Azure said about them, and **each pool's
health** (its scale set's health events; a click opens the scale set's **Instances** view). Then **Node pools**: each
pool's size and autoscaler range, CPU and memory reserved (the pods' requests) and used now against what its nodes
give pods, what's free to reserve and whether it can grow (amber past `aks.pool_requests_percent`, 80, only when it can't; the same
table as Workloads → Capacity, linked for what fills a pool). *To look at* counts each pool's *Nodes to look at*, in their colour and by
name when it's one, and those pools come first (Capacity counts only nodes not ready; *What Reserved and Used mean* folded above it).
**A pool's page** (its nodes' count opens it): the pool and its nodes. When
most of the pool's room is reserved, it says so first, yellow only if it can't grow: how much its pods have reserved (and the lowest and highest node), what they use
now, that the nodes themselves are healthy when they are, and whether the pool can still grow for a new pod.
**A node's page** (click its row, or its name on Workloads or in *Needs attention*): its row (pool, VM size, zone,
Ready or NotReady with the reason, pressure, cordoned and taints, CPU and memory reserved and used now, pods placed,
kubelet, node image and its age), then what runs on it: its pods, those not ready listed and the ready ones folded,
each opening like on Workloads (events, logs, YAML); the warning events about the node and its pods, newest first;
Azure's events about its virtual machine; its conditions, OS, kernel and runtime. A node's Reserved isn't amber:
the scheduler fills nodes on purpose, so the rule is the pool's; *Used now* past it is. Its label is the worst
of everything on its row (its own conditions, pods on it not ready, warning events, Azure's events), so it's never green beside a problem. Azure's events are read after the page shows (one Activity Log read per
pool's scale set, ~5 s for 40 nodes), so neither Nodes nor the cluster's Overview waits for them; nodes that
couldn't be read are said, never shown as clear. Without the Kubernetes API (a private cluster off VPN, a missing
role), it falls back to Container Insights' node inventory (readiness, pool, versions) and says so.

### Instances (scale sets)

For virtual machine scale sets, AKS node pools included: first its health now, from Resource Health
(**Unavailable now · since 12 min ago** and Azure's message), then **Instances now** (each VM with its node name,
power, health now, its health events and Azure's own, yellow until Azure says it's healthy again), **Removed since**, folded to one line (instances replaced in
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
workload** (with a namespace picked, click it to list that namespace's workloads; or type part of any name; its page opens), **Look back** (1 hour to 30 days, for restarts, OOMKilled and warning events; the workspace keeps 30 days
by default) and **More**: *Expand all*, *Collapse all* and *Export all workloads* (Markdown, PDF, CSV). Under it, a
*Showing:* line (and Reset), and on a page with more than one section a jump bar to each with its count. The tab's own
count is the workloads with problems: the ones Overview's light read finds, then What's wrong now's number once
Workloads has been read; Overview says that number too when it's higher than its own. **logs** opens under the row you clicked, one at a time (✕, Esc), JSON
lines as time · level · message, with a filter, errors-and-warnings only, wrap and copy. **OOMKilled** lists each kill (Container Insights over the look-back; the Kubernetes API's record of each container's
last stop, so without either a tool or Container Insights the kills What's wrong now counts are still listed) with its pod, node and time, and whether the container hit its own memory
limit or the node ran out (the kernel's message on the node, else memory just before), with the killed instance's
logs around the kill. With a monitoring tool picked in the Scope bar (New Relic's Kubernetes integration), its
kills join **the same list**, matched by the cluster's name, and *Seen by* says which source saw each one (a kill
both saw is one row with both): every kill in the look-back is counted (in the section's header and in What's wrong
now), the tool's newest 200 are listed and its newest 25 get memory readings. **Warning events** (BackOff,
FailedMount, a node's OOMKilling…) come from Container Insights over the look-back; without it, from the cluster
itself (what Kubernetes still keeps, about an hour); the monitoring tool's join the same list, with *Seen by*.
**All workloads** is one row each, those with a problem first: *Ready* is red when pods are short, *What's wrong now*
is the same verdict as that page (the worst line, the rest on hover), and *Setup advice* counts what Setup risks says
about it. **Capacity** starts with the problems across the cluster now (a Pending count names its pods, each opening its events), then holds the node pools (reserved against what they hold, used now) with **What fills the pools** folded
under them: each pool over `aks.pool_requests_percent` says why in words ("pods reserve 93% of its CPU, over the 80%
rule") with the workloads reserving most of it, what each reserves and uses now, then one list of the workloads
using more memory than they reserve, each once with the pools it runs in (the first evicted or OOM-killed when a
node fills); then **Top
consumers**: the workloads using the most CPU or memory now, against what they reserve, and the share of the
cluster they reserve and use; one using more memory than it reserves is amber, and one using
less of its CPU reservation than *CPU unused below* says so in plain text. A read that reaches a tool's own limit says so. The views
(*Workloads ›* What's wrong now, What changed, All workloads, Memory & scaling, Capacity, Setup risks, Pods & events) and the kind
buttons count what the namespace and the filter leave. **Pods** (a kind in All workloads) and a workload's own pods
show the CPU and memory each pod uses now, with its share of what it reserves and of its limit; sort by either to find
the one that stands out, since an HPA scales on the average over the pods and one hot pod can hide in it. "–" means no
reading for that pod. When that happens it's named in yellow on What's wrong now, the workload's page and Overview:
"1 of 10 pods uses 380% of its CPU request while the average is 56%" (a pod over `aks.hpa_overshoot_percent` of the
HPA's target, started at least 5 minutes ago, while the average is under the target). A pod **at its CPU or memory
limit** (over `aks.cpu_near_limit_percent` or `aks.memory_near_limit_percent` of it) is red in the same places: "3 of 10
pods over 85% of it", their names, and why no pod is added for it: the workload has no HPA, its HPA scales on CPU only, it's
at its maximum, or the average is under its target. An HPA never looks at limits. When the HPAs can't be read, no reason is given. A view's count is red when something behind it is critical,
amber for warnings. On *Pods & events*, **OOM kills** are one line per workload (how many, the last, on how many
nodes, its page one click away) with each kill folded under it.
**A workload's details** open in tabs. Another workload opens on *Overview*; the same one keeps the tab you
were on (*Open where I left off* in Settings keeps it for every workload): *Overview* (state, checks, HPA,
containers), *Pods & events*, *What happened* and *Memory & history* (read when opened), *YAML & changes* and *Dependencies*. *YAML &
changes* is read when opened and shows one thing at a time, picked from chips: the workload, **changes between
versions** (its pod template against any older revision Kubernetes keeps, only the changed lines; an env value
that changed reads `‹hidden: changed›`, never the value), its HPA and PodDisruptionBudget, a running pod (the first
one's YAML opens; pick another by name), the
ConfigMaps and ServiceAccount it uses (Secrets by name only), the Services that select it with the pods behind
each (ready or not), the NetworkPolicies that apply to it, and the namespace's LimitRanges (with what a container
gets when it sets no request or limit) and ResourceQuotas. Each has Find, Copy, its `kubectl` command, and Show
values for env and ConfigMap values and for secret-looking arguments and annotations (`--password x`,
`-Dspring.datasource.password=…`, an annotation key with *token*), which are hidden until asked; JVM flags such as
`-Xmx` stay visible. A pod's details have *Overview* and *YAML* tabs.
Its *Containers* say what each one has **reserved** (its request) and may use **at most** (its limit; *no limit* when none is set), what it
uses now, and why it last stopped. Red, as in *What's wrong now*: a container that can't start (a crash loop, an image that can't be pulled) and
one killed for memory within the look-back for OOM kills (Settings → AKS); an older kill is plain text.
**Where the numbers came from** is the first line of *What happened*, *What changed*, *Memory & history* and *Memory & scaling*: the source
(Container Insights, App Insights or the monitoring tool picked in the Scope bar), a link that opens it, and **Queries sent**, to copy
and run there. Requests, the HPA's history and an app's runtime memory have their own line, since they can come from another source.

**What happened** looks at 1, 3, 6 or 24 hours, up to now or ending at a time you pick, pod by pod: a chart of each
pod's CPU and one of its memory (its highest reading in each step, 1 to 15 minutes, its containers added up), with the
average over the pods, a pod's limit, the average at which the HPA adds pods, restarts (▲) and OOM kills (✕). Above each
chart, in words: the highest pod and when, the average at that moment, and for how long a pod was near its limit while
the HPA had no reason to add one. Then the pods running over the time, and **the pods side by side**: peaks, restarts,
OOM kills, requests, failed requests and average time, the node with how busy it is now, and how long the pod has
run (a pod that's gone says so). The readings come from Container Insights, else the monitoring tool; the limit, request
and HPA target are today's. Requests per pod come from Application Insights: up to 8 components in the cluster's
subscription are asked, those named like the workload first, and only requests that carry the pods' own names count;
else the monitoring tool's (New Relic's APM agents). Without either, it says so.
**Compared with** another time: the same hours a week earlier (picked at first), a day earlier, the hours just before, a
time you pick, or nothing. The table at the top has both times side by side: requests a minute (all pods, a pod's
average, the busiest pod's highest), failed requests, average time, pods running, CPU and memory (a pod's average and the
highest pod), restarts and OOM kills, with what moved most in words above it. Every rollout replaces the pods, so the
workload is compared; the page says how many pods ran in both times, and those show their earlier peaks in *The pods side
by side*. Nothing in the table is coloured: more isn't always worse. The charts add the other time's average (dotted) and
the last rollout when it was in the hours shown. How far back it goes is how long the workspace or the tool keeps the data;
when there is none, the page says so and still shows the time you asked for. With more than 60 pods, requests are of the
60 busiest and no total is given.
**Requests a minute, pod by pod** is a chart above CPU and memory: a pod that slows down or runs out of memory above a
certain rate shows it here. Under *Pods running*, **what the HPA did**: how long it was at its maximum, how long it asked
for more pods than were running, and when its minimum or maximum was changed. Only a monitoring tool keeps that history
(New Relic today); without one the page says so.
**Export Markdown / PDF** next to the tabs reads the workload again and saves every tab's numbers (overview,
checks, HPA, containers, pods, CPU and memory over 7 and 30 days, the requests its HPA targets need, runtime memory,
the pods' memory week, *What happened* over the hours picked there, else the last one) with the queries sent, times in UTC, to compare with the monitoring tool. Without the
Kubernetes API (off VPN), a workload opened from **Go to workload** still has *What happened*, *Memory & history* and the export,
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
included (`kubectl exec`, which needs `pods/exec`: the console never runs it, and Reader doesn't allow it); its pods with CPU and memory now, node, zone, restarts and last exit; its events. Below that, its CPU and memory
over 7 and 30 days (Container Insights, else the monitoring tool) with the pod request each HPA target needs to be
reachable (memory from its 30-day max, CPU from its 7-day p99), and, when the monitoring tool reports it, the app's
heap and process memory against the pod's, which shows memory held outside the runtime. Then **Memory over 7 days,
pod by pod**: each pod's working set hour by hour (its containers added up) on one chart, with ▲ restarts, ✕ OOM kills
and the last rollout, the 40 most recent pods drawn and every pod in a table with when it started, memory now and at
its peak, **growth** (MiB per hour since it started) and its restarts and OOM kills; and, for a Deployment, the 24
hours before its last rollout against the 24 after (memory per pod, pods running, restarts). From Container Insights,
else the monitoring tool; facts only, the console doesn't call anything a leak.

#### What changed (a Workloads sub-tab)

Every workload in the cluster in two times, what moved first: a first look when something broke and you don't know where.
The time bar is *What happened*'s, and a time picked on one is still there on the other; a workload's name opens *What
happened* over the same hours. Each row says what changed in words, then restarts (how many of its pods, and from when to
when: every pod within minutes of the others points at something they share), pods killed for memory, pods seen, a pod's
average CPU and the highest pod's memory, with what each was.

- **What counts:** any difference in restarts or pods killed for memory; pods, CPU and memory at 200% of what they were or
  more, or as far below (`health.baseline_change_percent`); and workloads that are new or gone. CPU under 50m and memory
  under 64 MiB in both times isn't counted. The rest is folded under *about the same*.
- **Order:** more pods killed for memory, more restarts, new and gone, then the biggest moves.
- **From** Container Insights when it has both times, else the monitoring tool for both: one tool's numbers are never
  compared with another's. Jobs aren't listed. It works without the Kubernetes API.
- **Pods seen** counts every pod that ran in those hours, so a rollout raises it.
- **Nothing kept for the other time** (a cluster younger than a week, say): **Compare with the hours just before** does it in
  one click.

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

### Capacity planning (AKS)

Help with an API's CPU, memory and pods, worked out from the cluster's own numbers. Kubernetes places and scales pods
by what they **request**, so the answers start from requests, the pods' real use and the room on the nodes. Everything
is a suggestion: nothing is changed, and each answer ends with the values to copy. The tab adds no red or yellow of
its own (its *Needs attention* list is Workloads' findings, already on Overview). It opens on **What do you want to
do?** with three paths, and the room on each node pool below them.

**Fix an API that's struggling** (opens first when Workloads flags something). *Needs attention now* lists what
Workloads flags for scaling, CPU or memory and APIs with pods waiting for room; *Why, and how to fix it* on one, or any
API from the list under it, reads its numbers and its last 30 days (Container Insights, else the monitoring tool picked
in the Scope bar; without either it says the numbers are this minute's). The page goes to the answer, under the list:

- **A headline** that names the cause, e.g. "cart-service runs 12 pods, its maximum: its pods use more CPU than they
  reserve."
- **Its numbers**: pods against the HPA's range, what one pod reserves, CPU in use now and at the busy hour (one pod's
  7-day p99 × the pods running), the memory a pod holds (30-day max), and the HPA's own sum: pods it asks for =
  ⌈running × reading ÷ target⌉, and whether its maximum caps it.
- **Why**: each cause in its numbers: pods using more CPU than they reserve, an HPA scaling on memory (which doesn't
  drop), a CPU target below 50%, more pods needed than the maximum allows, pods waiting for room, a CPU limit holding a
  container back.
- **Fixes, worked out**: *Leave it as it is* first, then each fix that applies (reserve what it uses, allow more pods,
  aim higher, scale on CPU and reserve the memory it holds), each placed on the pool's nodes at the busy hour: pods
  then, what the HPA would read, new nodes and whether the autoscaler can add them, their list price, and what to watch
  out for. The one matching the first cause is marked *Suggested*. Under it, the total the pods reserve at the busy
  hour whichever you pick (busy-hour CPU ÷ target), and *How each is worked out* with every formula filled in.
- **Also worth changing**: memory request and limit, a CPU limit it's held at, from the busy hour.
- **Try it** opens the fix in *Check a change*, checked straight away. **Export Markdown** or **PDF** saves the
  diagnosis, e.g. for the change ticket.

**Plan a new API.** Start from blank values, from **an API that runs here, sized from its real use** (each request its
busy hour plus the spare room setting, memory limit equal to the request, no CPU limit), or **Paste a Deployment** in
YAML or JSON (a Deployment or StatefulSet and its HPA, CPU target included).

**Check a change.** Pick a running API: its values as it runs now fill the form; change them and Check. The answer
starts with **Now against the change** (pods in each case, what one pod and all pods reserve at their most, new nodes,
quality of service, the nodes' list price).

**The form** (both): namespace, node pool (the first User pool if blank), *Pods at the busy hour* if you know it, a
fixed replica count or an HPA's minimum, maximum and CPU target, each container's requests and limits, the rollout's
max surge and max unavailable (a percentage rounds as Kubernetes does: surge up, unavailable down), and the containers the namespace's pods get as they start (a mesh's proxy), counted
unless you untick them. **The answer**: whether the pods fit on the nodes running now in each case, how many new nodes
they need and whether the autoscaler can add them, with where each pod goes; **Suggestions for these values** (a
missing request, no memory limit or one far above the request, a tight CPU limit, a single pod (or fewer than the
pool's zones), an HPA target outside 50–85% or a narrow range, a pod bigger than a node or leaving most of one empty,
a rollout that can't proceed, no PodDisruptionBudget), each with *Apply*, plus *Apply all*; the extra pods a rolling
update runs; one pod's size and quality of service; what else could run out (vCPU quota, subnet IPs, the namespace's
ResourceQuota); limits against the pool's size; the list price of the new nodes; what isn't counted; the YAML values
to copy. **Export Markdown** or **PDF** saves it.

**Room on each node pool**: VM size with its vCPUs and memory (Azure's size list for the region), nodes now and the
autoscaler's min–max, free CPU and memory, the most room on one node, what the DaemonSets take on every node, the
subnet's free IPs and the list price of a node a month. Click a pool for its nodes (free room, free pod slots, limits
against the node's size) and each node's pods. Under it, the region's vCPU quota for the pools' families, and **Try
another VM size or maximum for a pool**: today's pods packed onto nodes of another size, how many nodes they'd take and
the price either way.

A VM size is never typed into the console: vCPUs and memory come from Azure's size list (kept a day), and an empty
pool or another size uses a node of that size in the cluster, else the size scaled by this cluster's measured share
the node keeps for itself, marked as an estimate. Prices are Azure's public list prices (pay-as-you-go Linux), on the
public cloud only. Suggestions leave the spare room set in Settings → AKS (15%).

### Application Insights

For a component, or a Web or Function App through its component: the last 1 hour to 30
days, by role, against the same window a week ago for windows up to 7 days; failing operations, exceptions, failing dependencies,
availability tests, and the queries sent. On an app it says which component it used and how it found it.

### ServiceNow and monitoring tools

**ServiceNow** and one tab per **monitoring tool:** the records and entities that name this resource.

### Details

Type-specific facts, e.g. Key Vault expiry (names only), a SQL database's limits. **Problems come first**, as on Network:
sections with something red, then yellow, then the rest in their usual order, and the same for the rows inside. A section that
says who failed and why stays under the problem it explains. Every section folds by its
heading (click it again to open it). One you fold stays folded on the next resource of the same type, unless it shows
red or yellow there; *Open where I left off* in Settings decides whether that's kept between visits. A jump to a folded
section opens it. Click any table's header to sort by it; a table over 15 rows scrolls in its own box under a filter
box that keeps the rows with what you type.
A **web or function app** shows, for an incident:

- **App:** state, runtime (red past its end of life, yellow near it or deprecated, judged as on the Vulnerabilities
  tab from Azure's runtime list), Always On, the health check path and, when one is set, **Health check, last hour**: how
  many instances failed checks and the lowest result (yellow; red when one failed every check for 5 minutes).
  **Instances now** (a running app): how many, and their availability zones when Azure names them.
- **Functions host** (a running function app or Logic App Standard): the host that runs the functions has its own
  state, which the app's *Running* doesn't show. Red when it's in error, with Azure's reason (for example "Key based
  authentication is not permitted" on the storage account it needs): no function runs. Also the Functions runtime
  and extension bundle versions, yellow below 4.x (out of support; a setting, so not in Needs attention). Asked with
  a 10-second limit, as some hosts are slow to answer; past it, it says so and Refresh asks again.
- **Custom domains:** each domain with the certificate it serves and when it expires (yellow under 30 days, red under
  7), the Key Vault it comes from, or that it's a managed certificate Azure renews; a domain with no certificate is
  yellow.
- **Last deployments:** the newest three, when, how it went and what deployed it, with the one live now; yellow when
  the latest failed (the one before keeps running).
- **Deployment slots.**
- **Functions** (a function app): what starts each one, in words: *HTTP POST, needs a function key*, *timer: every
  day at 02:30* (UTC unless the app sets `WEBSITE_TIME_ZONE`), *Service Bus queue orders*, *new or changed blobs in
  uploads/{name}*. A name kept in an app setting says which setting (the console never reads app settings). A
  disabled function is yellow. Durable Functions' orchestrators, activities and entities are counted in one line;
  the first 40 functions are listed.

A **Redis cache** shows, for an incident:

- **Cache:** version, shards, replicas, the eviction policy in words ("noeviction: when full, writes fail: nothing is
  removed"; yellow when memory is already at 80% or more), the client limit per shard, host.
- **Load, last hour,** at its worst (on a clustered cache, the busiest shard, named): server load and memory used
  (yellow from 80%, Microsoft's guidance for timeouts; red at 100%), connected clients against the cache's own
  limit, keys evicted (yellow: the cache is full for its policy) and expired, then each error Redis reported with
  what it means (data loss red, a failover yellow).
- **Patch schedule** (yellow when none is set: Azure patches at any time) and **Geo-replication** when linked.

Never its access keys, nothing inside the cache.

An **Azure Managed Redis** cache (Redis Enterprise) shows, for an incident:

- **Cache:** its state (Running is green, a failed operation red, anything else yellow), SKU, high availability
  (off is yellow, as how it's set up: no replica, a node failure loses the data), zones, Redis version, host.
- **Load, last hour,** at its worst: server load, memory used and the busiest node's CPU (yellow from 80%, red at
  100%), connected clients (not coloured: Azure publishes no limit for this tier), keys evicted (yellow), the slowest
  5 minutes of latency, a shard's replica link down (red) and, when a database is geo-replicated, geo-replication
  unhealthy (red).
- **Databases:** each one's state, eviction policy in words, persistence (none: the data lives only in memory),
  clustering in words, whether access keys still work, and each geo-replica with its link state.

Azure doesn't publish Redis's `errors` metric for this tier, so failovers and data loss aren't listed. An
**Application Gateway** shows, for an incident (its last hour,
from Azure Monitor, with Reader):

- **Backends now:** each backend pool with how many of its hosts are healthy in the newest 5 minutes (red when none
  is: requests to it get 502 Bad Gateway; yellow when some aren't), then the backend servers that answered 5xx, the
  most first. Overview lists an unhealthy pool once, even when the gateway's own health check already says so.
- **Responses:** requests by status group, and the 5xx judged by their share once there are enough of them and by
  their count at any volume, so a quiet hour's 3 errors in 10 stay uncoloured and 2,000 in a billion turn yellow
  (Settings → Thresholds → Server errors (5xx), with examples).
- **Web application firewall:** its policy and mode (Detection yellow, as how it's set up), requests let through and
  blocked, the managed rules that matched most with what each looks for ("942100: SQL injection"; one blocking a
  lot from everywhere can be a false positive stopping real users), the custom rules that fired and where blocked
  requests came from. Never coloured: blocking is its job.
- **Listener certificates:** each one with the listeners it serves and when it expires (yellow under 30 days, red
  under 7), read from the gateway, or for Key Vault ones from the Secrets tab's kept list of that vault (no new read;
  until Secrets has read it, it says to open Secrets). One no listener uses is shown uncoloured.
- **TLS:** the lowest version it accepts (TLS 1.0 or 1.1 yellow, as how it's set up) and connections per version.

A **Cosmos DB account** adds, for an incident:

- **Account** in words: provisioned or serverless, the consistency level and what it means, writes in one region or
  every region, automatic failover, continuous or periodic backup, and whether account keys still work.
- **Requests** by database/container over 24 hours: throttled (429), server errors (5xx), timed out, refused or not
  signed in, each with the containers seen most, yellow (red for Azure's own errors) only while it happens in the last
  hour. Not found, bad request, conflict and partial batch answers are normal and stay neutral. Then the requests in
  24 hours and availability at its lowest hour (yellow below 100%).
- **Who was throttled or failed** (only when the day had one): from the account's request logs in its workspace
  (DataPlaneRequests, or MongoRequests; either table layout), by caller (an app or person by name, otherwise *someone
  with the account key*, the read-only key or a resource token, and their address), the app (its user agent), the
  container, the operation, how often, the RU charged and when last. When the account doesn't send those logs, it
  says so without querying.
- **Throughput:** each database's shared RU/s (fixed, or autoscale with its maximum), then one row per container:
  its own RU/s or the database's, its busiest partition (the highest share of its RU/s a partition used in an hour:
  100% with no throttling is fine, 100% with 429s needs more RU/s or a better partition key), its 429s in 24 hours,
  its partition key and time to live. Mongo, Cassandra, Gremlin and Table accounts read their own lists.
- **Regions:** each region's priority, whether it takes writes, zone redundancy, and with a second region how far
  behind each one was at its worst hour.

A **SQL database** adds, for an incident:

- **Database:** online, or paused (a serverless database waking on the next connection is not a problem), its tier in
  words (*Standard S1 (20 DTUs)*, *General Purpose serverless: 0.5 to 4 vCores with load, pauses after 60 minutes
  without use*, or which elastic pool sets its limits), zone redundancy, read replicas, size limit, backup copies,
  and the space it uses against its limit (red past 95%; the file space Azure reserved isn't coloured).
- **Load, against its limits:** DTU (on a DTU tier), CPU, data reads, log writes, workers, sessions, memory and
  storage, each at its highest 5 minutes in the last hour and over 24 hours: yellow from 80% in the last hour, red
  from 95%, with what happens at 100%. Memory is never coloured: SQL fills it with cache by design.
- **Connections** over 24 hours: failed on Azure's side (red), failed on the client's side, such as a wrong password
  or a database that doesn't exist (yellow), blocked by the firewall and deadlocks (yellow), each only while it
  happens in the last hour; then how many connected and availability at its lowest hour.
- **Deadlocks, blocking and timeouts** and **Errors**, from its logs in a workspace (Errors, Deadlocks, Blocks,
  Timeouts): each deadlock's app, what it was doing and the lock it waited for on both sides, with the isolation level
  (Azure hides table and login names); blocking with its longest wait and lock; timeouts by how many queries; errors
  by number with what they mean. Only errors that say the database is in trouble (a full log, out of space, a
  resource limit, Azure throttling it) turn yellow or red, while they happen; the rest come from the app's own queries.
  Values in error messages show as *(hidden)*; query text is never read. When the database doesn't send those logs,
  it says so without querying.
- **Tuning:** what Azure applies on its own (index creation, unused index removal, plan fixes) and the suggestions
  waiting (create or drop an index, with the table, columns and estimated gain); yellow, as how it's set up, when
  suggestions wait and Azure applies nothing by itself.
- **Geo-replication:** each copy's partner and state.

A **SQL server** shows its **Server** in words (its Entra admin, whether SQL logins with passwords still work,
minimum TLS (yellow below 1.2, as how it's set up), public network access, how many firewall rules and whether one
lets any Azure service in, auditing), its **Databases** with tier, status and busiest hour of CPU (DTU on a DTU tier)
over 24 hours (one yellow or red line per database busy in the last hour, one per database not online; read for the
first 50), its **Elastic pools** with size, databases, busiest hour, storage and what each database gets (yellow or
red when a pool is busy in the last hour: every database in it slows down), and its **Failover groups** (partner,
automatic or manual failover, databases, state).

An **elastic pool** shows, for an incident:

- **Pool:** state, its size in words (*Standard, 1,200 eDTUs*), what each database gets, max size, how many databases
  it holds, and any that aren't online (yellow).
- **Load, against its limits:** the same limits as a database (DTU or CPU, data reads, log writes, workers, sessions,
  storage), the last hour and 24 hours, yellow from 80% and red from 95%.
- **Busiest databases:** each database's share of the pool, so a pool at its limit names who is using it (*orders:
  60% of the pool's DTU*). A database at its own per-database cap is yellow: it can't use more even when the pool
  has room.
- **Databases:** every database in it with status, busiest 5 minutes and max size.

An **API Management service** adds, for an incident:

- **Service:** its state (red when provisioning failed: Azure refuses changes on it), tier (*Developer: no SLA*),
  regions with their units, network mode, and stv1 (yellow, as how it's set up: Azure retired it). Capacity per region
  (on v2 tiers the gateway's CPU and memory), at its highest 5 minutes in the last hour and over 24 hours, yellow from
  80% in the last hour, red from 95%. In a virtual network, whether it reaches the Azure services it needs to run (its
  storage, Key Vault for certificates, Entra ID for sign-ins, where it sends logs; not your APIs' backends), each named
  as Azure names it: red only for one not reached once in the last hour, as single 5-minute readings flip.
- **Requests** over 24 hours: server errors (5xx) split into those its backends answered and those the gateway made
  itself (no backend answer: unreachable, timed out, or a policy failed), coloured in the last hour by the thresholds
  shared with Application Gateway (Settings → Thresholds → Server errors (5xx)); refused (4xx, the caller's mistake, never coloured);
  why requests failed, in Azure's reasons put in words, each with whose side it's on (*Failed because the subscription
  key is wrong: the caller's side*; the backend's side; the service's own policy; a reason not described here shows
  Azure's name alone); the APIs with the most 5xx;
  and the average time in the last hour with how much of it the backend took.
- **Which backend failed and why** (from its gateway logs in a workspace, GatewayLogs): which backends failed in the
  last hour, then each API and operation with the backend host it went to, what the gateway and the backend answered
  (– when the backend never did), why it failed with the policy step where it happened, whose side that is, how often
  and when last.
  Never URL paths, queries, headers or bodies. When the service doesn't send those logs, it says so without querying.
- **What it holds:** how many APIs, products, backends (with circuit breakers and load-balanced pools) and
  subscriptions; suspended and expired subscriptions (calls with their keys are refused) by name and what each is for
  (*unnamed (ID 674f…, a developer portal user's), for product starter* when nobody named it); active ones expiring
  within 30 days (yellow, red under
  7); where it sends telemetry (logger types only); a table of its backends with their address (no query string),
  where backends with the same title, address, kind and circuit breaker are one row with how many and their names
  (services often hold many identical copies under other names; a policy picks one by name); the first 50 rows.
  Never subscription keys, named values or logger credentials.
- **Certificates and domains:** lines only for what needs attention: a custom domain's certificate under 30 days
  (yellow; red under 7 or expired: callers refuse it); a certificate a backend presents, yellow under 30 days or
  expired (only a backend that checks it refuses the call); the expired ones no backend uses in one uncoloured line (a
  policy still might); one green line when none of them expires within 30 days. Then a table of every custom domain's
  certificate and every one uploaded to it, soonest to expire first: the certificate (a domain's host name, else its
  subject's CN, else its name in the service), what it's used for (*custom domain: gateway*, *uploaded; 2 backends
  present it*, *uploaded; no backend uses it*), when it expires, and whether it's kept in Key Vault or the service.

A **Front Door profile** (Standard or Premium; a classic CDN profile shows only the generic lines) adds, for an
incident (its routes, origins' probes and domain validation are on the Network tab):

- **Requests** over 24 hours: requests, server errors (5xx) coloured in the last hour by the thresholds shared with
  Application Gateway and API Management (Settings → Thresholds → Server errors (5xx)), the origins with the most 5xx with the ones failing
  now first, the endpoints with the most 5xx, refused (4xx, never coloured), the average time in the last hour with
  the origin's own share (cached answers skip it), and how much it served from its cache. Azure counts a 5xx the
  origin sent and one Front Door made itself (a timeout) the same way, so the next section tells them apart.
- **Which origin failed and why** (only when the day had a 5xx; from its access log in a workspace,
  FrontDoorAccessLog): which origins failed in the last hour, then each route and domain with the origin it went to,
  the status sent back, why it failed in words (*the origin took longer than the 60 s Front Door waits*, using the
  profile's own timeout), whose side that is (the origin's, the caller's, or Front Door's own rules; a reason not
  described here shows Azure's name alone), how often and when last. Never paths, queries, client addresses or
  headers. When the profile doesn't send that log, it says so without querying.
- **Web application firewall** (when a policy is attached): its requests by what it did (allowed, blocked, logged
  only, challenged) in the last hour and over 24 hours, and the rules that acted most, each with what it looks for
  (*SQL injection*). Blocks are its job, so they turn yellow only when the last hour has 3 times the usual hour and at
  least 100: an attack, or a rule stopping real users.
- **Certificates and domains:** a certificate Azure manages renews by itself, so it's red only once expired while it
  still serves a domain (callers get a certificate error; it says when a domain that isn't validated stopped the
  renewal), and yellow within 30 days while a domain it serves waits on validation. Your own from Key Vault: yellow
  under 30 days, red under 7. One pinned to a version (a renewed one in Key Vault isn't picked up) is yellow as how
  it's set up, listed after the problems. One green line when nothing needs attention. Then a table of every
  certificate, soonest to expire first: what it serves (*no domain* for a leftover), managed by Azure or your own, when
  it expires, and how it renews (*automatic*, *the latest version from Key Vault*, *pinned to version 3f9c2a*).

A **container app** adds, for an incident (its replica range and scale rules are on Scaling):

- **Revisions and replicas:** what serves its traffic now. A latest revision that failed to deploy, with Azure's error
  (yellow while an older one still serves the traffic, red when none is ready); a revision that failed (red with traffic,
  yellow without) or is degraded (yellow); one with traffic and no replica running (red, unless its rules scale it to
  zero); a container not ready in some replicas (yellow) or in all of a revision with traffic (red), with Azure's
  state (*CrashLoopBackOff*) and its restarts. Then a table of every active revision's replicas and containers: traffic,
  ready, state, restarts, started.
- **Requests and resources** over 24 hours: requests, server errors (5xx) coloured in the last hour by the shared
  thresholds (Settings → Thresholds → Server errors (5xx)), the revisions with the most 5xx, restarts (yellow while
  any happened in the last hour), each replica's busiest CPU and memory against its containers' limits (yellow from 80%,
  red from 95% in the last hour: a container at its memory limit is killed), and the average time to answer.
- **Why it restarted or failed** (only when the day had a restart or a 5xx, or a replica isn't ready): from its
  environment's system logs, Azure's own events by revision: what happened in words with the exit code
  (*a container stopped: killed for using all its memory*), whose side that is (the app's own code, how it's set up,
  the environment's capacity; a reason not described here shows Azure's name alone), how often and when last. Never the
  app's own output (console logs) or a message's text. When the environment keeps no logs, or its diagnostic settings
  don't send them to a workspace, it says so.
- **How it's set up:** ingress (public or inside its environment, the port; plain HTTP accepted is yellow, as how it's
  set up), address rules, one revision at a time or side by side, each container's image, CPU and memory and its
  probes (without its own, an app with ingress gets Azure's default checks, which only see the port open), and how it
  signs in to its registry (a managed identity, or a password by name only). Never environment variables or secrets:
  a revision's template, which repeats them, is dropped as it's read.

A **Container Apps environment** adds its **Environment** (a failed change or upgrade in red with Azure's error,
where its logs go: kept nowhere is yellow, as how it's set up, since a crash then leaves no record of why), its
**Workload profiles** (each dedicated profile's nodes now against its range; yellow at its maximum in the last hour:
new replicas wait for room), its **Certificates** (yours by expiry, red when Azure says one isn't valid; Azure's
managed ones renew themselves, yellow only when one couldn't be issued, with Azure's reason), and **Which apps
restarted or failed, and why**: the system-log events of every app and job on it. Its apps and jobs, with their
health, are on its Overview under *What runs on it*.

An **Azure OpenAI** or **AI Services** (Foundry) account adds, for an incident (any other AI service, such as Language,
Translator or Document Intelligence, adds only **What it is**: the service in words with its kind, and that it has no
model deployments, so a name with "openai" in it doesn't make the missing sections look like a fault):

- **Deployments and models:** a deployment Azure disabled because its model version retired (red: calls to it fail),
  one disabled for another reason or whose last change failed (red); a model version retiring within 60 days for that
  deployment's type (yellow, red within 7; the 60 is Settings → Thresholds → Vulnerabilities → *AI model retirement
  turns yellow*) when calls to it fail from that date: it's set not to move to a newer version, or it's provisioned
  (PTU) or batch, which Azure never upgrades whatever the setting says. One Azure will move to the default version that
  day is listed without colour (calls keep working, on a newer model). Each of these lines says how often the deployment
  was called in the last 24 hours, so a retirement that breaks an app stands out from one nothing uses. Then a table of every deployment: model and version,
  type (Standard, GlobalStandard, provisioned…), capacity (*30,000 tokens a minute*, *50 PTU*), state, when Azure
  retires its version (*not announced* when no date is set), how it upgrades (*never (provisioned)* for PTU) and its content filter (*Azure's default*
  or a custom one), retired and failed deployments first, then by retirement date.
- **Requests and throttling** over 24 hours: requests, each deployment throttled (429) on 1% or more of its requests in
  the last hour (yellow; Azure's SDKs retry a few), server errors (5xx) by the shared thresholds (Settings → Thresholds →
  Server errors (5xx)), refused (401, 403, never coloured), each deployment's busiest minute in the last hour against its
  tokens a minute (yellow from 80%, red from 95%), a provisioned deployment's use (yellow from 80%, at 100% it
  throttles), and the average time to answer.
- **Who was throttled or failed** (only when the day had a 429, 408, 401, 403 or 5xx; from its request logs in a
  workspace, RequestResponse): the caller (an app or person by name, else *someone with a key*) and the address it called
  from, the deployment, what it asked for, why it didn't work, how often and when last. Never prompts, answers or
  paths. When the account doesn't send those logs, it says so without querying.
- **How it's set up:** key access (on is yellow, as how it's set up: a key can't be traced to a person or app; its keys
  are never read), its own address name, and for AI Services its Foundry projects.

A **Container Apps job** adds its **Runs** over 24 hours, newest first: how it starts (a schedule in words, *every hour
at minute 0*, with its expression), its time limit and retries, the latest run in red when it failed (Azure's reason and
each container's exit code in words) or yellow when it has run past its time limit, how many runs failed (earlier
failures followed by a success aren't coloured), and a table of runs with status, start, how long each took and why it
failed; **Why its runs failed** from the system logs, when a run failed; and **How it's set up** (containers and
registry, as for an app).

A **container registry** adds, for an incident:

- **Pulls and pushes** over 24 hours: how many failed (yellow: a wrong image name or tag, no permission, a blocked
  network; red when none worked in the last hour). A count Azure refused to give says *not readable*, never *none
  worked*.
- **Storage and limits:** storage used against what the SKU includes (more is billed, not refused), the storage limit
  (yellow from 80%, red from 95%: pushes fail there) and each count limit in use (webhooks, rules, scope maps, tokens;
  one reached is yellow, as how it's set up: none can be added).
- **Replications:** every region it's in, its home region first and marked *(home)*, each red when it failed (with
  Azure's message), yellow while still syncing (a pull goes to the nearest replica, which can serve old images or none).
  One region only says so.
- **Tasks:** its newest 20 task runs; one that failed in the last 24 hours is yellow with Azure's error, older ones are
  listed plain; tasks turned off are named. A task's steps and credentials are never read into the page.
- **What pulls from it:** web apps and container apps whose settings name its login server, and AKS clusters whose node
  (kubelet) identity has a role on it, its resource group or subscription, each with how it signs in (its managed
  identity, a username and password by name only, the registry's admin password, or the roles it holds). An app using
  the admin password while the admin user is off is red: its pulls are refused. A cluster pulling with an image pull
  secret isn't seen.
- **How it's set up:** SKU, login server, the admin user and anonymous pull (on is yellow, as how it's set up), public
  network access, how long untagged images are kept, soft delete, content trust, **geo-replication** in one line
  (*canadacentral (home) and canadaeast, all ready*, or *none: one region only*) and zone redundancy. Its repositories
  and images aren't listed: that takes the registry's own API and AcrPull, which Reader doesn't give. Image
  vulnerabilities, and a vulnerable image's tags, are on Vulnerabilities.

A **Databricks workspace** adds, for an incident:

- **Workspace:** its state (red when its last change failed: Timeline shows Azure's reason), its address and when it was made.
- **Job runs** over 24 hours, from its jobs log: each job task whose last run failed (yellow), by the job's ID (the
  name is only in Databricks), how the job starts (on a schedule, when a file arrived, or *by a person or another
  service*, such as Data Factory, when it has no schedule of its own) and Databricks' error; a task that failed and then
  succeeded is listed without colour. Then failed runs against runs that succeeded. Who started a run isn't shown.
- **Clusters** over 24 hours, from its clusters log: creates, starts, resizes and edits refused or failed, with the
  error (yellow while it happens in the last hour). A start refused because the cluster was already starting is
  normal and has no colour.
- **Refused access** over 24 hours, from its accounts and Unity Catalog logs: sign-ins refused (401) and permission
  denied (403), by action, yellow while it happens in the last hour. Not found (404) is normal and left out.
- **How it's set up:** its VNet and two subnets (or Azure's own network), whether cluster nodes have public IPs, the
  NSG rules Azure adds, Unity Catalog's access connector and identity, infrastructure encryption, enhanced security,
  the managed resource group and its storage (DBFS). Its private endpoints are under *Private endpoint connections*;
  the clusters' virtual machines are on Overview under *What it runs on*.

The job, cluster and access sections come from one query of its logs, run only when its diagnostic settings send
them to a workspace; otherwise the tab says so without querying.

A **Recovery Services vault** adds, for an incident (four Resource Graph queries side by side, no vault reads):

- **Backups:** each protected item's last backup, problems first. Red when it failed, with Azure's reason and what
  to do; a failed item still says *Protected* in Azure's lists and stays failed until a backup works. Yellow when
  the last backup is older than its policy's warning threshold. A stopped backup (data kept) has no colour.
- **Backup jobs** started in the last 24 hours: red when one failed (with its error), yellow when it finished with
  warnings or was cancelled.
- **Site Recovery:** each machine copied to another region, as Azure rates it (red Critical, yellow Warning) with its
  errors and how old its newest recovery point is. *No test failover in 180 days* is said once, without colour: only
  a drill clears it, so Azure's Critical for that alone isn't repeated.
- **Alerts still firing:** backup and Site Recovery alerts on the vault, with what Azure recommends, without colour:
  Overview's fired alerts already count them.
- **How it's set up:** storage redundancy, cross-region restore, soft delete (off is yellow as a setting: a deleted
  backup can't be brought back), enhanced security, immutability, multi-user authorization.

A **Logic App** (Consumption) adds, for an incident:

- **Runs** started in the last 24 hours (up to 50): how many failed and, for the newest three, the action that
  failed (the inner one, not the loop or scope around it) and its error. Yellow while the newest run failed; a
  workflow that worked since is listed without colour. A workflow turned off says so. Run inputs and outputs are
  never read: they can hold business data.
- **Its connections:** each API connection it signs in with and its status. Red when one can't sign in (an expired
  or refused sign-in, with Azure's reason) and the workflow is on: every action through it fails.
- **How it starts:** its triggers' type and schedule (never their inputs); a schedule set by the workflow's
  parameters is the one Azure worked out from them.

An **API connection** adds whether it can sign in (red only when a workflow that's on uses it; a broken connection
nothing running uses has no colour) with Azure's reason, what it connects to, and **Used by**: the Consumption
workflows that use it. A Standard Logic App keeps its connections in its own files, which aren't read, so a
connection no Consumption workflow uses says so and may be left over.

A **Logic App (Standard)** adds **Workflow runs** to its app Details: each workflow's failed and successful runs over
24 hours from Azure Monitor, yellow when runs failed in the newest hour and none worked. Which action failed is in
the app's run history, which the console doesn't read.

A **private endpoint** adds:

- **Connection:** its state (yellow while waiting for approval; red when refused, disconnected or failed) and what it
  reaches. When that resource no longer exists the endpoint is red and left over; when it's only in a subscription
  you can't read, that's said without colour.
- **Addresses:** each name it answers on with its private address, its subnet and VNet, and its network interface.
- **DNS:** the private DNS zones and records Azure keeps for it. No zone group is said without colour: many
  companies register these names in their own DNS, which the console can't see.

A **managed identity** (user-assigned) adds:

- **What uses it:** resources that attach it and AKS clusters whose nodes run as it, in every subscription you can
  read. Used by nothing at all, with no federated credential either, is said without colour as a possible leftover.
- **Federated credentials:** who outside Azure signs in as it without a secret, in words: an AKS cluster's service
  account and namespace (the cluster found by its issuer; one you can't see is said so), an Azure DevOps service
  connection, a Terraform workspace and its run phase, or a GitHub repo and branch or environment.
- **Identity:** its client and principal IDs. Its roles are further down, under *Identities and the Azure roles they hold*.

A **virtual machine** adds, for an incident:

- **Virtual machine:** its power in words (stopped and deallocated isn't billed for compute; stopped but not
  deallocated still is), a last change that failed (red, with Azure's message), the VM agent while it runs (not ready
  is yellow: extensions, backups and Run Command need it), its own health report when it sends one (unhealthy is red),
  and planned maintenance you can start yourself (yellow, with the dates).
- **Extensions:** each one installed on it; a failed one is yellow with Azure's message. A Custom Script or Run
  Command extension's message is never shown, since it can carry the script's output.
- **Disks:** the OS disk and each data disk with its size, type and caching, and how close it came to its IOPS and
  bandwidth limits in the last hour (yellow from 95%: at the limit Azure slows the disk down).
- **Backup and Site Recovery:** its backup and its copy in another region as the vault reports them (a failed backup
  is red, one older than its policy allows yellow). Not backed up is said without colour.
- **Patching:** missing critical and security updates from Azure Update Manager's last check (yellow), a failed check
  and a restart that installed updates wait for (yellow). A VM Update Manager doesn't assess is said so.
- **How it's set up:** size, zone or availability set, OS, security type (Trusted Launch with secure boot and vTPM),
  boot diagnostics, Spot or regular, license and when it was created.

A **managed disk** adds:

- **Disk:** what it's attached to; a disk whose VM is deallocated (Reserved); a disk attached to nothing, said without
  colour with how long and what it costs (*nothing for 74 days, still billed: 512 GB Premium_LRS*); and an **open
  export link**, red: anyone with the link can download the whole disk until the export is revoked. A disk that is
  Site Recovery's replica of a machine says so without colour, with the machine's replication state: Site Recovery
  keeps that link open to copy into it.
- **Use, last hour** (when attached): reads and writes added up against its IOPS and bandwidth limits, yellow from
  95%; above 100% it was bursting.
- **Snapshots:** snapshots taken of it, newest first.
- **How it's set up:** size, type and performance tier, limits, on-demand bursting, encryption in words, whether
  export links are allowed and from where, what it was created from and when.

A **Data Factory** adds, for an incident:

- **Runs** over 24 hours: each pipeline with failed runs and each activity inside one that failed (*CopyOrders in
  NightlyLoad: Copy, 2 failures*), with whose side Azure says it is (the pipeline's settings or its data, Azure's side, a
  service it called), failed trigger runs (each yellow), and runs that succeeded or were cancelled.
- **Why it failed** (only when something failed): from the factory's activity log in its workspace (ActivityRuns), each
  failed activity with Azure's error code, the newest message, how often and when last. When the factory doesn't send
  that log, it says so without querying.
- **Integration runtimes:** a self-hosted runtime (on your own machines) with no node online is red: every activity sent
  to it fails; one whose average CPU reached 80% in the last hour, or with activities waiting for a node, is yellow.
  Azure-hosted runtimes are listed.
- **Managed private endpoints:** each one's approval: refused, removed or not created is red (the factory can't reach
  that data store), waiting for the target's owner is yellow.
- **Triggers:** how many are started and which are stopped (no colour: stopping one can be on purpose).
- **Factory:** source control, and its entities (pipelines, datasets, triggers…) and size against Azure's limits
  (yellow from 80%, red from 95%: at the limit nothing new can be published). Linked services aren't read: their
  settings can hold connection strings.

An **App Configuration** store adds, for an incident:

- **Requests, last 24 hours:** requests in 24 h and the last hour; those Azure refused for the store's request limit
  (yellow in the last hour, red past 5% of that hour's requests: apps got an error instead of their settings; a Free
  store allows 1,000 requests a day, a Standard one may be throttled above 30,000 an hour); every answer by status in
  words (*not changed (the app's copy is current) (304)*), Azure's own errors (5xx) in the last hour in yellow, the
  request quota used (yellow from 80%, red from 95% in the last hour) and the slowest hour.
- **Who can read its settings:** how 24 h of requests signed in (Entra ID or an access key), whether access keys still
  work (anyone with a key or connection string can read it, and isn't named), and everyone holding a role that reads
  its settings on the store or above, each with what it is (*Managed identity (system-assigned) of Web App shop-api*)
  and where the role is. A role counts by its own permissions, so custom roles do too. A request signed in with Entra
  ID comes from one of them.
- **Who asked, last 24 hours:** from the store's HttpRequest log in its workspace, who signed in (named by Entra),
  from which address and what holds it (*10.0.0.4 (vm-nic on batch-vm)*), requests, how many hit the limit, refused or
  failed, and the client it says it is. Without that log, it says so.
- **Replicas** (when it has some) and **How it's set up:** tier, soft delete, purge protection, public access, how long
  old values are kept, encryption; never coloured.

Settings and feature flags are never read: Reader can't, and they can hold secrets. The dependency graph shows the
apps and identities holding a data role on the store, as for any resource.

A **Stream Analytics job** adds, for an incident:

- **Job:** its state in words (failed or degraded red; stopped while it has inputs and outputs yellow, as how it's
  set up; created and never started is info), streaming units, its last output, and what happens when an output fails
  or events arrive out of order.
- **Last 24 hours** (once it has run): events in and out; runtime errors, events it couldn't convert and input it
  couldn't read, each yellow in the last hour; inputs falling behind (yellow); the output's lag; streaming units used
  (yellow from 80%, red from 95% in the last hour).
- **Inputs** and **Outputs:** each one's kind and what it reads or writes (*Event Hub: shop-events, orders
  (stream)*), by name only: never keys, users or the query text.
- **Why it failed:** from its Execution log in a workspace, errors and warnings by kind and the input or output they
  concern. Without that log, it says so.

An **AI Search** service adds, for an incident:

- **Service:** its status (degraded, disabled, stopped or in error red), tier, and replicas and partitions against
  what Azure guarantees (*queries have an SLA from 2 replicas, updates from 3*; one replica, or the Free tier, is
  yellow as how it's set up); an upgrade Azure offers is info.
- **Queries, last 24 hours:** queries a second, throttled queries (yellow in the last hour, red from 5%), the slowest
  hour's latency, documents indexed and AI skills run.
- **Shared private links** (when it has some): one not approved (pending, refused or disconnected) is red: indexers
  can't reach that data source.
- **How it's set up:** sign-in (keys, Entra ID or both), public access and IP rules, semantic ranking, hosting mode,
  whether your own encryption key is required; never coloured.

Indexes and indexer runs need an AI Search data role, so they aren't read: Reader can't.

An **Automation account** adds, for an incident:

- **Runbooks:** how many are published; one never published that a schedule or webhook still starts is yellow (Azure
  has nothing to run, so each start fails); drafts nothing starts, runbooks with changes not yet published (they still
  run their published version), each runtime and how many use it (info: see below), and published runbooks nothing on the account starts.
- **Jobs that failed, last 30 days:** failed or suspended jobs by runbook (*2 jobs failed, the latest 20 h ago on
  hybrid worker group onprem*), yellow while it's still failing: its latest job failed, or one failed in the last 24 h
  (*it fails on and off*). Why it failed is in the job's output and exceptions, which aren't read: they can carry
  values.
- **Schedules:** each schedule that starts a runbook, how often and its next run in its own time zone (*every week on
  Mon, Fri, next 2026-12-22 08:00 (America/Toronto)*); yellow when it has ended, is off (as how it's set up) or was
  deleted; and schedules that start nothing.
- **Webhooks:** what each starts, when it expires and when it was last called (never its URL). Coloured only while
  something still calls it (within 45 days): yellow within 30 days of expiring, red within 7, and red once it expired,
  as calls to it fail. One nobody calls stays plain.
- **Certificates** (when it has some): each expiry, yellow within 30 days, red within 7.
- **Hybrid worker groups:** each group's machines and their latest check-in; a machine silent for 2 h is yellow, and
  a group with none checking in (or no machines) is red when a schedule or webhook sends jobs there.

**Runtimes** is info, with a reminder to check Microsoft's Azure Automation runtime retirement list: Azure retires
runtimes over time without saying so in the account's data, so the console can't tell which are retired. Variables,
credentials and connections are never read.

A **storage account** adds, for an incident:

- **Requests:** Azure's availability over the last hour at its lowest (yellow below 100%), then each service's
  (blob, file, queue, table) failing results over 24 hours with the operations failing most, e.g. *Queue:
  AuthorizationError, 809 in 24 h, 5 in the last hour*. Red when Azure failed it, yellow when callers were slowed down
  (a scale limit, throttling) or refused (keys, SAS or tokens; a role, the firewall or a SAS's permissions), each only
  while it still happens in the last hour. Not found and already-exists answers are normal for many apps and stay
  neutral. Then what each service answered in 24 hours.
- **Who was refused or failed** (only when the day had a refusal or a failure): from the account's logs in its
  workspace (blob, file, queue and table read, write and delete logs), the last 24 hours by caller: a person by sign-in
  name, an app or managed identity by name, otherwise *someone with the account key* or *a SAS link* and their address;
  the service and operation, how often and when last; and Azure's reason in words (the firewall and the address it
  refused, no data role, the account key turned off, a SAS that doesn't cover it, Azure busy). When none of its blob,
  file, queue or table services sends those logs to a workspace, it says so.
- **Secondary region** (geo-redundant accounts): whether it's copying, how long ago it was last up to date (yellow
  past 15 minutes, Azure's aim: writes after that time would be lost in a failover) and whether it can fail over.
- **Containers**, **File shares** and **Queues**, each when the account has some (names, settings and counts, never
  data): who can read a container without signing in (yellow, as how it's set up, only when the account allows
  anonymous access) and whether a legal hold or immutability policy locks it; each share's use against its quota
  (yellow from 80%, red when full: writes fail); and the messages waiting in all queues together, now, a day ago and at
  most (yellow when the count only grew all day: nothing seems to read them). Azure counts queue messages once an hour
  for the whole account, so it can't say which queue holds them.
- **Could deleted data be recovered?** Blob and container soft delete, versioning, point-in-time restore and file
  share soft delete, in words ("off: a deleted blob is gone for good"). Settings, not a check, so never coloured:
  whether they matter depends on what the account holds.
- **Lifecycle rules:** what Azure deletes or moves by itself, one line per rule ("logs/: delete blobs 30 days after
  their last change"), so a blob that disappeared can be traced to a rule.

Settings and counts only, read with Reader: no keys, nothing inside the account.

The **monitoring set-up** is coloured only on what Azure states, a target that answers "not found" for one:

- An **alert rule** (metric, log search or activity log): whether it's on (off is yellow, as how it's set up), its
  severity and condition in words, **Watches** (a target that no longer exists is yellow: the rule can't fire for it)
  and **When it fires**: each action group (disabled or deleted is yellow: nothing is sent through it); with none,
  the alert processing rules that add some, and yellow when none does, since nothing is sent (it still shows in
  Azure Monitor's alerts). A processing rule that removes notifications is yellow unless it runs on a schedule.
- A **smart detector alert rule** (Application Insights' *Failure Anomalies*): whether it's on (off is yellow, as
  how it's set up), what it detects and its severity, **Watches** (a component that no longer exists is yellow: Azure
  keeps the rule after its component is deleted, and it can't fire), **When it fires** (each action group as above;
  none is yellow) and **Raised, last 30 days** (all Azure keeps): when, still fired or resolved, and the failure rate
  it saw against the normal one, newest five.
- An **alert processing rule**: whether it's on, what it applies to (a whole subscription by name, a resource
  group), which alerts it matches in words (*severity is Sev0 or Sev1; description contains (ops)*), when (always, or
  its dates and repeats in its own time zone: *every Sat, Sun 22:00–06:00*), the action groups it adds (each checked
  as above), and for one that removes notifications what it mutes: red when it's on with no condition and no end
  (nothing is sent for any alert there), yellow while it has conditions or a schedule that still applies, plain when
  it's off or its dates have ended; plus how many alerts there Azure sent nothing for in 30 days (by it or another
  muting rule there).
- An **action group**: whether it's on, how many receivers of each kind (never who: "2 email, 1 webhook"; none is
  yellow) and how many alert rules in your subscriptions use it, smart detector rules included.
- An **autoscale setting**: whether it's on and what it scales (deleted is yellow); its rules are on Scaling.
- An **Application Insights** component: the workspace its data goes to (yellow when that workspace no longer exists,
  or when it's classic, with no workspace), sampling, retention and how apps sign in. Never its keys.
- A **Log Analytics workspace**: whether data is arriving (red when its daily cap is reached or ingestion is off: new
  data is dropped until the cap resets; yellow close to the cap), the cap, retention, tier and who can read a
  resource's logs.

And for services that had only the general facts:

- A **load balancer**: its SKU (Basic yellow: retired by Microsoft on 30 September 2025), frontends, backend pools
  and, on Standard, each backend's share of health probes answered now. Only *no backend passing* is red: on an AKS
  cluster's balancer a node without a pod of the service fails its probe by design.
- A **scale set**: size, orchestration, how upgrades are applied, zones and image; each instance is on Instances.
- An **Event Grid system topic**: where its events come from, its subscriptions and, over 24 hours, events dropped
  (red: never delivered), dead-lettered and failed delivery attempts (yellow), by subscription.

A **Key Vault** starts with **Vault**: its permission model in words (Azure RBAC, where roles decide and *Who can
act on it* lists them, or access policies), how long a deleted item can be recovered, purge protection, what Azure
may read it for (virtual machines, template deployments, disk encryption) and its SKU. **Requests** counts the last
24 hours by result: refused (403), not found (404), throttled (429) and server errors, yellow when one happened in
the last hour, each with the operations behind it (read a secret, list keys …); bad requests and sign-in challenges
(401) are counted uncoloured, since a client asks once without a token and then signs in; the portal's look-up of
certificate contacts is left out. Then the busiest share of the vault's request limit (yellow from 80%, throttled at
100%). When something was refused or not found, **Who was refused or not found** reads the vault's audit log
(its AuditEvent log in a workspace, the last 24 hours, up to 10 s): the caller (a person, a managed identity, or an
app by name from Microsoft Graph), what it asked to do, the item's name, Azure's reason in words (blocked by the
vault's firewall and from which address, public access off, no role or access policy allowing it, the item doesn't
exist or is disabled), how many times and when last. A vault whose diagnostic settings don't send its audit log to
a workspace says so. **Access
policies** lists each one: who (a deleted object says so), its permissions on secrets, keys and certificates and
what they allow, widest first; on a vault that uses Azure RBAC they're marked ignored. Then each secret's, key's and
certificate's expiry (names only, never values).

An **Event Hubs** namespace starts with **Needs attention**, one row per hub: not Active, written to in the last
24 hours with nothing read (are its readers running? the note says when its events are deleted; a hub only Capture
reads isn't flagged), throttled on 1% or more of its requests in the last hour (a few are retried by Azure's SDKs),
or failing with server errors. Azure doesn't know how far behind a reader is (readers keep their own place), so
that isn't shown. **Load, last hour** sets the busiest minute against what the namespace is sized for: on Basic and
Standard, data and events in and data out against its throughput units (1 MB or 1,000 events a second in and 2 MB
out each, Microsoft's limits; yellow from 80%, red at 100%) and whether auto-inflate is at its ceiling; on Premium,
its processing units and highest CPU (uncoloured: Microsoft names no limit); in a dedicated cluster, the cluster's
name. Requests refused as the caller's mistake are counted. **Event hubs** lists each hub with its partitions, how
long events are kept (or *compacted*), events in, read and throttled in the last hour, when it was last read (24
hours back), Capture, and its consumer groups (the first five; Kafka clients' groups aren't listed by Azure).
**Failover** names a geo-disaster recovery alias's partner (yellow when the primary stopped copying to it) and
geo-replication's regions, when there's a second one.

A **Service Bus** namespace starts with **Needs attention**, one row per queue,
topic or subscription with its problems joined, the most urgent first: not Active, nearly full (senders are refused
once it is), messages waiting with nothing sent or read for an hour (is the reader running?), messages that couldn't
be forwarded, then dead letters, the most first. What a dead letter is is said once, behind the card's ⓘ: they stay
until someone clears them, so a count can be old. Below it the
queues, topics and every topic's **subscriptions** (where a topic's messages wait and dead-letter), each with how
full it is and when it was last used, and **Delivery rules**, one table for queues and one for topic subscriptions: after how many tries a message is dead-lettered, the
lock, what happens to expired messages and where messages and dead letters are forwarded. The thresholds are
settings (Thresholds → Service Bus). Reader can't look inside a dead-letter queue, so the reason a message was
dead-lettered isn't shown. A check (Overview, a group check, the Watchlist) turns a namespace yellow when any of it
has dead letters, from Azure's metric for the whole namespace; Details says which queue or subscription. An alert
rule of your own on that metric decides instead. Nothing on Triage reads queues: alerting on them is a monitoring
tool's job. Then the identities it signs in as (outward), with each role they hold in a table: the role, the type of
what it's on (resource group, subscription, Key Vault, storage account…), its name and the identity; click a header
to sort by it, and past 15 rows the filter box keeps only what you type (*Key Vault*, say). Under it,
**Permissions outside Azure**: what those identities may do through Microsoft Graph and other APIs, granted in
Microsoft Entra ID rather than by an Azure role (*Mail.Send* on Microsoft Graph, say), and how: *application* (as
itself, nobody signed in) or *delegated* (for the person signed in: every user, or one). An application permission that
changes data or access tenant-wide (ReadWrite, Manage, Mail.Send, role management) is yellow, as a setting: it says how
it's set up and doesn't reach Needs attention. Overview's line counts them beside the Azure roles. Then
**Who can act on it** (inward): every person, group, app and managed identity with a role on the resource itself or
on something inside it (a container, a secret), widest first and those that only read last, each with its kind (a
guest from another organization says so), sign-in name or client ID, object ID and its roles; a role on something
inside reads *on <its name>*. A group's members get its roles and aren't listed one by one. Roles waiting to be
activated through PIM aren't listed. A group says who owns it, who can change who's in it (*no owner: only directory
admins can change who's in it*), and an app says where it signs in from without a secret (*signs in without a secret
from: Azure DevOps service connection shop-deploy (contoso/shop)*), for the 50 widest of each. An app has **All its roles**, for everything it holds elsewhere. Roles given higher up (its resource group, subscription or management group: usually automation or Terraform)
are counted in one line that opens **Security → Access audit**, where they're listed. A search
box finds one by name, sign-in name, client ID or object ID, and **Kind** (person, group, app registration, managed
identity…), **Widest access** and **Role** narrow it, each choice with how many it keeps given the others. The first
10 are shown, widest first, then *show 25 more* or *show all*; one holding more than three roles shows three and
*+N more roles*, which opens the rest in place.
Assignments to deleted people, groups or apps fold into their own line under it. One Azure read per resource (management group roles
included), Microsoft Graph for names. A resource group's and a subscription's own pages have the same card, which
lists every role on them, above them and on anything inside them (marked *inside*), always read fresh for an incident.

### Scaling

Everything that scales it, one row each, current count against its maximum (yellow from 80%, red at the maximum). A minimum as high as the
maximum (a plan keeping 3 always ready with a maximum of 3) is a fixed size, not a limit reached: no colour, and the
row says so.
Under the table, how each one decides:

- **An autoscale setting** (App Service plans, scale sets, API Management, anything Azure Monitor autoscale targets):
  each profile with when it applies (always, every Mon–Fri from 08:00, or a date range), its minimum, maximum and the
  count it falls back to when the metrics can't be read, then its rules: the metric, which resource it's read from
  when that isn't this one (a Service Bus queue, say), the condition (*average over 10 min > 70*), what it does
  (*add 2 instances*, *remove 20% of instances*, *set to 4 instances*) and how long it then waits. The portal's
  *Auto created default scale condition* says which scheduled profile it stands in for.
- **A plan that scales by itself** (automatic scaling, Elastic Premium, Workflow Standard): workers now against its
  maximum. Its apps show their own always-ready count, pre-warmed instances and limit; a web app's tab shows these
  first, then its plan's. A Flex Consumption app shows its maximum and always-ready instances.
- **An AKS cluster**: each node pool's autoscaler range and its role (the system pool runs Kubernetes' own pods, a
  user pool your workloads; Spot when Azure may take its nodes back), and the cluster autoscaler: how many pools it's
  on for, and its settings in words (how often it checks for pending pods, how long a node is unneeded before it's
  removed, which pool it grows first).
- **Settings of the resource's own:** a serverless SQL database's vCore range and auto-pause, Event Hubs
  auto-inflate's maximum throughput units, a container app's replica range and its scale rules (HTTP, a queue, a
  custom scaler; the secrets they use aren't shown), Data Explorer's optimized autoscale.
- **An Application Gateway v2**: its own range (`autoscaleConfiguration`; it uses no autoscale setting) or its fixed
  instance count, and the instances now and at most in the last hour, estimated from capacity units (Azure reports
  no instance count; one instance is about 10).

Nothing scaling it: its capacity and SKU, which stay put until someone changes them.

### Diagnostics

Azure's "Diagnose and solve problems" checks over the last 24 hours, with the same details as
the portal. Findings come in three groups. **Happened in the last 24 hours**, newest first, is every detector whose
finding carries its own time, from its details ("App crashed at 08:42") or from a short event list next to it (an
event list has 20 rows or fewer and a count above zero; a metric series has a row every few minutes, so it doesn't count).
**Critical, without a time** is the rest Azure rates critical: a setting (a trigger connection another app shares), or
a count over the whole 24 hours (HTTP 4xx). **Warnings without a time** (Health Check off, sampling on, "no data
in the last 3 hours") are folded. Opening any resource runs its default detectors in the background (once per
resource per session), and the tab counts the first two groups (red when one is critical), so a problem is seen
without opening the tab; untimed warnings aren't counted, and don't colour the resource either (its pill, dot and
a check's counts stay as its other signals say; Overview lists them under *Azure's diagnostics found…*). Opening the resource again within 10 minutes (from Triage's
button, Back, another check) draws the tab from the answers already read. A detector Azure didn't answer (a 30 s
timeout) or failed to run (an error 500 or 503) is grey, with Azure's answer, never shown as fine; it is kept as failed for 5 minutes, with the time it failed, so a visit doesn't wait for it again; the tab's
Refresh asks Azure again. A check (the graph, the table, exports) runs the same detectors, and each answer is kept 10
minutes, so whichever reads first, the others reuse it: what the tab shows is what colours the box. While they're still answering, a line just above the resource's name says
so, and the page updates when they do. A detector alone only turns a resource yellow. Azure's read API has detectors for App Service, AKS,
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
many it's on and a few examples. A recommendation a Well-Architected review also tracks is one row, with *Also in
the review* and its name.

### Cost

What the resource cost **this month** (up to the last day Azure has) and over the **last 30 days**, a bar per day
for those 30 days, and **By meter** (what it was billed for), with **Cost analysis ↗** for its resource group in the
portal and the query sent. Actual cost, as invoiced, unless the Cost page is set to amortized. On an AKS cluster it
says that the nodes, disks and load balancer are billed in the node resource group (`MC_…`), whose Cost card has them.
