# Person A (`@PraneethUday`) — Complete Implementation & Handoff Guide

- **Project:** Dr Doom (DrainDoctor Proposal v3 · Revision 2)
- **Owner:** Praneeth (`@PraneethUday`, Area A)
- **Owned Paths:** `sample_service/`, `deploy/`, `reducer/`, `tests/service/`, `tests/reducer/`
- **Branch:** `a/person-a-service-deploy-reducer`
- **Pinned Stack:** Python 3.12, `aiohttp==3.14.5`, `kubernetes==37.0.3`, `PyYAML==6.0.4`, `kindest/node:v1.31.2`

---

## 1. Checklist Coverage (A01 – A15)

| Task | Deliverable | Implementation Files | Verification |
|---|---|---|---|
| **A01** Service & image | Python 3.12 + `aiohttp` sample service, `/readyz`, `/healthz`, `/work`, `X-Request-ID` & `X-Pod-UID`, structured JSONL accepted/completed logs, multi-layer `Dockerfile`, local `kind load docker-image` builder + digest recorder | `sample_service/app.py`, `sample_service/evidence.py`, `sample_service/Dockerfile`, `deploy/build_image.sh` | `tests/service/test_shutdown_modes_and_keepalive.py` |
| **A02** Four shutdown modes | `none` (demo baseline only; rejected in `lab`), `prestop_sleep` (control), `sleep_then_drain`, `drain_then_exit` with distinct sleep, readiness, stop-accepting, and drain ordering | `sample_service/config.py`, `sample_service/app.py` | `tests/service/test_shutdown_modes_and_keepalive.py` |
| **A03** Read flags at shutdown | Zero startup policy evaluation (`startup_mode_evaluated: false`); `/lifecycle/prestop` evaluates C's policy adapter with `identity` + `traits`; `SIGTERM` consumes the chosen mode; live flag-flip affects the very next rollout without restart/rebuild | `sample_service/policy.py`, `sample_service/app.py` | `test_startup_never_evaluates_policy_until_prestop`, `test_running_pod_picks_up_flipped_flag_at_shutdown` |
| **A04** Bound shutdown time | Default sleep `12 s`, drain `25 s`; clamp sleep to `[0, 15] s` and drain to `[0, 25] s`; enforce drain deadline and record `timed_out` | `sample_service/config.py`, `sample_service/app.py` | `test_clamp_timings_defaults_and_bounds`, `test_drain_deadline_enforced_when_request_exceeds_budget` |
| **A05** Kubernetes lifecycle & Secrets | `replicas: 1`, `maxSurge: 1`, `maxUnavailable: 0`, explicit `terminationGracePeriodSeconds: 50`, `imagePullPolicy: Never`, pinned `kindest/node:v1.31.2`, runtime Secret injection from git-ignored `.env` (`FLAGSMITH_ENVIRONMENT_KEY`), zero keys in `offline` / `replay` | `deploy/manifests.py`, `deploy/secrets.py`, `deploy/kind-config.yaml`, `deploy/manifests/*.yaml` | `tests/service/test_deploy_and_manifests.py` |
| **A06** Control keep-alive behavior | Verified against `aiohttp==3.14.5`: during drain, sends `Connection: close` + `response.force_close()` on HTTP/1.1 responses and calls `RequestHandler.close()` to close idle keep-alive sockets without interrupting active requests | `sample_service/app.py` | `test_sleep_then_drain_completes_inflight_and_sends_connection_close[pooled_keepalive\|non_pooled]` |
| **A07** Fallback & evidence | Unavailable local environment data falls back safely to `prestop_sleep` + `12 s / 25 s` with full JSONL audit fields (`identity`, `pod_uid`, `applied_mode`, `evaluation_source`, `fallback_reason`, timestamps); never silently substitutes | `sample_service/policy.py`, `sample_service/evidence.py` | `test_unavailable_data_falls_back_to_prestop_sleep_with_evidence` |
| **A08** Bound remote fallback | Enforces `<= 2.0 s` remote timeout; subtracts remote evaluation elapsed time from `effective_prestop_sleep_seconds` on sleeping modes; preserves unhidden latency on `drain_then_exit` | `sample_service/policy.py` | `test_remote_fallback_timeout_and_sleep_accounting` |
| **A09** One evaluation path | `OfflineFixturePolicyAdapter` runs through the same `BoundedPolicyEvaluator`; `FORCE_MODE` strictly restricted to `none` demo baseline and explicit `replay` runs (raises `ValueError` in `lab`); distinct `run_context` labels (`lab`, `demo`, `offline`, `replay`) | `sample_service/config.py`, `sample_service/policy.py` | `test_force_mode_forbidden_in_lab_context`, `test_offline_fixture_refresh_affects_next_rollout` |
| **A10** Service acceptance tests | Automated acceptance tests covering `none` drops, lifecycle ordering per arm, no-data fallback, drain budget deadline, and JSONL event reconciliation | `tests/service/test_shutdown_modes_and_keepalive.py` | `pytest tests/service -v` |
| **A11** Laptop & lane setup | Repeatable `deploy/kind_setup.sh`, `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh`, `lane-1`..`lane-4` + `demo` namespaces, and `KubernetesDeploymentAdapter` + `SyntheticDeploymentAdapter` | `deploy/adapter.py`, `deploy/kind_setup.sh`, `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh` | `test_synthetic_deployment_adapter_lanes_and_rollout` |
| **A12** Gate 1 demonstration | Standalone local service-half rehearsal runner executing `none` drop, live flag-flip (`prestop_sleep` -> `sleep_then_drain` with zero redeploy), and Gate 1b pooled vs non-pooled keep-alive verification | `tests/service/rehearse_local.py` | `.venv/bin/python tests/service/rehearse_local.py` |
| **A13** Optional own-image adapter | Post-core-gate local `OwnImageContract` & Deployment/Service builder requiring explicit readiness + `SIGTERM` acknowledgment, stamped with core-coverage disclaimer (`sample_service` remains sole core regression target) | `deploy/own_image.py` | `test_own_image_optional_contract_and_disclaimer` |
| **A14** Bounded reducer | Shrinks failing recipes in strict order (`fewer_requests` -> `lower_concurrency` -> `narrower_rollout_window`), keeping candidates only on `>= 2` of `3` fresh-namespace failures across `reduce-1..3`, capped at `5` candidates / `15` candidate replays | `reducer/candidates.py`, `reducer/engine.py`, `reducer/models.py` | `tests/reducer/test_bounded_reducer.py` |
| **A15** Reducer deadline & fallback | Enforces `20 min (1200 s)` whole-search deadline (including baseline & confirmation); preserves `stopping_reason` and per-replay evidence; exports original as `"not reduced"` if no smaller candidate reconfirms; never claims `"global minimum"` (`is_global_minimum: false`) | `reducer/engine.py`, `reducer/models.py` | `test_twenty_minute_whole_search_deadline_enforced`, `test_fallback_exports_original_as_not_reduced_when_nothing_reconfirms` |

---

## 2. Extra Capabilities Added for Smooth Team Integration

1. **Auto-wired C Integration in `sample_service/Dockerfile` & `policy.py`:**
   - `sample_service/Dockerfile` automatically copies `flagsmith_integration/` and installs `flagsmith_integration/requirements.txt` if present, and `load_policy_adapter()` auto-discovers `flagsmith_integration.policy:create_policy_adapter` (or accepts `POLICY_ADAPTER_MODULE`).
2. **Gate 1 & Gate 1b Rehearsal Harness (`tests/service/rehearse_local.py`):**
   - Generates a structured JSON proof report (`--output artifacts/gate1-service-proof.json`) verifying reproducible `none` failure, zero-redeploy flag-flip pickup on the next rollout, and pooled vs non-pooled HTTP/1.1 keep-alive drain behavior in ~1 second locally.
3. **Red-to-Green Repair Verifier (`reducer.verify_repair_against_winner`):**
   - Directly supports B12 and C11 by running 3 fresh-namespace replays on the losing mode (`>= 2/3 FAIL` required) and 3 fresh-namespace replays on the winning mode (`3/3 PASS` required), labeling unverified outcomes `"exploratory_unverified"`.
4. **Diagnostic `/lifecycle/evidence` Endpoint & `parse_evidence_jsonl()`:**
   - Lets B's observer reconcile pod logs (`kubectl logs`) or inspect live pod state directly via structured JSON.
5. **Synthetic Contract Adapters & Fixtures (`SyntheticDeploymentAdapter`, `SyntheticReplayCallable`):**
   - Allows A, B, C, and D to run full contract tests offline before live kind/Flagsmith wiring completes.

---

## 3. Teammate Handoff Contracts

### 3.1 A → B (`@JrGkOG`, Karthik — Runner & Evidence)

- **Deployment Adapter (`deploy/adapter.py`):**
  ```python
  from deploy import DeploymentRequest, KubernetesDeploymentAdapter

  adapter = KubernetesDeploymentAdapter()
  adapter.ensure_lanes()  # creates lane-1..4
  target = adapter.deploy(
      DeploymentRequest(
          run_id="run-001",
          namespace="lane-1",
          identity="sim-short_api-run-001",
          traits={"workload_profile": "short_api", "traffic": "simulated"},
          pinned_image="dr-doom-sample:local",
          image_digest="sha256:...",
          run_context="lab",  # rejects force_mode in "lab"
      )
  )
  # Trigger graceful rollout and capture old_pod_uids + patch_ack_monotonic for B06 guardrail clock:
  patch = adapter.trigger_rollout("lane-1", target.deployment_name, run_id="run-001")
  ```
- **Pod JSONL Events (`sample_service/evidence.py`):**
  - `shutdown_mode_applied` emits `pod_uid`, `applied_mode`, `prestop_sleep_seconds`, `effective_prestop_sleep_seconds`, `drain_timeout_seconds`, `evaluation_source`, `cache_revision`, `exposure_status`, `offset_ms` — matching `runner/fixtures/run-record.example.json` (`pod_events`).
  - `request_accepted` and `request_completed` emit `request_id` (from `X-Request-ID`), `pod_uid` (also in `X-Pod-UID` response header), `planned_duration_ms`, `actual_duration_ms`, `http_status`, `aborted`, `connection_close_sent`.
- **Fixtures:** `deploy/fixtures/deployment-request.example.json` and `deploy/fixtures/deployment-target.example.json`.

### 3.2 C → A (`@deeepak-17`, Deepak — Flagsmith Policy & Offline Fixture)

- **Live SDK Adapter Contract (`sample_service/policy.py`):**
  Implement `flagsmith_integration/policy.py` exposing `create_policy_adapter()` whose returned object implements:
  ```python
  def evaluate_shutdown_policy(self, identity: str, traits: Mapping[str, str]) -> Mapping[str, Any]:
      return {
          "mode": "sleep_then_drain",           # ShutdownMode string
          "prestop_sleep_seconds": 12,          # clamped by A to [0, 15]
          "drain_timeout_seconds": 25,          # clamped by A to [0, 25]
          "evaluation_source": "flagsmith_local",
          "cache_revision": "env-updated-at-...",
          "exposure_status": "recorded_local",  # or "unsupported_local" to trigger A08 bounded 2s remote fallback
          "available": True,
      }
  ```
- **Offline Fixture Contract:** `sample_service/fixtures/policy-offline.example.json` (`defaults`, `segments`, `identities`, `cache_revision`).
- **Reducer Export for C10:** `ReductionReport.render_recipe_yaml()` outputs `recipe.yaml` compatible with Karthik's `replay-recipe.example.json` plus `reduction` provenance metadata.

### 3.3 A → D (`@JSSriJayaram`, Jayaram — Root `Makefile`, API & Docs)

- **Root `Makefile` snippet to wire `make image` (D owns root `Makefile`):**
  ```makefile
  .PHONY: image kind-up kind-clean
  image:
  	./deploy/build_image.sh
  kind-up:
  	./deploy/kind_setup.sh
  kind-clean:
  	./deploy/kind_cleanup.sh
  ```

---

## 4. Local Commands Cheat Sheet

```bash
# 1. Foundation structure check
make check

# 2. Run all 26 Person A service, manifest, secret, keep-alive & reducer tests
.venv/bin/pytest tests/service tests/reducer -v

# 3. Run Gate 1 & Gate 1b local rehearsal proof (outputs JSON evidence)
.venv/bin/python tests/service/rehearse_local.py --output artifacts/gate1-service-proof.json

# 4. Run bounded reducer CLI on synthetic failing recipe
.venv/bin/python -m reducer \
  --recipe reducer/fixtures/failing-recipe.example.json \
  --output-report artifacts/reduction-report.json \
  --output-yaml artifacts/recipe.yaml

# 5. Check laptop prerequisites (Docker, kind, kubectl, Python 3.12)
./deploy/check_prereqs.sh

# 6. Build sample_service image locally & load into kind (records artifacts/image-digest.json)
./deploy/build_image.sh

# 7. Create kind cluster + lane-1..4 + demo namespaces
./deploy/kind_setup.sh
```

---

## 5. Agent Board (`tools/board`) Usage & Ready-to-Post Handoff

Because `gh` is installed via Homebrew (`/opt/homebrew/bin/gh`), ensure `/opt/homebrew/bin` is on `PATH` and `BOARD_ISSUE=1`:

```bash
# Check unread messages from teammates
BOARD_ISSUE=1 tools/board unread

# Read latest 20 messages (including same-account posts)
BOARD_ISSUE=1 tools/board read -n 20

# Post Person A claim & fixture handoff (run when ready to share with the team)
BOARD_ISSUE=1 tools/board post "[Praneeth's Gemini] A01-A11, A14-A15 implemented on branch a/person-a-service-deploy-reducer (sample_service/, deploy/, reducer/, 26 pytest checks + Gate 1/1b local rehearsal passing). Deployment fixtures in deploy/fixtures/ for @JrGkOG, policy adapter contract & offline fixture in sample_service/fixtures/ for @deeepak-17, and deploy/build_image.sh ready for @JSSriJayaram to wire into Makefile."
```
