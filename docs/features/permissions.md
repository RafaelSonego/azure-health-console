# Permissions

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

The console only reads, and only what your account can already read. Nothing here is required up front: where
something is missing, the page says what and how to get it. **Access → What the console needs** checks each row below
against your own roles in the scope you picked (✓ what you have, *activate* what a PIM-eligible role would give, ✗ what
neither does), worked out from what your roles allow, so custom roles count.

**Recommended access** for everything: **Reader** on the subscriptions (Cost included), **Azure Kubernetes Service
Cluster User Role** and **Azure Kubernetes Service RBAC Reader** on the clusters, **AcrPull** on the registries.
Or one custom role that holds exactly that: **Access → What the console needs → Download the custom role**
(`azure-health-console-reader.json`: `*/read`, the AKS user credential, Kubernetes objects other than secrets, registry
images). Set its `AssignableScopes`, then `az role definition create --role-definition azure-health-console-reader.json`.
Plus the settings in the table that aren't roles (Defender plans, Container Insights).

| Feature | Needs | Exact actions (for a custom role) | Without it |
|---|---|---|---|
| Triage, Browse, health, metrics, timeline, Readiness, Search, Secrets (names and dates), Network | **Reader** on the subscriptions | `*/read` | Subscriptions you can't read aren't in the scope picker; resources you can't read show as not readable |
| Cost | **Cost Management Reader** or **Reader** on the subscriptions (a resource group's costs: on the group). Some offer types (sponsorships, some credit-based subscriptions) have no Cost Management at all | `Microsoft.CostManagement/*/read`, `Microsoft.Consumption/*/read` | The Cost card names the subscriptions it couldn't read and the role to ask for |
| Access audit, Check someone's access | **Reader** on the subscriptions (role assignments and PIM records) | `Microsoft.Authorization/*/read` | Those subscriptions are read resource group by resource group from Resource Graph; groups still refused can't be told from PIM activations |
| AKS Workloads, Nodes, Capacity planning, pod logs, Running image | **AKS Cluster User Role** and a Kubernetes read role (**AKS RBAC Reader**, or a `view` binding), plus a network path to the API server (VPN for private clusters) | `Microsoft.ContainerService/managedClusters/listClusterUserCredential/action`; data `Microsoft.ContainerService/managedClusters/*/read` | Workloads and Nodes name the role, binding or network path that's missing; platform metrics and Container Insights still show |
| Vulnerabilities: find tags (registry images) | **AcrPull** on the registries (or *Container Registry Repository Reader* where it uses repository permissions), and a network its firewall allows (often VPN) | `Microsoft.ContainerRegistry/registries/pull/read`, or data `…/repositories/content/read` | The image's digest still shows; the page says what refused |
| Access audit (group members), Check someone's access | Your account can read groups' members and other users in **Microsoft Graph** (the default for members; some tenants restrict it) | none (directory setting) | The audit names the groups whose members couldn't be listed; the user search shows Graph's refusal |
| Apps & identities, Who can act on it, Secrets → app registrations, apps in the graph, Check someone's access for an app | Your account can read service principals and app registrations in **Microsoft Graph** (the default for members) | none (directory setting) | Apps show by object ID; an app registration Graph doesn't show is counted under *Not readable* |
| Vulnerabilities: findings, Recommendations from Defender | **Defender for Servers** and **Defender for Containers** turned on (paid plans, a setting, not a role); the free tier gives some recommendations | none (setting) | Only the platform checks show (AKS versions and node images, runtimes, TLS); Advisor's recommendations still show |
| AKS dependencies of a workload | **Reader** on the cluster's subscription (managed identities and their federated credentials, role assignments, Cosmos DB role assignments); for its configuration, the AKS roles and network path above | `*/read` | Without the Kubernetes API the list comes from the workload identity's roles alone, and says so |
| AKS workload details | As AKS Workloads (above); its CPU and memory history from **Container Insights** or a monitoring tool; the app's heap from the monitoring tool (New Relic's APM agents); *What happened*'s requests per pod need **Reader** on the Application Insights components | `*/read` | Each part says what it couldn't read |
| AKS logs and pod history (Container Insights) | **Container Insights** turned on for the cluster (a setting), and **Reader** on the cluster or **Log Analytics Reader** on its workspace | `*/read` | Workloads says Container Insights isn't available and shows the other layers |
| Key Vault expiry (Secrets, a vault's page) | **Reader** on the vault: names and dates only, never values. Data roles like *Key Vault Secrets User* aren't enough. A vault firewall that doesn't allow trusted Azure services blocks it | `*/read` | The page says the firewall or role refused it |
| vCPU quota (Readiness) | **Reader** on the subscription | `*/read` | That check is skipped and named |
| Investigate | **Reader** on the Application Insights components; on API Management for its loggers and gateway logs; on the AKS clusters for the pod's Container Insights rows | `*/read` | Each step names what it couldn't read |
| Resource Health | the `Microsoft.ResourceHealth` provider registered in the subscription | none (registration is a write, so the console never does it) | That signal is reported as not registered |
| Diagnostics | a resource type with detectors in Azure's read API: App Service, AKS, Redis, Logic Apps, Batch | `*/read` | The tab says the type has none (or that Azure refused it), links to the portal and shows Microsoft's troubleshooting guides |
| Application Insights tab | an Application Insights resource (for an app, linked to it) | `*/read` | The tab says no component is linked to the app, and how to find one |
| ServiceNow, monitoring tools (tabs, cards, alert signals) | a connection in Settings → Integrations (New Relic); the account rules below | none (their own accounts) | Their tabs and cards don't appear |
| PIM hints (Access tab, "activate" on refusals) | roles assigned through PIM | none | The tab shows your standing access only |
| Saving integration secrets | an OS keychain (macOS Keychain, Windows Credential Manager, or a Secret Service on Linux) | none | Set them as `AHC_…` environment variables instead |
| Browser notifications (Alerts) | notifications allowed for `127.0.0.1` in your browser | none | Alerts still show in the bar on every tab |

**ServiceNow:** the connection's account needs **read access to the records** of each table it reads: `incident`,
`change_request`, and when ticked `task_ci`, `change_task`, `em_alert`, `em_event`. Being allowed to call the API
isn't enough: ServiceNow counts the records a query matches, then removes every row its read rules (ACLs) keep from
that account, so an account without read access gets an empty answer, not an error. The console says so on the
ServiceNow tab, on Triage and in Test connection ("ServiceNow has 6,363 matching change_request records but shows none
to <account>"), and once for the whole connection when no table is readable. Commonly the **itil** role gives that
access, with **snc_read_only** to keep the account read-only; your ServiceNow admins know which role fits. A table
whose records are all hidden is skipped for 15 minutes (Refresh asks again).

**Which AKS credential is used:** first a local kubeconfig context for the cluster (`~/.kube/config`,
`$KUBECONFIG`, AKS desktop's folder, or `aks.kubeconfig_paths`), with the console's own Entra token; its sign-in
command is never run. Only when nothing matches does it fetch the user credential from Azure, kept in memory
(`aks.fetch_credentials: false` turns that off). PIM fixes the Azure roles; a Kubernetes binding or a network
path it doesn't.

## What it never reads, even when you could

Some things the console leaves out on purpose, even with enough access: reading them would mean holding secrets or
business data on your machine.

- **Secret, key and certificate values**, app settings, connection strings, access keys, App Configuration settings
  and feature flags: names and dates only.
- **Logic App run inputs and outputs**, Automation job output and parameters, webhook URLs, a Stream Analytics
  job's query, a container registry task's steps and credentials.
- **Prompts and completions** in Azure OpenAI's logs, and the contents of messages and dead letters.

## What Reader can't show

The console asks for nothing beyond the roles above. Where a part needs more than Reader, that part is left out and
the page says so; there's no workaround. Each item is with the role it would take:

| Not shown | Would need | Where it's missing |
|---|---|---|
| Who signed in to an app, and when (sign-in logs, last sign-in) | **Reports Reader** or **Security Reader** in Microsoft Entra ID | [Secrets](secrets.md) |
| A container registry's repositories and tags | **AcrPull** (see the table above) | a registry's Details |
| AI Search indexes and indexer runs | an AI Search data role | a search service's Details |
| Why a message was dead-lettered | **Azure Service Bus Data Receiver** | a Service Bus namespace's Details |
| Application Gateway backend health as the gateway sees it | an action Reader can't make (it's a POST) | a gateway's Details, which shows healthy hosts from Azure Monitor instead |
| Kubernetes objects (pods, workloads, events) | the AKS roles in the table above | AKS Workloads, Nodes and Capacity planning |
