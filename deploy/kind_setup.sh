#!/usr/bin/env bash
# Repeatable local kind cluster + demo namespace setup (A05, A11).
# Never commits or prints Flagsmith keys; injects runtime Secret only from local git-ignored .env.
#
# Lane namespaces (lane-1..4) are NOT created by default: B's runner creates a fresh lane-N for
# every rehearsal and deletes it afterwards (runner/namespace.py), and fails with 409 if it
# already exists. deploy.adapter.deploy() creates the Flagsmith Secret inside each fresh lane.
# Set CREATE_LANES=1 only for manual experiments without B's runner.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLUSTER_NAME="${KIND_CLUSTER_NAME:-dr-doom}"
KIND_CONFIG="${KIND_CONFIG:-$ROOT_DIR/deploy/kind-config.yaml}"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env}"
INJECT_SECRETS="${INJECT_SECRETS:-1}"
CREATE_LANES="${CREATE_LANES:-0}"
SECRET_NAME="flagsmith-runtime-secret"

for bin in docker kind kubectl; do
  if ! command -v "$bin" >/dev/null 2>&1; then
    echo "error: required binary '$bin' not found on PATH" >&2
    exit 1
  fi
done

if kind get clusters 2>/dev/null | grep -qx "$CLUSTER_NAME"; then
  echo "[deploy/kind_setup] kind cluster '$CLUSTER_NAME' already exists."
else
  echo "[deploy/kind_setup] Creating kind cluster '$CLUSTER_NAME' using $KIND_CONFIG..."
  kind create cluster --name "$CLUSTER_NAME" --config "$KIND_CONFIG"
fi

kubectl config use-context "kind-${CLUSTER_NAME}" >/dev/null

NAMESPACES=(demo)
echo "[deploy/kind_setup] Applying demo namespace..."
kubectl apply -f "$ROOT_DIR/deploy/manifests/namespace-demo.yaml"
if [[ "$CREATE_LANES" == "1" ]]; then
  echo "[deploy/kind_setup] CREATE_LANES=1: applying lane-1..4 (do not use with B's runner; it creates its own)..."
  kubectl apply -f "$ROOT_DIR/deploy/manifests/namespace-lanes.yaml"
  NAMESPACES+=(lane-1 lane-2 lane-3 lane-4)
fi

if [[ "$INJECT_SECRETS" == "1" && -f "$ENV_FILE" ]]; then
  # The key only ever travels through pipes, shell variables and a private temp file, never as
  # a command-line argument (arguments are visible to every local user via `ps`).
  FLAGSMITH_KEY="$(
    grep -E '^[[:space:]]*(export[[:space:]]+)?FLAGSMITH_ENVIRONMENT_KEY=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d "\"'\r" || true
  )"
  FLAGSMITH_KEY="${FLAGSMITH_KEY#"${FLAGSMITH_KEY%%[![:space:]]*}"}" # trim leading whitespace (bash builtin)
  FLAGSMITH_KEY="${FLAGSMITH_KEY%"${FLAGSMITH_KEY##*[![:space:]]}"}" # trim trailing whitespace (bash builtin)
  if [[ -n "$FLAGSMITH_KEY" ]]; then
    if [[ "$FLAGSMITH_KEY" != ser.* ]]; then
      echo "error: FLAGSMITH_ENVIRONMENT_KEY in $ENV_FILE must be a server-side key starting with 'ser.' (key redacted)." >&2
      exit 1
    fi
    KEY_FILE="$(mktemp)"
    trap 'rm -f "$KEY_FILE"' EXIT
    chmod 600 "$KEY_FILE"
    printf 'FLAGSMITH_ENVIRONMENT_KEY=%s\n' "$FLAGSMITH_KEY" >"$KEY_FILE" # printf is a builtin: no process args
    for ns in "${NAMESPACES[@]}"; do
      kubectl -n "$ns" create secret generic "$SECRET_NAME" \
        --from-env-file="$KEY_FILE" \
        --dry-run=client -o yaml | kubectl apply -f - >/dev/null
    done
    rm -f "$KEY_FILE"
    echo "[deploy/kind_setup] Runtime Flagsmith Secret '$SECRET_NAME' injected into ${NAMESPACES[*]} (key redacted)."
  else
    echo "[deploy/kind_setup] No FLAGSMITH_ENVIRONMENT_KEY in $ENV_FILE; running without live Secret (offline/CI safe)."
  fi
else
  echo "[deploy/kind_setup] Skipping Flagsmith Secret injection (offline/CI mode)."
fi

echo "[deploy/kind_setup] Ready. Cluster='kind-${CLUSTER_NAME}', namespaces=${NAMESPACES[*]}."
