#!/usr/bin/env bash
# Builds the tickets-api test API (two versions), puts it in the demo cluster and starts normal traffic.
set -euo pipefail
cd "$(dirname "$0")"
. ./common.sh

docker build -q -t tickets-api:1.0 app
docker build -q -t tickets-api:1.1 --build-arg APP_VERSION=1.1 --build-arg CPU_MS=200 app
kind load docker-image --name healthconsole-demo tickets-api:1.0 tickets-api:1.1
k apply -f app.yaml
# A rebuilt image keeps its tag, so running pods wouldn't notice.
k -n playground rollout restart deploy/tickets-api deploy/tickets-load
k -n playground rollout status deploy/tickets-api --timeout=120s
echo "Ready. Next: demo/playground/scenario.sh (lists the scenarios), demo/playground/newrelic.sh (sends data to New Relic)"
