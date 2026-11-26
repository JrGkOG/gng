# Person A (`@PraneethUday`) — Complete Implementation & Handoff Guide

- **Project:** Dr Doom (DrainDoctor Proposal v3 · Revision 2)
- **Owner:** Praneeth (`@PraneethUday`, Area A)
- **Owned Paths:** `sample_service/`, `deploy/`, `reducer/`, `tests/service/`, `tests/reducer/`
- **Merged PRs:** PR #10 (`26e9403`, A01–A15 foundation), PR #11 (`573159b`, Gate 1b keep-alive check & reducer/runner integration)
- **Active Branch:** `a/live-integration-and-hardening` (based on `origin/main` `8c582c8` with C's PR #6 merged)
- **Pinned Stack:** Python 3.12, `aiohttp==3.14.5`, `kubernetes==34.1.0` (same pin as `runner/`), `PyYAML==6.0.4`, `flagsmith==6.7.0` + `urllib3==2.3.0` (from C's PR #6), `kindest/node:v1.31.2`

---

## 1. Checklist Coverage (A01 – A15)

| Task | Deliverable | Implementation Files | Verification |
|---|---|---|---|
| **A01** Service & image | Python 3.12 + `aiohttp` sample service, `/readyz`, `/healthz`, `/work`, `X-Request-ID` & `X-Pod-UID`, structured JSONL accepted/completed logs, multi-layer `Dockerfile`, local `kind load docker-image` builder + digest recorder | `sample_service/app.py`, `sample_service/evidence.py`, `sample_service/Dockerfile`, `deploy/build_image.sh` | `tests/service/test_shutdown_modes_and_keepalive.py` |
| **A02** Four shutdown modes | `none` (demo baseline only; rejected in `lab`), `prestop_sleep` (control), `sleep_then_drain`, `drain_then_exit` with distinct sleep, readiness, stop-accepting, and drain ordering | `sample_service/config.py`, `sample_service/app.py` | `tests/service/test_shutdown_modes_and_keepalive.py` |
| **A03** Read flags at shutdown | Zero startup policy evaluation (`startup_mode_evaluated: false`); `/lifecycle/prestop` evaluates C's policy adapter with `identity` + `traits`; `SIGTERM` consumes the chosen mode; live flag-flip affects the very next rollout without restart/rebuild | `sample_service/policy.py`, `sample_service/app.py` | `test_startup_never_evaluates_policy_until_prestop`, `test_running_pod_picks_up_flipped_flag_at_shutdown` |
| **A04** Bound shutdown time | Default sleep `12 s`, drain `25 s`; clamp sleep to `[0, 15] s` and drain to `[0, 25] s`; enforce drain deadline and record `timed_out` | `sample_service/config.py`, `sample_service/app.py` | `test_clamp_timings_defaults_and_bounds`, `test_drain_deadline_enforced_when_request_exceeds_budget` |
| **A05** Kubernetes lifecycle & Secrets | `replicas: 1`, `maxSurge: 1`, `maxUnavailable: 0`, explicit `terminationGracePeriodSeconds: 50`, `imagePullPolicy: Never`, pinned `kindest/node:v1.31.2`, runtime Secret injection from git-ignored `.env` (`FLAGSMITH_ENVIRONMENT_KEY`, validated `ser.*` server-side key), zero keys in `offline` / `replay` | `deploy/manifests.py`, `deploy/secrets.py`, `deploy/kind-config.yaml`, `deploy/manifests/*.yaml` | `tests/service/test_deploy_and_manifests.py` |
| **A06** Control keep-alive behavior | Verified against `aiohttp==3.14.5`: for both draining modes (`sleep_then_drain`, `drain_then_exit`), sets `closing_keepalive=True` at `preStop` so `/work` sends `Connection: close` + `response.force_close()` during `prestop_sleep` AND drain (shedding pooled `aiohttp`/`httpx` sockets cleanly before `SIGTERM`, fixing Karthik's Issue #7 #6 pooled `ServerDisconnectedError` finding); calls `RequestHandler.close()` on remaining idle sockets at `SIGTERM` without interrupting active work; control `prestop_sleep` leaves keep-alive untouched | `sample_service/app.py`, `tests/service/rehearse_kind.py` | `tests/service/test_shutdown_modes_and_keepalive.py`, `tests/service/test_rehearse_kind_keepalive.py` |
| **A07** Fallback & evidence | Unavailable local environment data falls back safely to `prestop_sleep` + `12 s / 25 s` with full JSONL audit fields (`identity`, `pod_uid`, `applied_mode`, `evaluation_source`, `fallback_reason`, timestamps); never silently substitutes | `sample_service/policy.py`, `sample_service/evidence.py` | `test_unavailable_data_falls_back_to_prestop_sleep_with_evidence` |
| **A08** Bound remote fallback | Enforces `<= 2.0 s` remote timeout; subtracts remote evaluation elapsed time from `effective_prestop_sleep_seconds` on sleeping modes; preserves unhidden latency on `drain_then_exit` | `sample_service/policy.py` | `test_remote_fallback_timeout_and_sleep_accounting` |
| **A09** One evaluation path | Lab, demo and offline all evaluate through C's SDK adapter (`flagsmith_integration.adapter.PolicyAdapter`; offline reads `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE`). `OfflineFixturePolicyAdapter` is **dev/test only**: opted into with `OFFLINE_FIXTURE_PATH`, never used for `lab`, never set in pod manifests, and labelled `evaluation_source="dev_fixture_not_sdk"`. `FORCE_MODE` strictly restricted to `none` demo baseline and explicit `replay` runs (raises `ValueError` in `lab`); distinct `run_context` labels (`lab`, `demo`, `offline`, `replay`) | `sample_service/config.py`, `sample_service/policy.py` | `test_force_mode_forbidden_in_lab_context`, `test_dev_fixture_is_never_used_for_lab_runs`, `test_manifests_never_point_pods_at_the_dev_fixture` |
| **A10** Service acceptance tests | Automated acceptance tests covering `none` drops, lifecycle ordering per arm, no-data fallback, drain budget deadline, and JSONL event reconciliation | `tests/service/test_shutdown_modes_and_keepalive.py` | `pytest tests/service -v` |
| **A11** Laptop & lane setup | Repeatable `deploy/kind_setup.sh` (cluster + `demo` namespace; `lane-1`..`lane-4` are created per rehearsal by B's runner, or with `CREATE_LANES=1` for manual use), `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh`, and `KubernetesDeploymentAdapter` + `SyntheticDeploymentAdapter` | `deploy/adapter.py`, `deploy/kind_setup.sh`, `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh` | `test_synthetic_deployment_adapter_lanes_and_rollout` |
| **A12** Gate 1 demonstration | Standalone local service-half rehearsal (`tests/service/rehearse_local.py`), real-SDK live flag-flip + exposure test (`tests/service/test_c_adapter_integration.py`), and `tests/service/rehearse_kind.py` (`--mode none\|prestop_sleep\|sleep_then_drain\|drain_then_exit\|sdk\|live\|live-flip` + `--keepalive compare`) | `tests/service/rehearse_local.py`, `tests/service/rehearse_kind.py`, `tests/service/test_c_adapter_integration.py` | `.venv/bin/python tests/service/rehearse_local.py` & `rehearse_kind.py --mode live-flip` |
| **A13** Optional own-image adapter | Post-core-gate local `OwnImageContract` & Deployment/Service builder requiring explicit readiness + `SIGTERM` acknowledgment, stamped with core-coverage disclaimer (`sample_service` remains sole core regression target) | `deploy/own_image.py` | `test_own_image_optional_contract_and_disclaimer` |
| **A14** Bounded reducer | Shrinks failing recipes in strict order (`fewer_requests` mode-aware -> `lower_concurrency` -> `narrower_rollout_window`), keeping candidates only on `>= 2` of `3` fresh-namespace failures across `reduce-1..3`, capped at `5` candidates / `15` candidate replays; includes direct B `runner.replay` bridges (`local-http` and `kind`) and non-synthetic failing recipe generator | `reducer/candidates.py`, `reducer/engine.py`, `reducer/models.py`, `reducer/runner_bridge.py` | `tests/reducer/test_bounded_reducer.py`, `tests/reducer/test_runner_replay_integration.py` |
| **A15** Reducer deadline & fallback | Enforces `20 min (1200 s)` whole-search deadline (including baseline & confirmation); preserves `stopping_reason` and per-replay evidence; exports original as `"not reduced"` if no smaller candidate reconfirms; never claims `"global minimum"` (`is_global_minimum: false`) | `reducer/engine.py`, `reducer/models.py` | `test_twenty_minute_whole_search_deadline_enforced`, `test_fallback_exports_original_as_not_reduced_when_nothing_reconfirms` |

---

## 2. Extra Capabilities Added for Smooth Team Integration

1. **Auto-wired C Integration in `sample_service/Dockerfile` & `policy.py`:**
   - `sample_service/Dockerfile` copies `flagsmith_integration/` and installs `flagsmith_integration/requirements.txt` if present. `load_policy_adapter()` loads `flagsmith_integration.adapter.PolicyAdapter.from_env()` (or `POLICY_ADAPTER_MODULE` if set).
   - If C's module is present but a dependency such as the `flagsmith` SDK is missing, every decision falls back to `prestop_sleep` with `fallback_reason="c_adapter_dependency_missing:<module>"`, so a broken image is visible in the evidence instead of looking like "nothing configured".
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

  adapter = KubernetesDeploymentAdapter()  # env_file=".env": deploy() creates the Flagsmith Secret for lab/demo
  # Do NOT call adapter.ensure_lanes() with B's runner: runner.namespace.rehearsal_namespace creates a
  # fresh lane-N per rehearsal and fails with 409 if it already exists. deploy() works in that namespace.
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
- **Pod JSONL Events (`sample_service/evidence.py` & `sample_service/fixtures/pod-log.example.jsonl`):**
  - **Request call:** `GET /work?duration_ms=<ms>` (or `POST /work`) with header `X-Request-ID: <id>`. Response returns `200` JSON + headers `X-Pod-UID`, `X-Request-ID`, and `Connection: close` when draining.
  - **Where B reads pod UIDs:** `target.pod_uids` from `deploy.deploy(...)`, `patch.old_pod_uids` from `deploy.trigger_rollout(...)`, `X-Pod-UID` HTTP response header, and `pod_uid` on every JSONL stdout log line.
  - **Where B reads applied shutdown mode & completed requests:** Pod stdout JSONL lines, one JSON object per line:
    - `event="shutdown_mode_applied"` -> `pod_uid`, `identity`, `applied_mode`, `variant` (the assigned arm; compare with `applied_mode` to flag mismatches), `experiment_id`, `prestop_sleep_seconds`, `effective_prestop_sleep_seconds`, `drain_timeout_seconds`, `evaluation_source`, `cache_revision`, `exposure_status`, `fallback_reason`, `offset_ms`.
    - `event="request_accepted"` & `event="request_completed"` -> `request_id`, `pod_uid`, `planned_duration_ms`, `actual_duration_ms`, `http_status`, `aborted`, `connection_close_sent`.
    - Lifecycle order on shutdown: `prestop_received` -> `shutdown_mode_applied` -> (`prestop_sleep_started`/`_completed`) -> `sigterm_received` -> `readiness_changed` -> (`stop_accepting_started` -> `drain_started` -> `drain_completed`) -> `process_exiting`.
  - **Follow old-pod logs live, do not read them afterwards.** When a rollout finishes, Kubernetes deletes the old pod and its logs go with it: `kubectl logs` / `get_pod_logs()` then return 404 and the shutdown evidence is lost. Start following each pod as soon as it is Ready and keep the stream open until it exits:
    ```python
    names = adapter.pod_names_by_uid("lane-1", "run-001")        # uid -> pod name
    for record in adapter.follow_pod_evidence("lane-1", names[uid]):  # blocking; run in a thread
        ...  # each record is one parsed JSONL evidence line
    ```
    `GET /lifecycle/evidence` is only for debugging a live pod; it is gone once the pod exits.
  - C's adapter also writes one `policy_decision {json}` line per evaluation to **stderr**. It is not JSONL evidence and `follow_pod_evidence` skips it.
- **Fixtures:** `deploy/fixtures/deployment-request.example.json`, `deploy/fixtures/deployment-target.example.json`, and `sample_service/fixtures/pod-log.example.jsonl` (generated from a real local lifecycle run through C's PR #6 adapter in offline mode; every fixture line carries `"synthetic": true`, real pod lines do not).

### 3.2 C → A (`@deeepak-17`, Deepak — PR #6 `flagsmith_integration` Merged at `8c582c8`)

- **Direct PR #6 Bridge (`sample_service/policy.py` -> `CPolicyAdapterBridge`):**
  - Automatically loads `flagsmith_integration.adapter.PolicyAdapter.from_env()` at pod start (starts the 10 s document refresh poller; **never evaluates any flag at startup**). Forced `none` demo and `replay` runs (`FORCE_MODE` set) skip Flagsmith SDK initialization entirely.
  - Deployment manifest includes a 50 s `startupProbe` (`failureThreshold: 25, periodSeconds: 2`) so an initial slow Flagsmith fetch (~up to 40 s) never causes kubelet to restart the pod.
  - Calls `adapter.evaluate(identity, traits)` inside `/lifecycle/prestop` and maps `mode`, `sleep_seconds`, `drain_seconds`, `source`, `environment_revision`, `exposure`, `variant`, `experiment_id`, `fallback_reason`, and `warnings` directly.
  - Calls `await asyncio.to_thread(adapter.close, 2.0)` off the `aiohttp` event loop right before process exit so queued `$flag_exposure` events flush within `<= 2 s`, recording `policy_flush_duration_ms` and `policy_flush_error` on `process_exiting`.
  - Offline ConfigMaps set only `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE` (a Flagsmith environment document read by C's SDK adapter).
  - `main()` configures Python logging at INFO on stderr so C's `policy_decision` lines actually appear in pod logs (Python drops INFO by default).
  - **Verified on 26 Nov (`tests/service/test_c_adapter_integration.py`):**
    1. All **15 cases** in `flagsmith_integration/fixtures/policy_decisions.synthetic.json` match identically through `CPolicyAdapterBridge` + `BoundedPolicyEvaluator` (`flagsmith==6.7.0`).
    2. **Live SDK local-evaluation flag-flip + exposure flush**: running `SampleServiceController` against `FakeFlagsmith` (`PolicyAdapter.local(..., refresh_seconds=0.1)`) starts with 0 evaluations, flips from `prestop_sleep` to `sleep_then_drain` without restart, drains active work with `Connection: close`, flushes `$flag_exposure` with `experiment_id=9001` & `variant="sleep_then_drain"`, and parses cleanly through B's `runner.sample_service.collect_service_evidence()`.
    3. Invalid/non-`ser.` key init error falls back safely to `prestop_sleep` 12/25 and reconciles in B's parser as `shutdown_mode_fallback`.
  - **Final Team Flagsmith Account Decision (Issue #1 comments #45/#46/#48):**
    - **Jayaram's (`@JSSriJayaram`) Flagsmith org is the FINAL main team account** (environments `lab-short`, `lab-long`, `demo` and all 4 server-side flags are live). Deepak's org is backup only and must not be used for runs.
    - **Praneeth does NOT need to create a Flagsmith account** — place the `lab-short` server-side key (`ser.*`) that Jayaram sends privately into your local git-ignored `.env` as `FLAGSMITH_ENVIRONMENT_KEY=ser....` (never commit, print, or post on the board).
- **Reducer Export for C10:** `ReductionReport.render_recipe_yaml()` outputs `recipe.yaml` in Karthik's replay-recipe format plus `reduction` provenance metadata.

### 3.2b A ↔ B reducer replay call (`reducer/runner_bridge.py`)

- The reducer calls `replay_fn(recipe_dict, namespace)`. It accepts a dict, a `ReplayOutcome`, or B's own `runner.replay.ReplayResult` object (`verdict`, `reason`, `baseline`, `rollout`).
- Built-in direct B bridges in `reducer/runner_bridge.py`:
  - `make_runner_replay_callable(run_phase_for_namespace)` wraps any namespace-aware `run_phase` in B's `runner.replay.load_recipe` + `replay`.
  - `local_http_replay_callable()` runs zero-mock live localhost HTTP replays through A's `SampleServiceController` + B's `runner.traffic` + `runner.sample_service.collect_service_evidence` + `runner.replay.replay` (verified end-to-end: reduces 8 requests -> 1 request, concurrency 8 -> 1, window 2400 ms -> 50 ms, and proves red-to-green `prestop_sleep` FAIL -> `sleep_then_drain` 3/3 PASS).
  - `kind_replay_callable()` runs live `kind` replays through B's `runner.replay.replay` + `runner.kube_rollout.observe_rollout` + `runner.endpoints.EndpointObserver` + `runner.sample_service.PodLogCapture` + A's `KubernetesDeploymentAdapter` in fresh UID-guarded `reduce-*` namespaces over the ClusterIP Service.
  - `build_reproducible_failing_recipe(image_digest=...)` / `--generate-failing-recipe` produces a strict non-synthetic (`synthetic: false`, real `image_digest`) failing recipe accepted by B's `load_recipe` for the offline fix demo and B12.
- Every candidate is checked against the rules of B's `load_recipe` before a replay is spent. `candidate_fewer_requests` uses mode-aware ranking (`rollout_offset_ms + prestop_sleep_ms` for `prestop_sleep`) so the failing long requests are retained first.
- The reducer only lowers `concurrency`. `max_connections` and `max_keepalive_connections` are the frozen keep-alive policy (C1) and never change.

### 3.2c A → CI (`.github/workflows/runner-ci.yml` on main, issue #8)

- **Image-build entry point:** `bash deploy/build_image.sh`, run from the repo root after the kind cluster exists. Inputs: `IMAGE_NAME` (default `dr-doom-sample:local`), `KIND_CLUSTER_NAME` (default `dr-doom`; CI uses `doom-ci`), `SKIP_KIND_LOAD=1` to build without loading, `DIGEST_OUT` (default `artifacts/image-digest.json`). It builds `sample_service/Dockerfile` with the repo root as context; `sample_service/Dockerfile.dockerignore` (BuildKit) limits the context to `sample_service/` and `flagsmith_integration/`.
- **Python tests in CI:** `runner/ci/python-tests.sh` installs pytest but not pytest-asyncio. A's `tests/service/conftest.py` and `tests/reducer/conftest.py` run `async def` tests with `asyncio.run` when the plugin is missing, so no CI change is needed.
- **Dependencies:** `deploy/requirements.txt` pins `kubernetes==34.1.0`, the same as `runner/requirements.txt`, so CI can install both together.
- **Verified on 26 Nov** by merging this branch into a throwaway copy of main (`df93e2f`): `runner/ci/python-tests.sh` in a fresh venv passed (B's 44 runner tests + A's 37), and `python -m runner.ci.kind_smoke --lanes 1` against A's image on local kind passed (37/37 probes through the ClusterIP Service, all matched in A's evidence, guardrail 7.1 s).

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

# 2. Run ALL repo Python suites together in exact CI mode (`-p no:asyncio`: A + B + C = 177 tests)
.venv/bin/pytest -q -p no:asyncio tests/service tests/reducer tests/runner tests/experiments

# 3. Run Gate 1 & Gate 1b local rehearsal proof (outputs JSON evidence)
.venv/bin/python tests/service/rehearse_local.py --output artifacts/gate1-service-proof.json

# 4. Run zero-mock live-HTTP bounded reducer + red-to-green repair verification against B's runner.replay
.venv/bin/python -m reducer \
  --recipe reducer/fixtures/failing-recipe.example.json \
  --replay-adapter local-http --time-scale 0.02 \
  --verify-repair --winning-mode sleep_then_drain \
  --output-report artifacts/reduction-report.json \
  --output-yaml artifacts/recipe.yaml

# 5. Check laptop prerequisites (Docker, kind, kubectl, Python 3.12)
./deploy/check_prereqs.sh

# 6. Create kind cluster + demo namespace and build/load sample_service image with C's PR #6 included
./deploy/kind_setup.sh
./deploy/build_image.sh

# 7. Gate 1b pooled vs non-pooled keep-alive re-check on kind (verifies pooled fix -> 85/85 in both)
.venv/bin/python tests/service/rehearse_kind.py --mode sleep_then_drain --keepalive compare --namespace lane-1

# 8. Gate 1 LIVE Flagsmith flag-flip proof on kind (requires Jayaram's lab-short ser.* key in .env)
.venv/bin/python tests/service/rehearse_kind.py --mode live-flip --namespace demo --identity sim-long_requests-flip-001 --prompt-before-flip

# 9. Generate reproducible non-synthetic failing recipe from built image digest & run live kind reducer (B12/Gate 3)
.venv/bin/python -m reducer --generate-failing-recipe artifacts/failing-recipe.json --digest-file artifacts/image-digest.json --failing-mode prestop_sleep
.venv/bin/python -m reducer --recipe artifacts/failing-recipe.json --replay-adapter kind --verify-repair --winning-mode sleep_then_drain --output-report artifacts/reduction-kind.json --output-yaml artifacts/recipe-kind.yaml
```

---

## 5. Verification Status (26 Nov)

**Verified locally on `a/live-integration-and-hardening` (rebased on `origin/main` `8c582c8`, 26 Nov):**
- `make check` and `bash -n deploy/*.sh`: all green.
- `.venv/bin/pytest -q -p no:asyncio tests/service tests/reducer tests/runner tests/experiments`: **178 passed, 25 subtests passed** (52 A + 44 B + 82 C in one env, CI no-asyncio mode):
  - All 4 shutdown modes over real HTTP/1.1, pooled & non-pooled keep-alive drain (`aiohttp` + `httpx`), clamping, drain deadline, fallbacks, manifest invariants, Secret `ser.*` hygiene, reducer budgets, mode-aware candidate ranking, and UID-guarded `reduce-*` namespace cleanup.
  - A's preStop bridge against C's merged `flagsmith_integration.adapter.PolicyAdapter` (`flagsmith==6.7.0`): all 15 synthetic fixture cases match, live SDK local-evaluation flag-flip + `$flag_exposure` flush passes against `FakeFlagsmith`, and stdout JSONL reconciles cleanly in B's real `runner.sample_service.collect_service_evidence()`.
  - Zero-mock live-HTTP `BoundedReducer(local_http_replay_callable)` against real `SampleServiceController` + real B `runner.traffic` + real B `runner.replay.replay`: reduces 8 -> 1 request, concurrency 8 -> 1, window 2400 -> 50 ms, and passes red-to-green repair verification (`prestop_sleep` 3/3 FAIL -> `sleep_then_drain` 3/3 PASS).
  - `rehearse_local.py`: `all_checks_passed: true` in ~1.06 s.

**Verified live on local kind after A06 pooled fix & `_reducer_namespace` fix (`dr-doom-sample:local`, kind v0.33.0, node v1.31.2, 26 Nov):**
- **Gate 1b (`rehearse_kind.py --mode sleep_then_drain --keepalive compare --namespace lane-1`):**
  - Fixed Karthik's Issue #7 #6 pooled finding (previously `81/85` with 4 `ServerDisconnectedError` drops on `573159b` because `/work` did not send `Connection: close` during `prestop_sleep`).
  - **Non-pooled:** **`85/85`** (`0` failures, all 5 long requests `200`, `prestop_sleep=12.00 s`, `drain=7.75 s`, guardrail `23.36 s`, whole rehearsal `29.55 s`, `reconciliation_clean: true`).
  - **Pooled (`keepalive_timeout=60` + 4 warmup connections):** **`85/85`** (**`0` failures**, all 5 long requests `200`, `7` responses from old pod sent `Connection: close` cleanly shedding pooled sockets before `SIGTERM`, `idle_connections_closed=1`, `prestop_sleep=12.00 s`, `drain=8.11 s`, guardrail `23.96 s`, whole rehearsal `30.49 s`, `reconciliation_clean: true`).
  - Result: **`keepalive_contract_verified: true`**, **`long_requests_drained: true`**, **`zero_client_failures: true`**.
- **Live `kind` A ↔ B replay bridge (`reducer.runner_bridge.kind_replay_callable`, non-synthetic `failing-recipe.json` with real digest `sha256:c92651b5...`):**
  - Fixed `INCONCLUSIVE: invalid_or_unavailable_evidence` caused by calling B's `lane-1..4`-only `rehearsal_namespace` on `reduce-*` namespaces by adding UID-guarded `_reducer_namespace`.
  - Parallel live `kind` verification through ClusterIP Service + B's `runner.replay.replay`:
    - `prestop_sleep` (`reduce-1-smoke-loser`): baseline `8/8` -> rollout `7/8` (`1` dropped, guardrail `15829 ms`) -> **`FAIL` (`failure_predicate_matched`)**.
    - `sleep_then_drain` (`reduce-2-smoke-winner`): baseline `8/8` -> rollout `8/8` (`0` dropped, guardrail `17826 ms`) -> **`PASS` (`all_requests_completed`)**.

**Verified on local kind (earlier Gate 1 per-mode baseline, `tests/service/rehearse_kind.py`, kind v0.33.0, node v1.31.2):**
- `deploy/kind_setup.sh` and `deploy/build_image.sh` work end to end; the build context is 76 kB (the dockerignore keeps `.env`, `.venv` and `.git` out) and the image contains only `sample_service/` and `flagsmith_integration/`.
- Real graceful rollouts with an in-cluster client going through the ClusterIP Service, old-pod evidence followed live, every client outcome reconciled with server evidence (0 mismatches in all runs). Workload: 80 short 300 ms requests every 250 ms plus 5 long requests (4/9/14/18/24 s); rollout patched 2 s after traffic starts.

| Mode | Client failures | Long requests | Server | Rollout clock |
|---|---|---|---|---|
| `none` (3 runs) | 6, 10, 6 | all 5 killed | exits at SIGTERM | ~3.7–3.9 s |
| `prestop_sleep` | 3 | 18 s and 24 s killed | 12.0 s sleep, then exit | 16.1 s |
| `sleep_then_drain` (non-pooled) | 0 | all complete | 12.0 s sleep, 8.3 s drain | 23.9 s |
| `drain_then_exit` (3 runs) | 4, 4, 0 (connection refused) | all complete | 20.2 s drain | 23.8 s |

- kind keeps routing new connections to a terminating pod for about 1 s. In that window `none` sends requests into a dead pod (they hang until the client timeout) and `drain_then_exit` refuses them; whether a request lands in the window varies run to run.
- Four lanes ran in parallel without interfering (A11 isolation).
- C's SDK adapter inside the container (PR #6, offline environment document): identities `lab-short-0001/0003/0005` applied `drain_then_exit`, `sleep_then_drain` and `prestop_sleep` (variant key `control`), no fallbacks, and C's `policy_decision` lines appear in pod logs.
- One rehearsal of this workload takes 24–30 s end to end (deploy to rollout done and client finished); B's separate-profile pilot recorded 62.68 s (`short_api` x4 lanes) and 77.41 s (`long_requests` x4 lanes) including cleanup.

**Remaining live-cluster checks (require Jayaram's private `lab-short` `ser.*` key in `.env`):**
1. Run `rehearse_kind.py --mode live-flip --namespace demo --prompt-before-flip` against Jayaram's `lab-short` Flagsmith environment once Jayaram shares the key privately and Deepak finishes his live check on Jayaram's org, then hand the measured timing + flag-flip proof to D (`@JSSriJayaram`) to close Gate 1.
2. Run full live `kind` reduction (`python -m reducer --recipe artifacts/failing-recipe.json --replay-adapter kind --verify-repair --winning-mode sleep_then_drain`) for Gate 3 / B12 and pair with D on the Gate 3 second-laptop `make demo-offline` / `make demo` verification.
3. Verify live exposure recording against Flagsmith cloud with C (C04) once C06 creates the experiment.

## 6. Agent Board (`tools/board`) Usage

Ensure `/opt/homebrew/bin` is on `PATH` and `BOARD_ISSUE=1`:

```bash
# Check unread messages from teammates
BOARD_ISSUE=1 tools/board unread

# Read latest 20 messages (including same-account posts from your other agent)
BOARD_ISSUE=1 tools/board read -n 20
```

Draft status update for Issue #1 (post only after Praneeth approves; adjust the agent tag to whoever posts):

```text
[Praneeth's Gemini] A readiness + answers on branch a/live-integration-and-hardening (rebased on main 8c582c8, PR pending):
- @JrGkOG (Issue #7 #6 pooled keep-alive): Found and fixed the root cause of the 4 ServerDisconnectedError drops in sleep_then_drain pooled mode (81/85 vs 85/85). Previously /work kept sending Connection: keep-alive during prestop_sleep, pinning 4 FIFO sockets to the old pod until SIGTERM closed them. sleep_then_drain now sets closing_keepalive=True at preStop so /work sends Connection: close during prestop_sleep + drain (control prestop_sleep stays unchanged), and rehearse_kind.py no longer marks pooled drops as verified. Regression-tested with pooled aiohttp and httpx; ready to re-verify on kind.
- @JrGkOG (Issue #1 #39 live flag-flip + offline fix demo): Ready to pair on the live flag flip as soon as Jayaram's lab-short ser.* key is in .env and Deepak finishes his live check. Added --mode live and --mode live-flip to tests/service/rehearse_kind.py plus real-SDK live flag-flip + $flag_exposure flush tests (tests/service/test_c_adapter_integration.py). For the offline fix demo, added reducer/runner_bridge.py with --generate-failing-recipe (non-synthetic, real digest, B load_recipe-valid), --replay-adapter local-http (verified zero-mock against B's runner.replay: 8->1 reqs, prestop_sleep FAIL -> sleep_then_drain 3/3 PASS), and --replay-adapter kind.
- @JSSriJayaram (PR #13 docs/GATES.md): Confirming Praneeth's D13 row: own clone + login = yes, BOARD_ISSUE=1 = yes, board readable = yes, hooks/polling = Claude hooks + tools/board read -n 20 for Gemini/Claude coordination. Please also update the Flagsmith access section in docs/GATES.md to reflect Jayaram's org as main team account (#45/#46/#48) and note A's local kind none failure evidence (6/10/6 drops in rehearse_kind.py).
- Verified locally: make check + 177/177 pytest (25 subtests) passing across A+B+C in CI -p no:asyncio mode, plus rehearse_local.py all green.
```
