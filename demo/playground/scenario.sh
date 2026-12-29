#!/usr/bin/env bash
# One command per situation on tickets-api; run it with no name to list them.
set -euo pipefail
cd "$(dirname "$0")"
. ./common.sh

usage() {
  cat <<'TXT'
demo/playground/scenario.sh <name>
  normal       3 requests/s: 2 pods are enough
  peak         8 requests/s: the HPA adds pods (about 5) and everyone is served
  stuck        24 requests/s: the HPA sits at its maximum, 6 pods, and can't help any more
  oom          40 requests/s: more than 6 pods can serve; they fill up and are killed (OOMKilled)
  restart-all  every pod loses its database and restarts in the same second
  new-version  releases 1.1, which needs twice the CPU for each request
  rollback     goes back to 1.0
  reset        normal traffic, version 1.0
  status       the pods, the HPA and what callers get, right now
TXT
}
p() { k -n playground "$@"; }
traffic() { p set env deploy/tickets-load RATE="$1" >/dev/null; echo "Traffic: $1 requests/s. Give the HPA 1-2 minutes, then: scenario.sh status"; }
version() { p set image deploy/tickets-api api="tickets-api:$1" >/dev/null; p rollout status deploy/tickets-api --timeout=180s; }

case "${1:-}" in
  normal) traffic 3 ;;
  peak) traffic 8 ;;
  stuck) traffic 24 ;;
  oom) traffic 40 ;;
  restart-all)
    for pod in $(p get pods -l app=tickets-api --field-selector=status.phase=Running -o name); do
      p exec "$pod" -- kill -USR2 1 &
    done
    wait
    echo "Every pod was told its database is gone. See: scenario.sh status" ;;
  new-version) version 1.1 ;;
  rollback) version 1.0 ;;
  reset) traffic 3; version 1.0 ;;
  status)
    p get hpa tickets-api
    echo; p get pods -l app=tickets-api -o custom-columns='POD:.metadata.name,IMAGE:.spec.containers[0].image,READY:.status.containerStatuses[0].ready,RESTARTS:.status.containerStatuses[0].restartCount,LAST END:.status.containerStatuses[0].lastState.terminated.reason,AT:.status.containerStatuses[0].lastState.terminated.finishedAt'
    echo; p top pods -l app=tickets-api 2>/dev/null || echo "(no usage yet: metrics-server needs about a minute)"
    echo; p logs deploy/tickets-load --tail=3 || true ;;
  ""|-h|--help|help) usage ;;
  *) usage >&2; exit 1 ;;
esac
