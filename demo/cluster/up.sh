#!/usr/bin/env bash
# Builds the local demo cluster in Docker Desktop: kind, KWOK fake AKS nodes, metrics-server, problem apps.
set -euo pipefail
cd "$(dirname "$0")"

KWOK=https://github.com/kubernetes-sigs/kwok/releases/download/v0.8.0
METRICS=https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.1/components.yaml
CTX=kind-healthconsole-demo
k() { kubectl --context "$CTX" "$@"; }
real_nodes_only='{"spec":{"template":{"spec":{"affinity":{"nodeAffinity":{"requiredDuringSchedulingIgnoredDuringExecution":{"nodeSelectorTerms":[{"matchExpressions":[{"key":"type","operator":"NotIn","values":["kwok"]}]}]}}}}}}}'

kind get clusters | grep -qx healthconsole-demo || kind create cluster --config kind.yaml

# Fake nodes must get no pod range: kindnet on the real nodes would route to them and crash.
CM=/etc/kubernetes/manifests/kube-controller-manager.yaml
if docker exec healthconsole-demo-control-plane grep -q -- "--allocate-node-cidrs=true" "$CM"; then
  docker exec healthconsole-demo-control-plane sed -i 's/--allocate-node-cidrs=true/--allocate-node-cidrs=false/' "$CM"
  until k -n kube-system get pod kube-controller-manager-healthconsole-demo-control-plane \
      -o jsonpath='{.spec.containers[0].command}' 2>/dev/null | grep -q "allocate-node-cidrs=false"; do sleep 2; done
  k -n kube-system wait --for=condition=Ready pod/kube-controller-manager-healthconsole-demo-control-plane --timeout=120s
fi

k apply -f "$KWOK/kwok.yaml"
k wait --for=condition=Established crd --all --timeout=60s
k apply -f "$KWOK/stage-fast.yaml" -f "$KWOK/metrics-usage.yaml" -f "$METRICS"
k apply -f kwok-address.yaml
k -n kube-system patch deploy kwok-controller --type=json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/args/1","value":"--node-ip=10.96.0.247"}]'
k -n kube-system get deploy metrics-server -o jsonpath='{.spec.template.spec.containers[0].args}' | grep -q kubelet-insecure-tls \
  || k -n kube-system patch deploy metrics-server --type=json \
       -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
for d in kube-system/coredns kube-system/metrics-server kube-system/kwok-controller local-path-storage/local-path-provisioner; do
  k -n "${d%/*}" patch deploy "${d#*/}" --type=merge -p "$real_nodes_only"
done
k -n kube-system rollout status deploy/kwok-controller --timeout=180s
k -n kube-system rollout status deploy/metrics-server --timeout=180s

python3 fake_cluster.py | k apply -f -
k apply -f problem-apps.yaml
./kubeconfig.sh
echo "Demo cluster ready: kubectl --context $CTX get nodes"
