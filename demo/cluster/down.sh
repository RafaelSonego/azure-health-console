#!/usr/bin/env bash
# Deletes the local demo cluster and frees its Docker Desktop memory.
set -euo pipefail
kind delete cluster --name healthconsole-demo
