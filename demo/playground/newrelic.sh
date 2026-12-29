#!/usr/bin/env bash
# Sends the demo cluster's data to your own New Relic account: newrelic.sh [install|remove]
set -euo pipefail
cd "$(dirname "$0")"
. ./common.sh
CHART_VERSION=9.0.7
# Your own Helm repositories aren't read: a stale one there would stop the install.
export HELM_REPOSITORY_CONFIG=/dev/null

store_key() {
  local key
  echo "Your personal account's license key (New Relic: your name > API keys > type INGEST - LICENSE)."
  read -rsp "License key (hidden as you paste): " key; echo
  case "$key" in
    "") echo "No key typed, nothing changed." >&2; exit 1 ;;
    NRAK-*) echo "That's a user key, for reading. Sending data needs the license key." >&2; exit 1 ;;
  esac
  for ns in newrelic playground; do
    k get namespace "$ns" >/dev/null 2>&1 || k create namespace "$ns" >/dev/null
    # Through stdin: an argument would show in the process list.
    printf %s "$key" | k -n "$ns" create secret generic newrelic-license --from-file=licenseKey=/dev/stdin --dry-run=client -o yaml | k apply -f - >/dev/null
  done
  echo "Stored in the local cluster only (secret newrelic-license)."
}

case "${1:-install}" in
  install)
    k -n newrelic get secret newrelic-license >/dev/null 2>&1 && k -n playground get secret newrelic-license >/dev/null 2>&1 || store_key
    helm upgrade --install newrelic-bundle nri-bundle --repo https://helm-charts.newrelic.com --version "$CHART_VERSION" \
      --kube-context "$CTX" --namespace newrelic --values newrelic-values.yaml --wait --timeout 5m
    # Its pods read the key when they start.
    if k -n playground get deploy tickets-api >/dev/null 2>&1; then k -n playground rollout restart deploy/tickets-api; fi
    echo "Sending. Data shows in New Relic in 2-3 minutes: FROM K8sContainerSample SELECT count(*) WHERE clusterName = 'demo-shop-aks'" ;;
  remove)
    helm uninstall newrelic-bundle --kube-context "$CTX" --namespace newrelic --ignore-not-found
    k -n newrelic delete secret newrelic-license --ignore-not-found
    k -n playground delete secret newrelic-license --ignore-not-found
    if k -n playground get deploy tickets-api >/dev/null 2>&1; then k -n playground rollout restart deploy/tickets-api; fi
    echo "Nothing is sent any more, and the license key is gone from the cluster." ;;
  *) echo "newrelic.sh [install|remove]" >&2; exit 1 ;;
esac
