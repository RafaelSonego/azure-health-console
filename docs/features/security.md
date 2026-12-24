# Security

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Three tabs, all over the scope in use, read-only and with your own access: **Exposure & configuration**,
**Vulnerabilities** and **Access audit**.

**Exposure & configuration** is a handful of Resource Graph queries for the whole scope, checked by setting rather
than by resource type, so a new type that has the setting is covered too:

| Area | Warning | Info |
|---|---|---|
| Exposure | public network access with no firewall; AKS API server with no authorized ranges; anonymous blob access; NSG inbound rules from the internet to SSH, RDP, WinRM or database ports (or all ports); public IPs on network interfaces | public access whose firewall sits in child resources the console doesn't read (PostgreSQL, Redis…); Recovery Services vaults and Data Factories with public access (they have no IP firewall); Log Analytics workspaces and Application Insights that accept data or answer queries from public networks, and data collection endpoints with public access (no IP firewall: making them private takes an Azure Monitor private link scope first, or data stops arriving and queries fail); Databricks workspaces with public access (their IP access lists are a workspace setting, not in ARM); other ports open to the internet; disks exportable by SAS from any network |
| Keys & local auth | | local (key or SAS) auth, storage shared keys, admin users, SQL logins |
| Transport | | minimum TLS below 1.2, HTTP allowed, Redis's non-TLS port |
| Deletion protection | | Key Vault purge protection or soft delete off |

Web Apps are judged by their access restrictions (site and SCM), AI Search by its IP rules, Data Explorer (Kusto)
by its allowed IP ranges, API Management by its virtual network mode (internal is restricted). Service Bus and Event
Hubs namespaces, SQL servers and Synapse workspaces with public access get one extra ARM read each for their firewall
rules, in parallel, only when this tab or a resource's Overview opens (Triage's card doesn't wait for them): a
namespace's rules count only when its default action is Deny, and a SQL or Synapse rule from 0.0.0.0 to
255.255.255.255 is a warning.

A public endpoint behind a firewall or authorized ranges is listed as *restricted* (hidden unless ticked). Each row
says what to do and who created the resource, or last changed one of those settings, in the last 14 days (all
Resource Graph keeps); **only created or changed in the last 14 days** shows just those: the usual mistake at
creation. The area tiles filter the list, grouped **by resource** (one row each, worst first, every finding with
what to do) or **by finding**.

A resource's Overview runs the same checks for that one resource in its Security card, which links to
**All resources in Security**. Security lists only your scope, so for a resource outside it the card says why (its
subscription or resource group isn't in it, or the tag filter leaves it out) and offers **Add … to the scope**,
which adds the subscription or group and applies the scope; a tag filter is yours to change.

## Vulnerabilities

What's vulnerable in the scope, what to fix first, and what nobody is scanning.

- **Findings from Microsoft Defender for Cloud:** one per vulnerable package on a VM, a running container or a registry
  image, with the CVEs, CVSS, installed and fixed versions. A summary (by severity, how many have a fix, where they
  are), then **By resource**, ranked by what to fix first (reachable from the internet, then running rather than just
  an image, then fixable, then CVSS), **By software** ("openssl on 15 resources, fixed in 3.0.15"), or **By CVE**
  (one row per CVE, however many packages, images and image versions have it). Filters for severity, *has a fix*,
  CVSS and type; the page opens on **only running + has a fix + High**, what to act on now, **Show everything**
  clears them, and your own choice is kept in this browser (exports follow the filters). Click a row for its
  findings and CVEs; each finding links to its page in Defender (**Defender ↗**), and **Open Defender for Cloud ↗**
  sits at the top. *Reachable* means a VM's public IP,
  public network access left on, or a public AKS API server (a container's own exposure isn't read).
- **Search** findings by CVE (`CVE-2026-1234` matches exactly, not `CVE-2026-12345`), package, resource, container
  or image, or version; several words must all match. **only running** keeps VMs and containers running in AKS (not
  images only stored in a registry). A CVE search first says where it is and what fixes it ("9 resources, 3 running in
  AKS, fixed in 2.39.3-9ubuntu6.6"), and drill-downs put the packages with that CVE first. Search, filters and export
  all apply together.
- **Which image exactly:** a registry finding shows its repository and digest (copy it), and **find tags** asks the
  registry which tags point at it ("1.8.0, latest · pushed 14 Sep"). A container running in AKS has **running
  image**, which reads the pods and shows the `image:tag` each one runs. Both need more than Reader (below); without
  it, the page says what refused and why, with any PIM role that would open it, and works as soon as you have it.
- **Platform checks, no Defender needed:** AKS clusters on a Kubernetes version Azure no longer supports (or only
  under Long Term Support, which the cluster isn't on) or behind on patches, against Azure's own list for the region;
  node images over 60 days old; Linux Web and Function apps on a runtime past or near its end of life, by Azure's own
  dates; storage, SQL and Redis accepting TLS below 1.2, and storage or apps allowing plain HTTP. Each card shows its
  worst 5 rows; **Show all N** opens the rest in place, as on Triage.
- **Not scanned:** machines without a vulnerability scanner and subscriptions with Defender's scanning plans off, so
  "no findings" never reads as "safe".
- **Export** as Markdown, CSV or PDF. Each resource also has a **Vulnerabilities** tab (an App Service app's runtime,
  TLS and FTP are checked there, Windows apps included).

Defender refreshes its findings up to once a day. The console never sends package or resource data anywhere.

## Access audit

Who can change things or **see data without PIM** in the scope. **People | Apps & identities** switches between the
people and the apps and managed identities (below); the rest of this section is about people.

- **Standing access:** a role assignment that isn't a PIM activation: assigned outright, or through PIM as *active*
  with no end (time-limited active ones show their end date). Assigned to the person, or to a group they're in
  (nested groups included). A PIM activation, which ends by itself, isn't listed.
- **What it lets them do,** worked out from the role's permissions rather than its name, so custom roles count, widest
  first: *Manages access* (Owner, User Access Administrator), *Changes everything* (Contributor), *Gets keys or
  secrets, or signs in* (storage keys and SAS, connection strings, Cosmos DB read-only keys, a secret's value, signing
  in to a machine), *Changes data* (writing or deleting data, and sending or receiving messages: Service Bus, Event
  Hubs, Event Grid, Storage queues), *Sees data* (blobs, files, queues, tables, configuration values…), *Changes some
  things* (start or stop a VM, restart an app).
- **Reader roles that show no data don't count.** Reads Azure names as actions (`checkNameAvailability`,
  `getBgpPeerStatus`, `backendHealth`, `exportTemplate`…) are told apart by their verb. `audit.ignore_actions` lists
  the rest (the list is in [The settings file](settings.md#only-in-the-file)): harmless writes (support requests, downloads, retired classic
  alert rules, deployments, which run with the caller's own rights, operation results, provider registration,
  Service Health events, the blob user-delegation key: a SAS from it can't exceed the person's own blob rights), metadata (Key Vault Reader sees names and
  dates, never values), logs and metrics (Log Analytics Reader, Monitoring Data Reader: people need them during an
  investigation, so they aren't standing access to remove) and Kubernetes objects other than secrets. Remove an entry
  to count it.
- **AKS Cluster User Role** only hands out the kubeconfig on a cluster with Entra ID (what you can do there comes from
  Kubernetes RBAC or the AKS RBAC roles, which count), so it's left out; on a cluster **without** Entra ID that
  credential is admin, so there it counts, naming the clusters. The Cluster **Admin** Role always counts.
- **Conditions:** an assignment with a condition (e.g. User Access Administrator allowed to assign only some roles)
  shows it, so a limited one can be told from a full one.
- **Could use PIM instead:** someone who holds a role standing and can also activate the same role through PIM (at
  that scope or above, directly or through a group) doesn't need the standing assignment, so it can be removed; those
  are counted and flagged. Everything a person can activate, not only these matches, is on
  **Access (PIM) → Check someone's access**.
- One row per person, widest access first; **Show** lists each role, where it applies (with a link to its Access
  control in the portal), what **type** it's on (Key Vault, Storage Account, Subscription, Resource group…) and how
  they got it. Tiles filter by what they can do; filter by **name** (or sign-in name), **role**, **group** and
  **type** (lists from the results, with how many people each), *assigned directly*, *could use PIM instead* and *guests*.
  The type is where the role is assigned: one on a subscription or resource group also covers every resource in it,
  so *Type = Key Vault* shows roles given on vaults themselves. **Export** as Markdown, CSV or PDF: with a filter on,
  the file holds only the people and roles the list shows. The Export label always says how many (*Export all 340
  people*, *Export the 12 of 340 people shown*).
- **Two sources, so nothing is missed:** Azure's PIM records per subscription (they tell a PIM activation from
  standing access) and Resource Graph's role assignments, which fill in the subscriptions where you lack Reader at
  subscription level and the few assignments the PIM records leave out. In those subscriptions each resource group
  holding assignments is read on its own (Reader on the group is enough); a group that refuses too is marked
  *standing, or a PIM activation (can't tell here)*. Checked against an independent rebuild per person on a large
  tenant: every role the audit shows exists in Azure, and nothing readable is missing.
- **Key Vault access policies:** vaults still on the access policy model give secrets through their policies, not
  roles. Each entry that reads a secret's value (*get*), changes data or uses keys is listed as **Key Vault access
  policy** with its permissions; access policies have no PIM, so they're always standing. *list* alone is metadata.
- **Assignments to deleted users, groups or apps** (*Identity not found* in the portal) give nobody access but are
  worth removing: listed under the list, with where each sits.
- **Apps & identities:** app registrations, managed identities (system- or user-assigned), other tenants' apps and
  **AI agents** (Microsoft Entra agent identities: made when someone builds an agent in Copilot Studio, Azure AI Foundry
  or Security Copilot; its owner manages it)
  with any Azure role in scope, from the same read, levelled the same way; ones that only read are listed last as
  **Only reads**, so every app with a role can be searched. Apps don't use PIM, so every role counts. An app with no
  Azure role at all (one only used as an APIM audience, say) isn't here: **Check someone's access** finds it.
  **Role**, **Type** and **Kind** count what each choice would show with the other filters as set. A managed
  identity's resource names its subscription, so Defender's identities (one per subscription and plan) read apart.
  Each shows its **kind**, a managed identity **the resource it belongs to** (an Azure Policy assignment's identity
  too), and **Broad** when it manages access or changes everything on a whole subscription or management group:
  worth checking it still needs that. Broad ones come first. **Where it's assigned** starts on *in scope* (roles given
  on the scope's subscriptions, resource groups or resources); *inherited from above* shows roles given on a management
  group or the root (or a subscription, when the scope is resource groups) that still reach everything in scope, each
  with how many apps it shows. Tiles, widest access and Broad follow it. Filter by kind, *only broad*, role, **Role given on** (the kind of resource the role is given on), and
  **Subscription** then **Resource group** (roles given on it or inside it, with counts; on People too);
  the export (`view=apps`) puts this list first, with an *Assigned* column, so the CSV holds it; filtered, it holds
  only what the list shows. With *whole tenant* the export is that list, not the scope's.
  *Whole tenant* lists every app and managed identity with a role in any subscription your sign-in can read (and the
  management groups above), whatever the scope, even with none picked. That list is read once (one request per
  subscription, 8 at a time: about a minute for 150 subscriptions, with progress), kept on this machine and read again
  in the background after `app_roles.refresh_hours` (12); it says its age, and *Read them again now* reads it at once.
  500 are listed at a time, with *Showing 500 of N · Show 500 more* above and below the table. The search box finds an
  app by name, app ID or object ID, or **every app with a role given on a resource you name** (a Service Bus, a storage
  account), showing only those roles; roles given above it show under the resource group's or subscription's name.
  An app's **Show** in the in-scope view ends with *See its roles across the whole tenant →*, which opens this list on
  that app under a *Showing … across the whole tenant · Back to the full list* line (Secrets' *Its roles* does the same).
  When the app holds no Azure role you can read, that page lists instead its **permissions outside Azure** (Microsoft
  Graph and other APIs, granted in Microsoft Entra ID), yellow where it can change data or access across the whole
  tenant as itself, or says it has none: what to check before deleting an app whose secret has expired.
- **What it can't tell:** group memberships made through PIM for Groups look the same as standing ones (Microsoft
  Graph needs a permission the Azure CLI sign-in doesn't have); the page says so.
- **Saved on this machine:** the last result per scope is kept in `cache_dir` (readable only by you) for
  `audit.keep_days` (7; 0 keeps nothing), so the audit opens at once, even for a whole tenant, under a *Saved result
  from …* line with its age. Access changes at any moment and can't be read as "what changed since", so a saved
  result is never patched: **Refresh** (or *Read it again from Azure*) reads everything and replaces it. A different
  `audit.ignore_actions` is a different saved result. **Clear cached data** removes them.
