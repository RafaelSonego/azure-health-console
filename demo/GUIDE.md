# How the playground is built, and how to build it yourself

[README.md](README.md) says how to run the demo. This says how it was made and why, so you can take it apart, break it
and build it again by hand. Every part ends with **Try it**: something small to break and fix.

| Part | What you learn | Files |
|---|---|---|
| [1. The cluster](#1-the-cluster) | what a Kubernetes cluster is made of | `cluster/kind.yaml`, `cluster/up.sh` |
| [2. The fake nodes](#2-the-fake-nodes) | what a node really is to Kubernetes | `cluster/fake_cluster.py` |
| [3. The test API](#3-the-test-api-and-its-scenarios) | requests, limits, the HPA, how memory kills a pod | `playground/` |
| [4. New Relic](#4-new-relic) | who collects what, and how to find it | `playground/newrelic.sh`, `newrelic-values.yaml` |
| [5. The fake Azure](#5-the-fake-azure) | how the console is fooled, and adding a resource | `fake_azure.py`, `scenario.py` |
| [6. From the page to the query](#6-from-the-page-to-the-query) | how the console gets its numbers | `healthconsole/` |

```text
your laptop
├─ Docker Desktop
│   └─ kind cluster "healthconsole-demo"
│       ├─ control-plane   real: the Kubernetes API, the scheduler, the KWOK controller
│       ├─ worker          real, pool "apps": tickets-api, the problem apps, New Relic's collectors ──► New Relic
│       └─ 39 nodes        fake (KWOK): they exist only in the Kubernetes API                             │
│                 ▲                                                                                       │
└─ demo console ──┴── Kubernetes: real   ·   Azure: fake (fake_azure.py)   ·   New Relic: real ◄──────────┘
```

**Everything at once.** From the repository root, with Docker Desktop running and
`brew install kind kubectl helm`:

```bash
demo/cluster/up.sh                       # parts 1 and 2, ~3 minutes the first time
demo/playground/up.sh                    # part 3, under a minute once its images are downloaded
demo/playground/newrelic.sh              # part 4, asks for your license key
~/.venvs/azure-health-console/bin/python -m demo.run    # part 5; your own venv's path if it's elsewhere
```

Every command below names the cluster (`--context kind-healthconsole-demo`), so it can't reach another one by
accident. To type less, for this terminal only:

```bash
alias kd='kubectl --context kind-healthconsole-demo'
```

## 1. The cluster

**kind** ("Kubernetes in Docker") runs each node as a container. `cluster/kind.yaml` asks for two: a control plane and
one worker.

```bash
kind create cluster --config demo/cluster/kind.yaml
kd get nodes -L kubernetes.azure.com/agentpool
docker ps                                # two containers: those are the two nodes
```

**Why two and not one?** The control plane runs the API server and the scheduler. In AKS Microsoft runs it and you never
see it; your apps are on worker nodes. One worker gives the apps the same kind of place to run.

**Why the labels?** In AKS a *node pool* is, to Kubernetes, a label on the node. `kind.yaml` puts AKS's own labels on the
worker (`kubernetes.azure.com/agentpool: apps`), and from then on everything that groups by pool treats it as one.

Kubernetes has no metrics of its own. `up.sh` installs **metrics-server**, which asks each node's kubelet what its pods
use now. `kubectl top` and the HPA both read it; without it, no autoscaling.

**Try it.** Take metrics-server away and watch what depends on it:

```bash
kd -n kube-system scale deploy/metrics-server --replicas=0
kd top nodes                             # an error: nobody to ask
kd -n playground get hpa                 # after a minute the target reads <unknown> (needs part 3)
kd -n kube-system scale deploy/metrics-server --replicas=1       # the fix
```

## 2. The fake nodes

A real cluster this size would need hundreds of cores. **KWOK** ("Kubernetes WithOut Kubelet") makes it fit in a laptop.

A node is an *object* in the API, like a Deployment. Normally a program on the machine, the kubelet, keeps saying "I'm
alive, and here are my pods". KWOK is one small program that says it for all 39 nodes. The scheduler can't tell: it
places pods by the numbers written on the node.

`cluster/fake_cluster.py` writes those numbers:

- `POOLS`: 7 pools, with VM size, cores, memory and how many nodes;
- `WORKLOADS`: 22 workloads: pods, what each pod *asks for*, and what it *uses*;
- the usage goes into two annotations on the pod (`kwok.x-k8s.io/usage-cpu`, `usage-memory`), and KWOK serves it to
  metrics-server as if it were measured.

```bash
python3 demo/cluster/fake_cluster.py | head -c 1500          # the YAML it writes, as JSON
kd describe node -l kubernetes.azure.com/agentpool=web | grep -A8 "Allocated resources" | head -9
```

That second command shows the thing to remember: *Allocated* is what pods **asked for**, not what they use. A pool can
be full and idle at once.

**What a fake node can't do:** run anything. A pod there says Running, but has no process, logs or network. So:

- anything that must really work has to be kept on the real nodes: `up.sh` does it for CoreDNS and metrics-server,
  `newrelic-values.yaml` for New Relic, and each real app with `nodeSelector`. Forget it and the pod "runs" and does
  nothing, with no error anywhere;
- its CPU and memory never change, so nothing there can run out of memory or make an HPA move. That's what part 3 is for.

**Try it.** Make a pod nobody has room for, and find out why from Kubernetes itself:

```bash
kd -n shop-demo get pods -l app=analytics-worker              # Pending: it asks for 64 cores
kd -n shop-demo describe pod -l app=analytics-worker | tail -5
kd -n shop-demo set resources deploy/analytics-worker --requests=cpu=10m,memory=16Mi     # the fix
```

`demo/cluster/up.sh` puts the problem back.

## 3. The test API and its scenarios

`playground/app/server.js` is `tickets-api`, about 60 lines of Node.js. Each request **holds 2 MB** and **needs 100 ms of
CPU**, one at a time, as Node.js runs JavaScript on one core. Those two facts are the whole experiment.

`load.js` is the callers. It sends a fixed number of requests a second *whether or not they're answered*. Real callers do
the same, and it matters: a load test that waits for each answer slows down with the API and never shows the problem.

```bash
demo/playground/up.sh                    # builds the image, copies it into the cluster, starts 3 requests/s
demo/playground/scenario.sh              # lists the scenarios
demo/playground/scenario.sh status       # pods, HPA, and what callers get
```

`kind load docker-image` copies the image into the nodes, so no registry is needed. `imagePullPolicy: Never` in
`app.yaml` tells Kubernetes not to look for one.

### The numbers

From `app.yaml`: request 250m CPU and 128 Mi, limit 500m CPU and 256 Mi, HPA from 2 to 6 pods at 70% CPU.

| | How it's worked out | Result |
|---|---|---|
| The most one pod can serve | 500m limit ÷ 100 ms a request | **5 requests/s** |
| When the HPA adds a pod | 70% of the 250m **request** = 175m | 1.75 requests/s a pod |
| The most the app can serve | 6 pods × 5 | **30 requests/s** |

- **Request**: what the scheduler sets aside, and what the HPA's percentage is *of*. It isn't a cap: a pod can be at 180%.
- **CPU limit**: at the limit a pod is slowed down. Nothing is killed.
- **Memory limit**: past it the kernel kills the container: `OOMKilled`. Memory can't be slowed down.
- **The HPA's sum**: `pods wanted = ceil(pods now × usage now ÷ target)`, on the **average** over the pods, and it does
  nothing while usage is within 10% of the target. Every 15 seconds.

### The scenarios

| Command | Requests/s | What you should see | Why |
|---|---|---|---|
| `normal` | 3 | 2 pods, around 60% | 3 × 100 ms = 300m ÷ 2 pods = 150m, under the target |
| `peak` | 8 | about 5 pods, every call answered | 800m ÷ 175m = 4.6, rounded up |
| `stuck` | 24 | 6 pods, around 160%, every call answered | the HPA wants 14 pods and may only have 6 |
| `oom` | 40 | `OOMKilled`, restarts, timeouts | 40 is more than the 30 it can serve |
| `restart-all` | as it was | every pod restarts in the same second | they share something: a database |
| `new-version` | as it was | about 4 pods for the traffic 2 used to serve | 1.1 needs 200 ms a request; the HPA hides it |

The HPA adds pods within a minute but waits **5 minutes** before it takes any away, so after a busy scenario the extra pods
stay a while.

`stuck` and `oom` look the same on the HPA: 6 of 6, over target. **The difference is the pods:** in `stuck` each one keeps
up; in `oom` each gets more than 5 a second, so requests queue, each holding 2 MB, until the pod reaches 256 Mi.

**Where you start from matters.** From `stuck` (6 pods), all six fill up. Straight from `normal` (2 pods), both are killed
within a minute and the HPA **never adds one**: a pod that keeps restarting has no usage to report, so its target reads
`<unknown>` and it does nothing. The pods needed most are the ones it can't see.

Then it gets worse by itself: while one pod restarts, the others get its share and fill faster. More pods would help here,
but the reason is in the app: **it accepts work without limit**. That's the fix to try:

**Try it.** Let the API say no when it's full:

```bash
demo/playground/scenario.sh oom          # wait 2 minutes, see the OOMKilled in: scenario.sh status
kd -n playground set env deploy/tickets-api MAX_WAITING=10       # at most 10 waiting: 20 MB
demo/playground/scenario.sh status       # after a minute: 503s for some callers, and no more restarts
kd -n playground set env deploy/tickets-api MAX_WAITING-         # puts the bug back
demo/playground/scenario.sh reset
```

The pods serve about as many calls either way (some 430 of every 600). What changes is the rest: with the limit they get
a quick 503 and can try again; without it they wait 10 seconds for nothing, and take the pods down with them.

## 4. New Relic

### Two keys

| Key | Used by | For | Where it's kept |
|---|---|---|---|
| **License key** (ingest) | the collectors in the cluster, `tickets-api` | sending data | a Secret in the local cluster |
| **User key** (`NRAK-…`) | the console | reading data | your Mac's keychain |

Use your **personal** account for both. In New Relic: your name (bottom left) → **API keys**. Neither goes in a file here:
the script reads the license key with a hidden prompt, and the console stores the user key in the keychain.

```bash
demo/playground/newrelic.sh              # install, or change settings after editing newrelic-values.yaml
demo/playground/newrelic.sh remove       # stops sending, deletes the key from the cluster
```

A wrong or mistyped key shows as *license key appears to be invalid* in `kd -n playground logs deploy/tickets-api`. Run
`remove`, then the script again: it only asks when no key is stored.

### What it installs

`nri-bundle` is a Helm chart made of smaller ones. `kd -n newrelic get pods` shows them:

| Part | Where it runs | What it asks | What you get in New Relic |
|---|---|---|---|
| `newrelic-infrastructure` | one pod a node (DaemonSet), plus one | the kubelet, and kube-state-metrics | `K8sContainerSample`, `K8sPodSample`, `K8sNodeSample`, `K8sHpaSample`… |
| `kube-state-metrics` | one pod | the Kubernetes API: what *should* be running | nothing itself: the part above reads it |
| `nri-kube-events` | one pod | the API's events | `InfrastructureEvent` |
| `nri-metadata-injection` | one pod | nothing: it adds the pod's names to new pods' env | links an app to its pod |
| the Node.js agent | inside `tickets-api` | the app's own requests | `Transaction`, with `host` = the pod's name |

The last one isn't in the chart: it's a package in the app's image, loaded by `node -r newrelic` when a license key is
there. **The cluster's collectors see CPU and memory; only an agent inside the app sees requests.** Requests per pod need
both, joined by the pod's name.

### The settings that matter

In `newrelic-values.yaml`:

- **`cluster: demo-shop-aks`**: the name on every row. The console looks its cluster up by it, so it has to be the Azure
  resource's name, in AKS too.
- **`nodeSelector`**: the one real worker. On a fake node the collectors would "run" and send nothing.
- **`lowDataMode: true`**: fewer attributes and a reading every 30 seconds, not 15.
- **`privileged: false`**: Kubernetes' numbers only, no access to the host's disk and processes.
- **`kube-state-metrics` and `nri-kube-events`**: off in the chart. Without them there's no HPA history and no events.
- **`newrelic-logging`** is off: logs are usually most of the data. See *Try it*.
- **`region`**: change it to `EU` if your account is there.

### Finding things: NRQL

In New Relic, **Query your data**. It reads like SQL with time built in. Start by asking what exists:

```sql
SHOW EVENT TYPES SINCE 1 hour ago
SELECT keyset() FROM K8sContainerSample SINCE 10 minutes ago
```

Then, on `tickets-api`:

```sql
-- memory of each pod against its limit
SELECT max(memoryWorkingSetBytes)/1048576 AS 'MB', latest(memoryLimitBytes)/1048576 AS 'limit' FROM K8sContainerSample
WHERE clusterName = 'demo-shop-aks' AND deploymentName = 'tickets-api' FACET podName TIMESERIES SINCE 1 hour ago

-- requests a minute for each pod
SELECT rate(count(*), 1 minute) FROM Transaction WHERE appName = 'tickets-api' FACET host TIMESERIES SINCE 1 hour ago

-- the HPA: pods it has against pods it wants
SELECT max(currentReplicas), max(desiredReplicas), max(maxReplicas) FROM K8sHpaSample
WHERE clusterName = 'demo-shop-aks' AND displayName = 'tickets-api' TIMESERIES SINCE 1 hour ago

-- restarts, and why
SELECT sum(restartCountDelta) FROM K8sContainerSample
WHERE clusterName = 'demo-shop-aks' AND deploymentName = 'tickets-api' FACET podName, lastTerminatedExitReason SINCE 1 hour ago
```

**Two things these numbers don't show**, both easy to miss in a real incident:

- Readings are 30 seconds apart. A pod that fills up in 20 is killed between two of them, so its memory looks normal right
  up to the kill. Believe the restart and its reason, not the line.
- `Transaction` has only the requests the app **finished**. A caller that timed out isn't in it, so *failed* can be 0 while
  most calls fail. `scenario.sh status` shows the callers' side.

`reason` is what a container is doing now; `lastTerminatedExitReason` is why it last ended. To count kills, use the second.

### How much it sends

Check on the first day, against what your plan includes (your name → **Administration** → plan and usage):

```sql
SELECT sum(GigabytesIngested) FROM NrConsumption FACET usageMetric SINCE 1 day ago
```

Data is sent only while the cluster runs, so *a week earlier* is empty unless it was running then. Compare with *the hours
just before*. When you stop for the day, `demo/playground/newrelic.sh remove` or `demo/cluster/down.sh`.

### Connect the console

1. Start it: `python -m demo.run`, then **Settings → Integrations** and press **Add connection**
   (New Relic).
2. Give it a name (*NR playground*), your region and your account ID, and paste the user key.
3. **Test connection**, tick **Enabled**, **Save**, then pick it in the Scope bar.

The demo has its own settings (`demo/.state/config.yaml`) and its own tenant, and the key is stored for that tenant, so a
connection you use with a real tenant is never touched.

**Try it.** Turn the logs on, and see what they cost: set `newrelic-logging: {enabled: true}`, run `newrelic.sh` again,
wait an hour, and compare `usageMetric` in the query above. Then `SELECT message FROM Log WHERE pod_name LIKE
'tickets-api%'`. If nothing comes, look at where its pods run: does it need the `nodeSelector` too?

## 5. The fake Azure

The console reads Azure over HTTP, through one session object. `run.py` swaps that object and the sign-in token for
fakes, and nothing else: the console's own code runs unchanged. New Relic's client has its own session, which isn't
swapped, so it reaches the real New Relic.

`fake_azure.py` receives each request and looks for an answer:

- **Resource Graph** (lists of resources): a small KQL evaluator (`kql.py`) over the rows in `scenario.RESOURCES`;
- **one resource's own settings**: `arm_get` in `scenario.py`;
- **no answer?** It returns an empty one and writes the request to `.state/unknown-calls.log`.

**Try it.** Add a resource. In `scenario.py`, inside `RESOURCES`:

```python
resource(RG, "Microsoft.ManagedIdentity/userAssignedIdentities", "demo-my-first-id", properties={
    "principalId": "11111111-2222-4333-8444-555555555555", "clientId": "66666666-7777-4888-8999-000000000000",
    "tenantId": TENANT_ID}),
```

Restart `demo.run`, open Browse → `demo-shop-rg`, click through its tabs, then read `.state/unknown-calls.log`: every line
is something the console asked that the demo doesn't answer yet. That's how all the other resources were added.

## 6. From the page to the query

What happens when you open `tickets-api` → **What happened**:

1. **The page** (`web/static/js/aks-incident.js`) asks the console for `/api/workload/incident`, with the cluster,
   namespace, workload, hours and the other time to compare with.
2. **The route** (`web/routes/workloads.py`) checks those values, and picks the monitoring tool from the Scope bar.
3. **The core** (`core/explore/time_compare.py`, `core/explore/workload_incident.py`) asks Container Insights first. The demo has no
   data there, so it asks the tool, by *capability* ("can you give a workload's incident?"), never by name.
4. **The provider** (`core/integrations/nr_data.py`) writes the NRQL. Another tool would be another file here.
5. **The client** (`core/integrations/newrelic.py`) sends it, and refuses anything that isn't a read.
6. The answer comes back with **the queries that were sent**, and the page shows them.

**Try it.** Run a scenario, open *What happened*, copy a query it shows and run it in New Relic. The numbers should match.
If they don't, you've found a bug, in the console or in how you read it. Both are worth knowing.

## Build it again by hand

You know it when you can do it without the scripts:

1. `demo/cluster/down.sh`, then `kind create cluster` with a file you wrote: one control plane, one worker with a label.
2. Install metrics-server. `kubectl top nodes` fails: read its log, find the missing flag, compare with `up.sh`.
3. Write a Deployment, a Service and an HPA for `tickets-api:1.0`. Work out the numbers in part 3 before you run it.
4. `helm install` `nri-bundle` with only a cluster name and a key. See which questions in part 4 you can't answer yet, and
   turn on the part that answers each.
