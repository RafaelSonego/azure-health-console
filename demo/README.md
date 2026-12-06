# Demo: the console against a local AKS-sized cluster and a fake Azure

For developing and checking the AKS views (and anything else that needs content) without an Azure tenant. The
console runs unchanged; only its Azure HTTP session and token are replaced, and Kubernetes is a real API server.
Source checkout only: `demo/` isn't in the installed package, so nobody's install can switch it on.

**Needs:** Docker Desktop, running, with ~1.2 GB of memory free; `kind` and `kubectl` (`brew install kind kubectl`);
Python 3.11+; internet access the first time (`up.sh` downloads KWOK and metrics-server from GitHub). Run every
command from the repository root.

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"   # once
demo/cluster/up.sh                 # ~3 min the first time; safe to re-run
.venv/bin/python -m demo.run       # http://127.0.0.1:8799, scoped to the demo subscription; --port N for another
```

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
workloads, what each reserves and uses). metrics-server reads the fake nodes' usage from KWOK, so *Used now* works.

| Shows | How |
|---|---|
| Pools past 80% reserved, used ~2–20% | web, orders, catalog, gpu (`WORKLOADS` requests vs usage) |
| A workload using 120% of its memory request | `orders-prod/order-service` |
| A DaemonSet over its request in every pool | `security/security-agent` (like a security add-on's agent) |
| A tainted GPU pool | `gpu`, `sku=gpu:NoSchedule` |
| Real OOM kills, again and again | `shop-demo/image-resizer` (6 pods, 128 MiB limit) |
| Crash loop, not ready, Pending, failed Job | `cart-api`, `payments-api`, `analytics-worker`, `nightly-import` |
| A node on a degraded host with a redeploy date | one web node (`scenario.DEGRADED_NODE_INDEX`), 10 days ahead |

**Azure** (`fake_azure.py`, `scenario.py`, `kql.py`): tenant *Contoso Demo*, subscription `demo-prod-001`, resource
group `demo-shop-rg` with the cluster, a workspace, VNet, registry, Key Vault and identity, and the node resource
group's scale sets (one per pool, instances named like the nodes; the node group's `managedBy` is the cluster, so its Overview lists them under *What it runs on*, with Resource Health now for each set and instance). Resource Graph queries run through a small KQL
evaluator over those rows (where, extend, project, mv-expand, order, take, distinct). The demo user is Reader on
the subscription. The console reads Kubernetes with a read-only ServiceAccount token (`.state/kubeconfig`); your
`~/.kube/config`, `az login` and real config are never read (`.state/` holds the demo's own config, cache and logs).

## When something shows empty

Every request the fake can't answer is answered empty and written to `.state/unknown-calls.log` (method, path,
parameters, the full KQL). Add the answer in `scenario.py` (`arm_get` for ARM paths, a resource in `RESOURCES` for
Resource Graph, `kql.py` for a KQL feature), and a line in `tests/test_demo.py` when a console read depends on it.
Not answered today: joins and `summarize` (the access audit, Triage's AKS card, autoscale), cost, alerts, Service
Health, metrics and Container Insights (the cluster's tabs fall back to the Kubernetes API, as on a cluster without it).

## Known differences from AKS

- The kind control plane is a node (pool `default`, no VM size) and its static pods show as `Node/…` workloads.
- Node ages are the cluster's age; KWOK pods never use more than their annotations say.
- Fake nodes get no pod range (`up.sh` turns off `--allocate-node-cidrs`), or kindnet crashes routing to them.
