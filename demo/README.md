# Demo: the console against a local AKS-sized cluster and a fake Azure

For developing and checking the AKS views (and anything else that needs content) without an Azure tenant. The
console runs unchanged; only its Azure HTTP session and token are replaced, and Kubernetes is a real API server.
Source checkout only: `demo/` isn't in the installed package, so nobody's install can switch it on.

**Needs:** Docker Desktop, running, with ~1.2 GB of memory free (~2.2 GB with the playground); `kind` and `kubectl` (`brew install kind kubectl`);
Python 3.11+; internet access the first time (`up.sh` downloads KWOK and metrics-server from GitHub). Run every
command from the repository root.

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"   # once
demo/cluster/up.sh                 # ~3 min the first time; safe to re-run
.venv/bin/python -m demo.run       # http://127.0.0.1:8799, scoped to the demo subscription; --port N for another
```

**To learn how it's made and build it yourself, read [GUIDE.md](GUIDE.md).**

Then Browse → `demo-shop-rg` → `demo-shop-aks`. Stop the console with Ctrl+C; the cluster keeps running (and using
memory) until you delete it.

**Clean up:**

```bash
demo/cluster/down.sh               # deletes the kind cluster and frees its memory
rm -rf demo/.state                 # the demo's kubeconfig, config, cache and logs (git-ignored)
```

`up.sh` builds everything again from scratch afterwards. If `demo.run` says there's no `demo/.state/kubeconfig`, the
cluster isn't up: run `up.sh` (with Docker Desktop running) first.

## What's in it

**Kubernetes** (`cluster/`): a [kind](https://kind.sigs.k8s.io/) cluster, `healthconsole-demo`, with 2 real nodes and
39 fake ones from [KWOK](https://kwok.sigs.k8s.io/), labelled like AKS nodes in 7 pools (`fake_cluster.py`: pools,
workloads, what each reserves and uses). The real worker is pool `apps`, with a scale set in the fake Azure like the
others; the control-plane node has no pool, and a real AKS cluster never shows one. metrics-server reads the fake nodes'
usage from KWOK, so *Used now* works.

| Shows | How |
|---|---|
| Pools past 80% reserved, used ~2–20% | web, orders, catalog, gpu (`WORKLOADS` requests vs usage) |
| A workload using 120% of its memory request | `orders-prod/order-service` |
| A DaemonSet over its request in every pool | `security/security-agent` (like a security add-on's agent) |
| A tainted GPU pool | `gpu`, `sku=gpu:NoSchedule` |
| Real OOM kills, again and again | `shop-demo/image-resizer` (6 pods, 128 MiB limit) |
| Crash loop, not ready, Pending, failed Job | `cart-api`, `payments-api`, `analytics-worker`, `nightly-import` |
| A node on a degraded host with a redeploy date | one web node (`scenario.DEGRADED_NODE_INDEX`), 10 days ahead |
| Service Bus: nearly full, a stuck reader, dead letters, failed forwarding | `demo-shop-bus` Details (`scenario._bus_lists`) |
| Web app: its domain's certificate expires in 12 days, the latest deployment failed 25 minutes ago (the previous one is live), one of three instances fails the health check | `demo-shop-checkout` Details (`apps.py`) |
| Key Vault: the AKS identity blocked by the vault's firewall in the last hour, the deploy pipeline with no role, a missing secret, two access policies left from before RBAC (one for a deleted object) | `demo-shop-kv` Details and Overview (`vault.py`) |
| Event Hubs: order events nobody has read for a day, telemetry throttled past 1%, clicks read fine, an archive only Capture reads, consumer groups and a geo-DR alias | `demo-shop-hub` Details and Overview (`event_hubs.py`) |
| Function app: Azure says Running but its Functions host is in error (its storage refuses keys), on an out-of-support extension bundle; nine functions with their triggers in words, a Durable Functions set and a disabled timer | `demo-shop-jobs` Details and Overview (`apps.py`) |
| Monitoring set-up: an alert rule still watching a deleted public IP, one that sends nothing when it fires, an action group with two emails and a webhook, a component sending to a deleted workspace, the workspace close to its daily cap | `demo-shop-old-ip-ddos`, `demo-shop-storage-availability`, `demo-shop-oncall`, `demo-shop-jobs-ai`, `demo-shop-logs` Details (`monitoring.py`) |
| Alert rules nothing else covers: *Failure Anomalies* on the shop's component (fired twice, with failure rates) and on a deleted one; a processing rule paging on Sev0/Sev1 and a weekend maintenance mute on the node group | `Failure Anomalies - demo-shop-ai`, `Failure Anomalies - demo-shop-old-ai`, `demo-shop-page-critical`, `demo-shop-weekend-maintenance` Details (`monitoring.py`) |
| An Automation account: a nightly runbook whose latest job failed on a hybrid worker group with one machine silent, a runbook never published that a webhook starts, a webhook in use expiring in 20 days and one that expired while still called, a schedule ended and one off | `demo-shop-automation` Details (`automation.py`) |
| An App Configuration store refusing requests for its limit in the last hour with its quota nearly full, the jobs app's identity and the deploy pipeline holding data roles, some requests made with an access key, and a request log naming who asked | `demo-shop-config` Details and Dependencies (`appconfig.py`) |
| A degraded Stream Analytics job with errors, a backlog and streaming units near their limit, and its log saying why; an AI Search service on one replica throttling queries with a shared private link nobody approved | `demo-shop-orders-stream` and `demo-shop-search` Details (`streaming.py`) |
| Application Gateway: one checkout host down and the other answering 6% 5xx while the gateway's 5xx are 0.2%, its WAF blocking SQL injection and unparseable bodies, the shop certificate due in 9 days, TLS 1.1 still accepted | `demo-shop-agw` Details (`gateway.py`) |
| Redis: memory at 87% with an eviction policy that refuses writes when full, a failover in the last hour, no patch schedule | `demo-shop-cache` Details (`network._cache`) |
| Storage: availability dipping, its queues refusing the jobs app at the firewall in the last hour (named from the logs), blob callers slowed down earlier in the day, a file share 86% full, a queue backlog that only grew all day, a public container the account keeps closed, the secondary 25 minutes behind, blob soft delete off, a rule deleting old logs; every Details section folds | `demoshopst` Details (`network._storage_reads`, `storage.py`) |
| Cosmos DB: the orders container throttled in the last hour at 100% of its busiest partition (the jobs app, named from the request logs), a server error earlier, autoscale shared by the database with one container on its own RU/s, a second region 240 ms behind | `demo-shop-cosmos` Details (`cosmos.py`) |
| SQL: orders at 92% of its DTUs in the last hour, sign-ins failing from an app, a deadlock between the api and the jobs app, blocking now, a duplicate-key error (value hidden), an index Azure suggests; reports (serverless) sending no logs; the server with an elastic pool and a failover group | `orders`, `reports`, `demo-shop-sql` Details (`sql.py`) |
| API Management: its unit 86% busy, the orders backend answering 5xx and the gateway unable to reach catalog (the logs name both and why), a client certificate the orders backend presents expired, an unused partner certificate, a suspended subscription and one expiring in 12 days | `demo-shop-apim` Details (`apim.py`) |
| Front Door: the east origin timing out in the last hour (the access log names it, with the 60 s limit), the central one answering 500s all day, a caller hanging up, its WAF logging SQL injection, a managed certificate Azure can't renew while its domain waits on validation, one pinned to a Key Vault version and an expired leftover serving no domain | `demo-shop-fd` Details and Overview (`edge.py`) |
| Container Apps: `demo-shop-api` with its v8 revision failed to deploy while v7 serves, one v7 replica crash-looping (killed at its memory limit, the system logs say), memory at 97%, 5xx and restarts in the last hour, plain HTTP accepted; its environment's dedicated profile at its maximum, a certificate due in 20 days and a managed one Azure couldn't issue; the hourly `demo-shop-sync` job's latest run failed | `demo-shop-api`, `demo-shop-apps-env`, `demo-shop-sync` Details and Overview (`containers.py`) |
| Azure OpenAI: a gpt-35-turbo deployment Azure disabled when its model retired, a gpt-4o version retiring in 20 days that won't move by itself, a provisioned one set to upgrade that Azure won't move (and a Standard one it will), the chat deployment throttled in the last hour at 90% of its tokens a minute (the jobs app and someone with a key, from the request logs), a provisioned deployment 92% used, key access on | `demo-shop-openai` Details and Overview, Triage's *AI model retirements* card (`openai.py`) |
| A Language account named like an OpenAI one: Details says what it is (Language service, no model deployments) | `demo-shop-reviews-openai` Details (`openai.py`) |
| Backups: the SQL VM failing since a policy blocked its snapshot, a jump box older than its policy allows, the app VM's copy in Canada East Critical (its replica disk is gone) and an alert still firing about it | `demo-shop-rsv` Details (`backup.py`) |
| Virtual machines and disks: the SQL VM with a failed SQL extension and a failed script (its message hidden), a data disk at its IOPS limit, a failed backup, missing security updates and a restart pending; the app VM whose agent stopped answering; the jump box deallocated with its disk Reserved; a disk attached to nothing for 74 days; a disk with an open export link; Site Recovery's replica of the app VM's disk, its link held open and plain | `demo-shop-sql-vm`, `demo-shop-app-vm`, `demo-shop-jump`, `demo-shop-sql-vm-data-01`, `demo-shop-old-data`, `demo-shop-restore-copy`, `demo-shop-app-vm-osdisk-replica` Details (`compute.py`) |
| SQL elastic pool: at 88% of its eDTUs, archive the busiest database and billing held at its own cap | `demo-shop-pool` Details (`sql.py`) |
| Azure Managed Redis: memory and server load past 80%, keys evicted, a replica link down in the last hour, no persistence, access keys still on | `demo-shop-sessions` Details (`managed_redis.py`) |
| Logic Apps: the orders flow failing at its email step because its Office 365 connection's sign-in expired; a SharePoint connection nothing uses | `demo-shop-orders-flow`, `office365`, `sharepointonline-old` Details (`backup.py`) |
| A private endpoint with its names, addresses and zone records; the AKS identity used through a cluster service account and an Azure DevOps connection; an identity nothing uses | `demoshopst-pe`, `demo-shop-aks-identity`, `demo-old-deploy-id` Details (`network.py`, `scenario.py`) |
| A container registry: pulls failing in the last hour, storage past what Premium includes, a replica still syncing, a purge task run that failed, and what pulls from it (the cluster by its kubelet identity's AcrPull, the API by its managed identity, the sync job by the admin password, refused since the admin user is off) | `demoshopacr` Details (`registry.py`) |
| A Databricks workspace: a scheduled job failing since its notebook moved, an export that failed then recovered, a cluster create refused for vCPU quota, a start refused while already starting (normal), Unity Catalog denying a table, all from its logs | `demo-shop-dbw` Details (`databricks.py`) |
| A Data Factory: the nightly load failing in its copy activity (the storage account refused it, from the activity log), the self-hosted runtime with no node online, a managed private endpoint waiting for approval, a stopped trigger | `demo-shop-etl` Details (`factory.py`) |
| Recommendations: one Advisor recommendation a review also tracks, shown once | `demo-shop-cosmos` → Recommendations (`cosmos.ADVISOR`) |
| Network tab: a DNS record on an old IP, a zone linked to no network, a peering out of sync, an NSG change 2 h ago | `demoshopst` → Network (`network.py`) |
| Network tab: a plan's shared outbound addresses and apps (one skipping the firewall), and a database shown through its server's firewall | `demo-shop-plan`, `orders` (on `demo-shop-sql`) → Network |
| Network tab: *What these ports are* on the node NSG: SSH open to the internet above its deny, the kubelet and read-only kubelet let in, Istio and NodePort ranges, and 24321, which only the cluster knows (its `payments-api` Service, with the kind cluster up) | `demo-shop-aks` → Network |
| Network tab: AKS outbound through the load balancer with `0.0.0.0/0` to the firewall; the degraded node failing its load balancer probe; a route to a removed appliance | `demo-shop-aks`, its node scale sets, `demo-to-firewall` → Network |
| Network tab: an app's internet calls skipping the firewall (`demo-shop-plan` shows where each app's calls really leave: `demo-shop-checkout` through the firewall, ahead of the subnet's NAT gateway), a NAT gateway out of SNAT ports, a firewall near it, a VPN down, a Traffic Manager endpoint failing, a stale `privatelink` record, an unattached public IP | `demo-shop-web`, `demo-shop-plan`, `demo-shop-egress`, `demo-hub-fw`, `demo-hub-vpn`, `demo-shop-tm`, `privatelink.blob…`, `demo-shop-ingress-ip` → Network |
| Network tab beyond subnets: a Front Door origin failing every probe and a domain due for revalidation, its WAF only detecting; an Application Insights with public access off and no private link scope; a security group a rule names but no NIC is in; a storage account only learning in its perimeter; a DCR reached through its endpoint; a data collection endpoint nothing can reach, with the rule and machine depending on it | `demo-shop-fd`, `demoshopwaf`, `demo-legacy-ai`, `demo-shop-logs`, `demo-shop-ampls`, `demo-shop-syslog`, `demo-shop-web-asg`, `demo-shop-nsp`, `demo-shop-orders-flow`, `demo-legacy-dce` → Network (`edge.py`) |
| Capacity planning: nine pools with room, DaemonSets, quota, subnet IPs and list prices (fake region quota, VM size list and price list, no real call); **Fix an API** on `cart-service`, always at its HPA maximum (250m request, 900m used, a 30-day busy hour from fake Container Insights), `image-resizer` OOM-killed and `analytics-worker` with a pod waiting for room; *Plan a new API* sized like `cart-service`; try `Standard_D16ds_v5` on a pool | `demo-shop-aks` → Capacity planning (`capacity.py`, `cluster/fake_cluster.py` `HPAS`/`BUSY`, with the kind cluster up) |
| Scaling: an autoscale setting with a default, a weekday and a Black Friday profile, one rule reading a Service Bus queue; a plan scaling by itself at 18 of 20 workers; the cluster autoscaler's settings; serverless SQL, Event Hubs auto-inflate, a container app's replica rules | `demo-shop-plan`, `demo-shop-events`, `demo-shop-aks`, `reports`, `demo-shop-hub`, `demo-shop-api` → Scaling (`scale.py`) |
| What runs on it: the plan's two apps, one degraded (also in its Needs attention) | `demo-shop-plan` → Overview |
| Costs: two months by day, group, service and resource (node pools at list price), and a monthly budget on course to be passed; the same total on every page | Cost, Summary, a resource's Cost tab (`costs.py`) |
| A fired alert and a failed deployment (Triage) | a Sev1 alert on the cluster (`scenario.ALERTS`), `demo-shop-ingress-ip` Failed |

**Azure** (`fake_azure.py`, `scenario.py`, `network.py`, `scale.py`, `edge.py`, `apps.py`, `gateway.py`, `apim.py`, `containers.py`, `costs.py`, `openai.py`, `registry.py`, `factory.py`, `databricks.py`, `monitoring.py`, `base.py`, `kql.py`): tenant *Contoso Demo*, subscription `demo-prod-001`, resource
group `demo-shop-rg` with the cluster, a workspace, registry, Key Vault and identity, the network around them
(`network.py`: VNet, private endpoint, NSG, route table, NAT gateway, App Service plan with a web and a function app,
SQL server and database, Traffic Manager, plus a hub firewall and
VPN in `demo-hub-rg`; `edge.py`: Front Door and its WAF, Application Insights, a private link scope, a data collection
endpoint and rule, a Logic App, a security group and a perimeter; `apps.py`: the apps' domains, certificate,
deployments and health check; `gateway.py`: an Application Gateway and its WAF policy; `apim.py`: an API Management service; `containers.py`: a Container Apps environment, app and job; `openai.py`: an Azure OpenAI account; `registry.py`: a container registry and the AcrPull role assignment Resource Graph lists; `factory.py`: a Data Factory; `databricks.py`: a Databricks workspace; `backup.py`: a Recovery Services vault and the Logic Apps' runs and connections; `compute.py`: three virtual machines, their disks and a snapshot; `managed_redis.py`: an Azure Managed Redis cache; `directory.py`: Microsoft Graph beyond names, app registrations with owners and a federated credential, a group owner, the jobs identity's Microsoft Graph permissions and two SAML enterprise apps), and the node resource
group's scale sets (one per pool, instances named like the nodes; the node group's `managedBy` is the cluster, so its Overview lists them under *What it runs on*, with Resource Health now for each set and instance). Resource Graph queries run through a small KQL
evaluator over those rows (where, extend, project, mv-expand, order, take, distinct, summarize with count, make_set(_if), min, max and sum;
times as ISO text with `ago()`, `now()`, `todatetime()` and `24h`-style spans), in Resources, ResourceContainers,
HealthResources, AlertsManagementResources and ResourceChanges. The demo user is Reader on
the subscription. The console reads Kubernetes with a read-only ServiceAccount token (`.state/kubeconfig`); your
`~/.kube/config`, `az login` and real config are never read (`.state/` holds the demo's own config, cache and logs).

**Playground** (`playground/`, optional): `tickets-api`, a real API with an HPA and steady callers, on the real worker, and
New Relic's collectors for it. The rest of the cluster never changes; this is what makes *What happened*, *What changed*
and the HPA history show something.

```bash
demo/playground/up.sh                    # the API and its callers
demo/playground/scenario.sh              # lists the scenarios: peak, HPA stuck, out of memory, a new version…
demo/playground/newrelic.sh              # sends the cluster's data to your own New Relic (needs helm); remove stops it
```

Its numbers, the two New Relic keys and how to connect the console are in [GUIDE.md](GUIDE.md), parts 3 and 4.

## Link check

Clicks every link and button of the console and reports what's broken: page errors, a control that does nothing, a
link that lands under the pinned header, and Back that doesn't return to the same spot. It starts its own demo
console (port 8811) and headless Chrome (a throwaway profile), so a demo you have open on 8799 is left alone.

```bash
.venv/bin/python -m demo.linkcheck                       # every view, then each demo resource's tabs; Panes, then Classic
.venv/bin/python -m demo.linkcheck --layout panes --only browse
.venv/bin/python -m demo.linkcheck --route '#/triage'    # one page; repeatable
```

The report goes to `.state/linkcheck.txt`, one line per control: `ok`, `!!` (flagged, and why), `XX` (lost the
page) or `?`. A full run takes a few hours. It follows what an in-page click reveals (a group opened, a filter) two
levels down. Needs Google Chrome (`--chrome PATH` otherwise). The Key Vault, registry and network are fake entries, so
only their navigation is checked, not rows real Azure would return.

## When something shows empty

Every request the fake can't answer is answered empty and written to `.state/unknown-calls.log` (method, path,
parameters, the full KQL). Add the answer in `scenario.py` (`arm_get` for ARM paths, a resource in `RESOURCES` for
Resource Graph, `kql.py` for a KQL feature), and a line in `tests/test_demo.py` when a console read depends on it.
Not answered today: joins (the access audit, autoscale), an alert's own details, Service Health, metrics and
Container Insights (the cluster's tabs fall back to the Kubernetes API, as on a cluster without it).

## Known differences from AKS

- The kind control plane is a node (pool `default`, no VM size) and its static pods show as `Node/…` workloads.
- Node ages are the cluster's age; KWOK pods never use more than their annotations say.
- Fake nodes get no pod range (`up.sh` turns off `--allocate-node-cidrs`), or kindnet crashes routing to them.
