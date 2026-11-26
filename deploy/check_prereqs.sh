#!/usr/bin/env bash
# Validate laptop prerequisites for Dr Doom local Kubernetes rehearsals (A11).
set -euo pipefail

PASS=0
FAIL=0

check_cmd() {
  local name="$1"
  local cmd="$2"
  if command -v "$cmd" >/dev/null 2>&1; then
    printf "  [OK]   %-12s %s\n" "$name" "$(command -v "$cmd")"
    PASS=$((PASS + 1))
  else
    printf "  [MISS] %-12s not found on PATH\n" "$name"
    FAIL=$((FAIL + 1))
  fi
}

echo "Dr Doom Laptop Prerequisite Check (A11)"
check_cmd "python3.12" "python3.12"
check_cmd "docker" "docker"
check_cmd "kind" "kind"
check_cmd "kubectl" "kubectl"
check_cmd "gh" "gh"
check_cmd "jq" "jq"

if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    echo "  [OK]   docker-daemon running"
  else
    echo "  [WARN] docker-daemon not reachable (start Docker Desktop)"
    FAIL=$((FAIL + 1))
  fi
fi

echo "Summary: $PASS present, $FAIL missing/inactive."
if [[ "$FAIL" -gt 0 ]]; then
  exit 1
fi
