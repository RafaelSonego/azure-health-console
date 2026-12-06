#!/usr/bin/env bash
# Writes demo/.state/kubeconfig: the demo cluster with a read-only token, the only kubeconfig the demo console reads.
set -euo pipefail
cd "$(dirname "$0")"
CTX=kind-healthconsole-demo
k() { kubectl --context "$CTX" "$@"; }
k apply -f reader.yaml >/dev/null
until token=$(k -n kube-system get secret healthconsole-reader-token -o jsonpath='{.data.token}' 2>/dev/null) && [ -n "$token" ]; do sleep 1; done
server=$(k config view --minify --raw -o jsonpath='{.clusters[0].cluster.server}')
ca=$(k config view --minify --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')
mkdir -p ../.state && chmod 700 ../.state
umask 077
cat > ../.state/kubeconfig <<YAML
apiVersion: v1
kind: Config
current-context: healthconsole-demo
clusters:
  - name: healthconsole-demo
    cluster: {server: "$server", certificate-authority-data: "$ca"}
users:
  - name: healthconsole-reader
    user: {token: "$(printf %s "$token" | base64 --decode)"}
contexts:
  - name: healthconsole-demo
    context: {cluster: healthconsole-demo, user: healthconsole-reader}
YAML
echo "Wrote demo/.state/kubeconfig ($server)"
