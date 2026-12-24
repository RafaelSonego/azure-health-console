# Browse

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

**On the left, one tree** of the resource groups in scope. Click a group to open it in place and to see its summary
on the right; the arrow closes it. Its resources sit under one heading per type with a count, busiest first
("Function App 15", "Key Vault 10"); a heading folds its type. A group with 4 or more types has **Fold all** (it reads
**Open all** once everything is folded) and a **Busiest / By service** switch for the order; a group
of more than 20 resources opens folded (the type of the resource you're on stays open). Alert rules, action groups,
deployments and similar settings come last, under their own folded heading. One filter box finds groups by name and
resources by name or type across every group in scope: "kubernetes" lists each AKS cluster (Azure's own product names
count too, such as Kubernetes service or Azure Cache for Redis; *web app*, *function app* and *logic app* each find
only their own kind, *logic app* both Consumption and Standard ones), each group with a match opened to just its matches (its arrow folds them, and a subscription's
arrow folds the subscription; **collapse all** and **expand all** above). A dot next to a resource shows its last check, turned red or yellow by what its tabs found once you've opened it (the
same colour as the pill beside its name, and the same in a group check's Table, counts and graph, which then says why); **☆** and **+ Watch** appear when you point at a
row. **☆** puts the resource in **★ Favourites** at the top of the tree (kept in this browser), where a click opens
it from any group; the filter box narrows them too, and those in subscriptions outside the scope are counted, not
listed. Every search box has an **×** that empties it.

**A resource group's summary** shows what's in it and when it was last checked; it and a subscription's page each
have an address (`#/resource-group?rg=…`, `#/subscription?id=…`) that a reload or bookmark opens again, and Back
returns to them. Once a group is checked, going back
to it (in the tree or the breadcrumb) shows that check again, kept for the last 10 groups until each is checked anew;
**‹ Group page (cost, access)** beside its results returns to this page, where **Show last check** goes back to it without
checking again (**Check again** reads it anew). **Check this group** reads the
health of every resource in it, as a table, worst first (**Table | Graph** switches view for that check; the next
check opens on Table again, or on Graph when `graph.auto` is on). A group check reads every
resource in the group; `graph.max_nodes` limits only what's added from outside it. In the table, a resource added
from another group (an AKS cluster's node group, a hub's DNS zone) says *in that-group* under its name. **Why**
names what's wrong in words: a metric by Azure's own name with its value, the line it crossed and last week's value
("Server Load: 99% (red above 90%; 13% a week ago)"), or an alert rule's name; anything else as it says itself
("certificates expired: 3 expired: …"). Exports and the Watchlist use the same words. Above the table,
**Against last week** lists the metrics that doubled or halved against the same window seven days earlier, and a
column shows each resource's biggest moves. It costs no extra calls, and it shows what's *different*, not what's
wrong: more traffic isn't bad.

## Dependency graph

**Table | Graph** on a group check switches to the graph, and Settings → [Dependency graph](settings.md#dependency-graph)
sets how far it reaches. The graph draws the group in bands
by role (Ingress, Compute, Hosting, Data & messaging, Identity & secrets, Observability, Network), each box near what
it links to. Dashed amber arrows are role assignments: an identity, or the resource that signs in as it, to a
resource it holds a role on (an AKS kubelet identity's AcrPull on its registry), read in one Resource Graph query;
roles on a whole group or subscription are listed in the box's hover text, not drawn. **Apps from outside the
picture** with a role on a resource in it (an app registration, another resource's managed identity) are dashed boxes
in a band at the top, with their arrows; more than 6 become one *N apps hold roles here* box (hover lists them).
Deleted ones aren't drawn. Clicking one opens **Security → Access audit** on Apps & identities. A resource's Details tab lists
**every identity it signs in as** (system-assigned, each user-assigned one attached to it wherever it lives, an AKS
cluster's kubelet identity) and the Azure roles each holds, in every subscription you can read; Overview counts them
in one line. Plumbing is left out unless it joins two other resources (network
interfaces, private endpoints, Event Grid system topics, API connections, autoscale settings, registry replications;
links to the Network band don't count): a private endpoint shows as 🔒 on what it serves, and what runs inside a
resource as +N on it (an AKS cluster's load balancer; its node pool scale sets are drawn, and a scale set's graph
shows its cluster). Backup and Site Recovery keep their links in their own records, and the graph reads them too: a
vault *backs up* or *replicates* a VM, a VM has its *Site Recovery copy* disks, a replica disk shows the machine it
copies and its vault; a vault's own graph draws what it protects, the first 20, with a line saying how many there are. Anything critical or warning is always drawn, a
line names what was left out, and **Show everything** draws it all; the Table lists every resource either way. The
diagram is drawn at 100% with right-angle connectors that run along the gaps between boxes (none passes behind one),
Azure's icons, a health dot and colour per box, a critical or warning box's worst signal on its third line (the hover
text lists up to three), and names cut in the middle so names that share a prefix stay apart. Hovering a box lights
its connectors and what they reach and fades the rest; a click keeps that and opens its details. An identity only one
resource signs in as is drawn as 🔑 on that resource, its roles starting there ("AcrPull (via …)"); identities nothing
in the group uses sit in a small row at the bottom. A legend under the title explains the marks. Its bar's
**Problems** lights every critical or warning box and what it connects to (press again to clear). Critical and warning
boxes pulse: their colour and status dot (red faster than amber; a solid outline with the system's *reduce motion*). While a graph is on screen it
checks again by itself every `graph.refresh_minutes` (5 by default), in the background, and redraws only the graph,
keeping zoom, scroll and filter; the bar says when it was checked and when the next one is, with **Pause**. A box that
turned critical or warning since the previous check pulses faster for a minute. It never runs while the graph is
minimized or shown as a table, while another tab is in front, or on top of a check you started. Its filter box
lights the boxes whose name or type matches every word typed (the same type names as search, so "k8s" finds an AKS
cluster) and scrolls to the first; it also zooms,
fits the width or goes full screen (Esc comes back), with every box still clickable. The printable
report draws the same diagram. A single resource draws the same kind of diagram from **Dependencies ▾ → Show
dependencies** on its page (next section).

## A resource, and getting around

**A resource** opens in a few seconds ([its page and tabs](resource.md)). The toolbar above it:
- **Check again** reads it again.
- **Dependencies ▾ → Show dependencies** draws what it uses and what points at it, plus what its identities hold a
  role on, as the same kind of diagram with the resource outlined (**Hops** and **also what points at it** are in the
  same menu). `graph.auto` in Settings draws it on every click.
- **Export ▾:** Markdown, PDF and a printable page.
- **Watch** adds it to the Watchlist.

The tree follows whatever is open (from search, the Watchlist or a link), with a breadcrumb
*subscription › resource group › resource*. When it's **outside the scope**, a note says so and offers
**Show its resource group** or **Back to scope**; the scope itself never changes. Its **×** closes the note until the
next resource outside the scope. A group outside the scope has its own page too (**‹ Group page (cost, access)**
after its check), marked *outside the current scope*, with its cost, your access and *Who can act on it*.

**One check at a time.** While a check runs, whatever would start another is dimmed, and **Cancel** stops it,
including its requests to Azure.
