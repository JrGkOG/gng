#!/usr/bin/env bash
# Build the Dr Doom sample_service image locally, record its digest, and load into kind (A01).
# Person D wires this script into root `Makefile` as the `make image` target.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_NAME="${IMAGE_NAME:-dr-doom-sample:local}"
CLUSTER_NAME="${KIND_CLUSTER_NAME:-dr-doom}"
DIGEST_OUT="${DIGEST_OUT:-$ROOT_DIR/artifacts/image-digest.json}"
SKIP_KIND_LOAD="${SKIP_KIND_LOAD:-0}"

if ! command -v docker >/dev/null 2>&1; then
  echo "error: docker CLI not found on PATH" >&2
  exit 1
fi

echo "[deploy/build_image] Building $IMAGE_NAME from sample_service/Dockerfile..."
docker build \
  -f "$ROOT_DIR/sample_service/Dockerfile" \
  -t "$IMAGE_NAME" \
  "$ROOT_DIR"

IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$IMAGE_NAME")"
CREATED_AT="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

mkdir -p "$(dirname "$DIGEST_OUT")"
cat >"$DIGEST_OUT" <<EOF
{
  "schema_version": 1,
  "image": "$IMAGE_NAME",
  "image_digest": "$IMAGE_ID",
  "cluster_name": "$CLUSTER_NAME",
  "built_at_utc": "$CREATED_AT"
}
EOF

echo "[deploy/build_image] Built $IMAGE_NAME ($IMAGE_ID)"
echo "[deploy/build_image] Recorded local digest at $DIGEST_OUT"

if [[ "$SKIP_KIND_LOAD" == "1" ]]; then
  echo "[deploy/build_image] SKIP_KIND_LOAD=1; skipping kind load."
  exit 0
fi

if ! command -v kind >/dev/null 2>&1; then
  echo "[deploy/build_image] warning: kind CLI not found; build succeeded, load skipped." >&2
  exit 0
fi

if kind get clusters 2>/dev/null | grep -qx "$CLUSTER_NAME"; then
  echo "[deploy/build_image] Loading $IMAGE_NAME into kind cluster '$CLUSTER_NAME'..."
  kind load docker-image "$IMAGE_NAME" --name "$CLUSTER_NAME"
  echo "[deploy/build_image] Loaded $IMAGE_NAME into kind cluster '$CLUSTER_NAME'."
else
  echo "[deploy/build_image] kind cluster '$CLUSTER_NAME' not running yet; run deploy/kind_setup.sh then re-run build_image.sh."
fi
