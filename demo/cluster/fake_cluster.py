"""Writes the demo cluster's fake AKS-sized nodes and workloads (KWOK) as YAML: python3 fake_cluster.py | kubectl apply -f -"""
import json
import sys

IMAGE = "AKSUbuntu-2404gen2containerd-202611.10.0"
PROVIDER_SUB = "00000000-0000-0000-0000-000000000000"
GPU_TAINT = {"key": "sku", "operator": "Exists", "effect": "NoSchedule"}

# pool: (vm size, mode, cores, GiB, max pods, node count, zones)
POOLS = {
    "system": ("Standard_D16ds_v5", "system", 16, 64, 60, 3, "123"),
    "web": ("Standard_D32ds_v5", "user", 32, 128, 110, 10, "231"),
    "orders": ("Standard_D32ds_v5", "user", 32, 64, 110, 8, "123"),
    "catalog": ("Standard_D32ds_v5", "user", 32, 64, 110, 11, "312"),
    "reports": ("Standard_D32ds_v5", "user", 32, 64, 60, 3, "123"),
    "search": ("Standard_D32ds_v5", "user", 32, 64, 30, 3, "123"),
    "gpu": ("Standard_NV6ads_A10_v5", "user", 6, 55, 110, 1, "3"),
}

# namespace, name, pool, replicas, cpu request, memory request (Mi), cpu used, memory used (Mi)
WORKLOADS = [
    ("web-prod", "storefront-api", "web", 50, "1600m", 1024, "330m", 530),
    ("web-prod", "product-api", "web", 20, "1500m", 1536, "550m", 640),
    ("web-prod", "checkout-api", "web", 15, "1", 768, "10m", 200),
    ("web-prod", "search-gateway", "web", 15, "1500m", 1024, "220m", 590),
    ("web-prod", "account-api", "web", 40, "1300m", 512, "120m", 300),
    ("web-prod", "wishlist-api", "web", 40, "1300m", 512, "90m", 260),
    ("web-prod", "cart-service", "web", 12, "250m", 512, "900m", 700),
    ("orders-prod", "order-service", "orders", 20, "8", 4096, "330m", 4930),
    ("orders-prod", "pickup-service", "orders", 7, "2500m", 768, "3m", 760),
    ("orders-prod", "inventory-sync", "orders", 6, "1", 768, "3m", 740),
    ("orders-prod", "returns-service", "orders", 5, "500m", 2048, "5m", 680),
    ("catalog-prod", "pricing-engine", "catalog", 40, "2", 2048, "370m", 470),
    ("catalog-prod", "rules-cron-api", "catalog", 35, "2", 1536, "1m", 990),
    ("catalog-prod", "availability-api", "catalog", 25, "2", 1536, "600m", 440),
    ("catalog-prod", "rules-engine", "catalog", 33, "800m", 1536, "590m", 370),
    ("catalog-prod", "price-feed", "catalog", 25, "1300m", 512, "170m", 280),
    ("reports-prod", "report-builder", "reports", 6, "1", 1024, "15m", 400),
    ("reports-prod", "export-worker", "reports", 4, "500m", 512, "10m", 200),
    ("search-prod", "indexer", "search", 6, "1", 1024, "15m", 300),
    ("ml-prod", "recommender", "gpu", 4, "800m", 1536, "150m", 1500),
    ("kube-system", "coredns-fake", "system", 6, "100m", 70, "5m", 40),
    ("platform", "ingress-gateway", "system", 6, "1", 512, "60m", 220),
]

# HPAs: namespace, workload, min, max, CPU target %. cart-service sits at its maximum: it uses 900m against 250m.
HPAS = [("web-prod", "cart-service", 4, 12, 70)]
# Its 30-day history for Container Insights (demo/capacity.py): CPU p99 a pod and memory max (Mi) at the busy hour.
BUSY = {"cart-service": ("1400m", 900)}

# DaemonSets on every fake node: name, namespace, cpu request, memory request (Mi), memory used (Mi)
DAEMONS = [
    ("mesh-proxy", "mesh-system", "1800m", 1024, 520),
    ("security-agent", "security", "20m", 90, 150),
    ("log-shipper", "logging", "50m", 200, 120),
]


def node_names():
    for pool, (_, _, _, _, _, count, _) in POOLS.items():
        seed = sum(ord(c) * 7919 for c in pool) % 90000000 + 10000000
        for i in range(count):
            yield pool, f"aks-{pool}-{seed}-vmss{i:06d}" if i < 10 else f"aks-{pool}-{seed}-vmss00000{chr(87 + i)}"


def node(pool, name, index):
    size, mode, cores, gib, max_pods, _, zones = POOLS[pool]
    capacity = {"cpu": str(cores), "memory": f"{gib}Gi", "pods": str(max_pods)}
    allocatable = {"cpu": f"{cores * 1000 - 400 - cores * 12}m", "memory": f"{int(gib * 1024 * 0.94)}Mi", "pods": str(max_pods)}
    labels = {
        "type": "kwok",
        "kubernetes.io/hostname": name,
        "kubernetes.io/os": "linux",
        "kubernetes.azure.com/agentpool": pool,
        "agentpool": pool,
        "kubernetes.azure.com/mode": mode,
        "kubernetes.azure.com/managedby": "aks",
        "node.kubernetes.io/instance-type": size,
        "topology.kubernetes.io/zone": f"canadacentral-{zones[index % len(zones)]}",
        "kubernetes.azure.com/node-image-version": IMAGE,
    }
    return {
        "apiVersion": "v1", "kind": "Node",
        "metadata": {"name": name, "labels": labels, "annotations": {
            "kwok.x-k8s.io/node": "fake", "node.alpha.kubernetes.io/ttl": "0",
            "metrics.k8s.io/resource-metrics-path": f"/metrics/nodes/{name}/metrics/resource"}},
        "spec": {"taints": [{"key": "sku", "value": "gpu", "effect": "NoSchedule"}] if pool == "gpu" else [],
                 "providerID": f"azure:///subscriptions/{PROVIDER_SUB}/resourceGroups/demo-nodes/providers/"
                               f"Microsoft.Compute/virtualMachineScaleSets/{name.rsplit('-', 1)[0]}"},
        "status": {"capacity": capacity, "allocatable": allocatable,
                   "nodeInfo": {"kubeletVersion": "v1.36.3", "osImage": "Ubuntu 24.04.3 LTS", "architecture": "amd64",
                                "operatingSystem": "linux", "containerRuntimeVersion": "containerd://2.1.4"}},
    }


def pod_template(app, pool, cpu, mem_mi, used_cpu, used_mem_mi):
    return {
        "metadata": {"labels": {"app": app}, "annotations": {
            "kwok.x-k8s.io/usage-cpu": used_cpu, "kwok.x-k8s.io/usage-memory": f"{used_mem_mi}Mi"}},
        "spec": {
            "nodeSelector": {"type": "kwok", **({"kubernetes.azure.com/agentpool": pool} if pool else {})},
            "tolerations": [GPU_TAINT],
            "containers": [{"name": app, "image": f"demo.example/{app}:1.0",
                            "resources": {"requests": {"cpu": cpu, "memory": f"{mem_mi}Mi"},
                                          "limits": {"memory": f"{mem_mi * 2}Mi"}}}],
        },
    }


def namespaces():
    names = {w[0] for w in WORKLOADS} | {d[1] for d in DAEMONS}
    return [{"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": n}} for n in sorted(names - {"kube-system"})]


def main():
    docs = namespaces()
    docs += [node(pool, name, i) for i, (pool, name) in enumerate(node_names())]
    for ns, app, pool, replicas, cpu, mem, used_cpu, used_mem in WORKLOADS:
        docs.append({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": app, "namespace": ns},
                     "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": app}},
                              "template": pod_template(app, pool, cpu, mem, used_cpu, used_mem)}})
    for ns, app, low, high, target in HPAS:
        docs.append({"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": {"name": app, "namespace": ns},
                     "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": app}, "minReplicas": low,
                              "maxReplicas": high, "metrics": [{"type": "Resource", "resource": {
                                  "name": "cpu", "target": {"type": "Utilization", "averageUtilization": target}}}]}})
    for app, ns, cpu, mem, used_mem in DAEMONS:
        docs.append({"apiVersion": "apps/v1", "kind": "DaemonSet", "metadata": {"name": app, "namespace": ns},
                     "spec": {"selector": {"matchLabels": {"app": app}},
                              "template": pod_template(app, None, cpu, mem, "5m", used_mem)}})
    sys.stdout.write("\n---\n".join(json.dumps(d) for d in docs) + "\n")


if __name__ == "__main__":
    main()
