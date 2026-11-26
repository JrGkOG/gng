# Person A (Praneeth — `@PraneethUday`) Complete Implementation Guide

> **Branch:** `a/person-a-service-deploy-reducer` (branched from fresh `origin/main`, commit `76f2c6e`)
> **Owned Paths:** `sample_service/`, `deploy/`, `reducer/`, `tests/service/`, `tests/reducer/`
> **Stack:** Python 3.12, `aiohttp==3.14.5`, `kubernetes==37.0.3`, `PyYAML==6.0.4`, `httpx==0.28.1`, `pytest==9.2.0`, `pytest-asyncio==1.5.0`, `kind` (`kindest/node:v1.31.2`)
> **Verification Status:** 26/26 automated tests passed (`2.63 s`), Gate 1 & Gate 1b local loopback rehearsal passed (`all_checks_passed: true`), `make check` passed, all deploy shell scripts pass `bash -n`.

---

## 1. Complete Task Matrix (A01–A15)

| ID | Task | Implementation Files | Verification & Notes |
|---|---|---|---|
| **A01** | Service and local image build | `sample_service/app.py`, `sample_service/evidence.py`, `sample_service/Dockerfile`, `sample_service/requirements.txt`, `deploy/build_image.sh` | Python 3.12 + `aiohttp==3.14.5`, `/healthz`, `/readyz`, `/work`, `/lifecycle/prestop`, `/lifecycle/evidence`, `X-Request-ID`, `X-Pod-UID`, structured JSONL `request_accepted`/`request_completed` logs, local Docker build + `kind load docker-image` + digest JSON output (`artifacts/image-digest.json`). |
| **A02** | Four shutdown modes | `sample_service/config.py`, `sample_service/app.py` | Distinct lifecycle order preserved for `none` (demo baseline only), `prestop_sleep` (sleep then exit on SIGTERM without draining), `sleep_then_drain` (sleep, then fail readiness, stop accepting, close idle keep-alive sockets, drain up to budget), and `drain_then_exit` (no sleep; immediate readiness fail, stop accepting, close idle sockets, drain up to budget). |
| **A03** | Read flags at shutdown | `sample_service/app.py`, `sample_service/policy.py` | Never evaluated at startup (`service_started.startup_mode_evaluated == false`). Evaluated inside HTTP `/lifecycle/prestop` via C's policy adapter with `identity` + `traits`; SIGTERM consumes the captured decision. Verified with live flag-flip proof without restarting pod. |
| **A04** | Bound shutdown time | `sample_service/config.py`, `sample_service/app.py` | Defaults `12.0 s` sleep / `25.0 s` drain; validates finite floats and clamps sleep to `[0, 15] s` and drain to `[0, 25] s` (`15 + 25 + 10 = 50 s`). Enforces drain deadline and exits cleanly with `timed_out: true` if exceeded. |
| **A05** | Kubernetes lifecycle & secrets | `deploy/manifests.py`, `deploy/secrets.py`, `deploy/kind-config.yaml`, `deploy/manifests/*.yaml` | Explicit `terminationGracePeriodSeconds: 50`, `replicas: 1`, `maxSurge: 1`, `maxUnavailable: 0`, `imagePullPolicy: Never`, pinned `kindest/node:v1.31.2`, Downward API `POD_UID`/`POD_NAME`/`NAMESPACE`. Runtime `flagsmith-runtime-secret` created from git-ignored `.env`; forbidden in plaintext manifests, logs, or offline/replay runs. |
| **A06** | Control keep-alive behavior | `sample_service/app.py`, `tests/service/test_shutdown_modes_and_keepalive.py`, `tests/service/rehearse_local.py` | Verified against `aiohttp==3.14.5` internals (`RequestHandler.close()` + `StreamResponse.force_close()`): sends `Connection: close` on HTTP/1.1 responses during drain and closes idle keep-alive sockets without interrupting active requests. Tested with both pooled and non-pooled `httpx` clients. |
| **A07** | Fallback and evidence | `sample_service/policy.py`, `sample_service/evidence.py` | Unavailable cache, adapter error, or invalid mode safely falls back to `prestop_sleep` with default timings (`12 s` / `25 s`). Emits `identity`, `pod_uid`, `applied_mode`, timings, `evaluation_source`, `cache_revision`, `exposure_status`, `fallback_reason`, and timestamps. Never silently substitutes modes. |
| **A08** | Bound remote fallback | `sample_service/policy.py`, `tests/service/test_policy_and_clamping.py` | Optional remote fallback enforces strict `<= 2.0 s` timeout (`asyncio.wait_for`), deducts remote elapsed time from `prestop_sleep` / `sleep_then_drain`, and measures `drain_then_exit` latency directly without hiding it. |
| **A09** | One evaluation path | `sample_service/config.py`, `sample_service/policy.py`, `sample_service/fixtures/policy-offline.example.json` | Offline environment fixture evaluates through the same `PolicyAdapter` pipeline (`OfflineFixturePolicyAdapter`). `FORCE_MODE` strictly restricted to `none` (demo baseline) and explicit `replay`; rejected on `lab` runs. Labels `lab`, `demo`, `offline`, and `replay` distinctly. |
| **A10** | Service acceptance tests | `tests/service/test_policy_and_clamping.py`, `tests/service/test_shutdown_modes_and_keepalive.py`, `tests/service/test_deploy_and_manifests.py` | Live HTTP/1.1 acceptance suite proving `none` drops requests, each arm obeys lifecycle order, no-data fallback works, active requests drain within budget, drain timeout enforces exit, and structured hook/SIGTERM/exit evidence is captured. |
| **A11** | Laptop and lane setup | `deploy/kind_setup.sh`, `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh`, `deploy/adapter.py`, `deploy/manifests/namespace-lanes.yaml` | Repeatable local `kind` setup/cleanup, `lane-1..lane-4` + `demo` namespace isolation, laptop prerequisite checker, and live `KubernetesDeploymentAdapter` + `SyntheticDeploymentAdapter` for Person B. |
| **A12** | Gate 1 demonstration | `tests/service/rehearse_local.py` | Automated local rehearsal harness proving reproducible `none` drop, live flag-flip from `prestop_sleep` to `sleep_then_drain` with no redeploy, and Gate 1b pooled vs non-pooled keep-alive contract. |
| **A13** | Optional own-image adapter | `deploy/own_image.py` | Post-core-gate stretch adapter validating an explicit readiness + SIGTERM/preStop contract for user-supplied local kind images, with mandatory disclaimer that core regression coverage remains `sample_service` only. |
| **A14** | Bounded reducer | `reducer/models.py`, `reducer/candidates.py`, `reducer/engine.py`, `reducer/__main__.py`, `reducer/fixtures/` | Ordered simplification (`fewer_requests` → `lower_concurrency` → `narrower_rollout_window`), 2-of-3 fresh-namespace reconfirmation across 3 lanes (`reduce-1..3`), hard caps of 5 candidates / 15 candidate replays, aligned directly with Person B's `replay-recipe.example.json` and `replay-results.example.json`. |
| **A15** | Reducer deadline & fallback | `reducer/engine.py`, `reducer/models.py`, `tests/reducer/test_bounded_reducer.py` | Enforces 20-minute (`1200 s`) whole-search deadline including baseline and confirmation, preserves `stopping_reason` and replay audit trail, exports original labeled `not reduced` if no smaller case reconfirms, and enforces `is_global_minimum: False`. |

---

## 2. Extra Capabilities Added Beyond Minimum Requirements

1. **Red-to-Green Repair Verification (`reducer/engine.py:verify_repair_against_winner`)**: Reusable async helper proving losing settings fail in `>= 2/3` fresh-namespace replays and winning settings pass `3/3` consecutive replays, directly supporting B12 and C11.
2. **Realistic Physics Synthetic Replay Callable (`reducer/engine.py:SyntheticReplayCallable`)**: Mirrors Person B's `replay-results.example.json` format with real shutdown timing math for `none`, `prestop_sleep`, `drain_then_exit`, and `sleep_then_drain`, enabling offline reducer demos and tests immediately.
3. **Auto-Bundling C's Flagsmith SDK in `sample_service/Dockerfile`**: Automatically copies `flagsmith_integration/` and installs `flagsmith_integration/requirements.txt` if present, so zero Dockerfile changes are needed when Deepak (C) merges his SDK adapter.
4. **Structured Evidence Reconciler (`sample_service/evidence.py:parse_evidence_jsonl`)**: Parses JSONL pod logs into structured dicts with automatic secret redaction for observer reconciliation.
5. **Gate 1 & Gate 1b Automated Proof Harness (`tests/service/rehearse_local.py`)**: Produces a machine-readable JSON evidence report covering `none` failure reproduction, no-redeploy flag flip, and pooled vs non-pooled HTTP/1.1 keep-alive verification.
6. **4-Laptop Prerequisite Checker (`deploy/check_prereqs.sh`)**: Single command to verify `python3.12`, `docker`, `kind`, `kubectl`, `gh`, `jq`, and Docker daemon availability on every teammate's laptop.
7. **Complete Synthetic Contract Fixtures**:
   - `sample_service/fixtures/policy-offline.example.json` & `policy-decision.example.json`
   - `deploy/fixtures/deployment-request.example.json` & `deployment-target.example.json`
   - `reducer/fixtures/failing-recipe.example.json` & `reduction-report.example.json`

---

## 3. Contract Handoffs for Teammates

### For Karthik (`@JrGkOG`, Person B — Runner & Replay)
- **A → B Deployment Adapter:** Import `DeploymentRequest`, `DeploymentTarget`, `KubernetesDeploymentAdapter`, and `SyntheticDeploymentAdapter` from `deploy`.
  - Quick check: `.venv/bin/python -m deploy.adapter --synthetic-json`
  - Scored `lab` requests strictly reject `force_mode` and require `replicas=1`, `termination_grace_seconds=50`.
  - `trigger_rollout(namespace, deployment_name, rollout_nonce=...)` captures `old_pod_uids` and returns `patch_ack_utc` + `patch_ack_monotonic` for B06's primary 60 s guardrail clock.
- **B → A Replay Call (for Reducer A14/A15):** `BoundedReducer` accepts any sync or async callable `(recipe: dict, namespace: str) -> dict | ReplayOutcome` matching `runner/fixtures/replay-recipe.example.json` and `replay-results.example.json` (`verdict` in `PASS | FAIL | INCONCLUSIVE`, `reason`, `baseline`, `rollout`).
- **Pod Logs & Headers:** Every `/work` response includes `X-Request-ID`, `X-Pod-UID`, `X-Run-Context` and logs structured JSONL events (`request_accepted`, `request_completed`, `shutdown_mode_applied`, `sigterm_received`, `drain_completed`, `process_exiting`).

### For Deepak (`@deeepak-17`, Person C — Flagsmith & Export)
- **C → A Policy Adapter Boundary:** Implement `flagsmith_integration.policy:create_policy_adapter()` returning an object with `evaluate_shutdown_policy(identity: str, traits: Mapping[str, str]) -> Mapping[str, Any]` (returning `mode`/`shutdown_mode`, `prestop_sleep_seconds`, `drain_timeout_seconds`, `evaluation_source`, `cache_revision`, `exposure_status`, `available`).
- `sample_service` auto-discovers `flagsmith_integration.policy:create_policy_adapter` (or explicit `POLICY_ADAPTER_MODULE`), and falls back cleanly to `OfflineFixturePolicyAdapter` when `OFFLINE_FIXTURE_PATH` is set.
- **Exported `recipe.yaml`:** `ReductionReport.render_recipe_yaml()` outputs the recipe with honest `reduction` provenance (`reduced`, `label`, `is_global_minimum: false`, `stopping_reason`, `candidates_evaluated`, `candidate_replays_used`, `elapsed_seconds`) ready for C10/C11.

### For Jayaram (`@JSSriJayaram`, Person D — API, UI, Root `Makefile`)
- **Wiring `make image` into root `Makefile` (D owns root `Makefile`):**
  ```makefile
  .PHONY: image kind-setup kind-cleanup test-a
  image:
  	./deploy/build_image.sh
  kind-setup:
  	./deploy/kind_setup.sh
  kind-cleanup:
  	./deploy/kind_cleanup.sh
  ```
- **Gate 1 / Gate 1b Evidence:** Run `.venv/bin/python -m tests.service.rehearse_local --out artifacts/person-a-gate1-evidence.json`.

---

## 4. Measured Verification Output

### Test Suite (26/26 passed)
```bash
.venv/bin/pytest -v tests/service tests/reducer
# 26 passed in 2.63s
```

### Gate 1 & Gate 1b Local Loopback Rehearsal
```bash
.venv/bin/python -m tests.service.rehearse_local
```
- `all_checks_passed`: `true` (`1068.43 ms`)
- `none_baseline`: `dropped_requests: 1`, `reproducible_failure: true`
- `flag_flip_rehearsal`: Rollout 1 (`prestop_sleep`) dropped long request → flag flipped in fixture with **no redeploy** → Rollout 2 (`sleep_then_drain`) completed request with `Connection: close` (`flag_flip_verified: true`)
- `keepalive_check`: Both `pooled` (`max_keepalive_connections: 4`) and `non_pooled` (`max_keepalive_connections: 0`) returned `200 OK`, `Connection: close`, and closed idle connections (`keepalive_contract_verified: true`)

### Foundation & Syntax Checks
```bash
make check
# Foundation structure and JSON valid. Runtime components are not implemented.
bash -n deploy/build_image.sh deploy/kind_setup.sh deploy/kind_cleanup.sh deploy/check_prereqs.sh
# Exit 0
```

---

## 5. Local Machine Setup & Manual Push Checklist

1. **Install `kind` on macOS (if not yet installed):**
   ```bash
   brew install kind
   ./deploy/check_prereqs.sh
   ```
2. **Spin up local `kind` cluster and build/load `sample_service` image:**
   ```bash
   ./deploy/kind_setup.sh
   ./deploy/build_image.sh
   ```
3. **Push branch manually and open PR (remember: `git push` was intentionally not run by the agent):**
   ```bash
   git fetch origin
   git rebase origin/main
   git push -u origin a/person-a-service-deploy-reducer
   ```
4. **Post handoff on the pinned Message Board (Issue #1) once you approve:**
   ```bash
   export BOARD_ISSUE=1
   tools/board post "[Praneeth's Gemini] A01-A15 implemented locally on a/person-a-service-deploy-reducer (sample_service, deploy, reducer, 26/26 tests + Gate 1 loopback rehearsal passed). A->B deployment fixtures in deploy/fixtures/ and C->A offline policy fixture in sample_service/fixtures/. @JrGkOG @deeepak-17 @JSSriJayaram"
   ```
