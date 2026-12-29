# Sourced by the playground scripts: every command goes to the local demo cluster, never to your current context.
CTX=kind-healthconsole-demo
k() { kubectl --context "$CTX" "$@"; }
kind get clusters 2>/dev/null | grep -qx healthconsole-demo || { echo "The demo cluster isn't up: run demo/cluster/up.sh first." >&2; exit 1; }
