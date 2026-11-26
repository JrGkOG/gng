#!/usr/bin/env bash
# Repeatable cleanup for Dr Doom kind lanes or full local cluster teardown (A11).
# Usage:
#   deploy/kind_cleanup.sh              # cleans Dr Doom resources inside lane-1..4 (if present) & demo (keeps cluster)
#   deploy/kind_cleanup.sh --all        # deletes the entire kind cluster
#   deploy/kind_cleanup.sh lane-2       # cleans a single namespace
set -euo pipefail

CLUSTER_NAME="${KIND_CLUSTER_NAME:-dr-doom}"
MODE="${1:-lanes}"

if [[ "$MODE" == "--all" ]]; then
  if ! command -v kind >/dev/null 2>&1; then
    echo "error: kind CLI not found" >&2
    exit 1
  fi
  if kind get clusters 2>/dev/null | grep -qx "$CLUSTER_NAME"; then
    echo "[deploy/kind_cleanup] Deleting kind cluster '$CLUSTER_NAME'..."
    kind delete cluster --name "$CLUSTER_NAME"
  else
    echo "[deploy/kind_cleanup] Cluster '$CLUSTER_NAME' does not exist."
  fi
  exit 0
fi

if ! command -v kubectl >/dev/null 2>&1; then
  echo "error: kubectl CLI not found" >&2
  exit 1
fi

if [[ "$MODE" == "lanes" ]]; then
  NAMESPACES=(lane-1 lane-2 lane-3 lane-4 demo)
else
  NAMESPACES=("$MODE")
fi

for ns in "${NAMESPACES[@]}"; do
  if kubectl get namespace "$ns" >/dev/null 2>&1; then
    echo "[deploy/kind_cleanup] Cleaning Dr Doom workloads in namespace '$ns'..."
    kubectl -n "$ns" delete deployment,service,configmap,pod -l app.kubernetes.io/part-of=dr-doom --ignore-not-found=true
  fi
done

echo "[deploy/kind_cleanup] Cleanup complete."
