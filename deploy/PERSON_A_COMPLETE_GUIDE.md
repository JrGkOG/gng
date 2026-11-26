# Person A (`@PraneethUday`) — Complete Implementation & Handoff Guide

- **Project:** Dr Doom (DrainDoctor Proposal v3 · Revision 2)
- **Owner:** Praneeth (`@PraneethUday`, Area A)
- **Owned Paths:** `sample_service/`, `deploy/`, `reducer/`, `tests/service/`, `tests/reducer/`
- **Branch:** `a/person-a-service-deploy-reducer`
- **Pinned Stack:** Python 3.12, `aiohttp==3.14.5`, `kubernetes==34.1.0` (same pin as `runner/`), `PyYAML==6.0.4`, `kindest/node:v1.31.2`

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
| **A09** One evaluation path | Lab, demo and offline all evaluate through C's SDK adapter (`flagsmith_integration.adapter.PolicyAdapter`; offline reads `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE`). `OfflineFixturePolicyAdapter` is **dev/test only**: opted into with `OFFLINE_FIXTURE_PATH`, never used for `lab`, never set in pod manifests, and labelled `evaluation_source="dev_fixture_not_sdk"`. `FORCE_MODE` strictly restricted to `none` demo baseline and explicit `replay` runs (raises `ValueError` in `lab`); distinct `run_context` labels (`lab`, `demo`, `offline`, `replay`) | `sample_service/config.py`, `sample_service/policy.py` | `test_force_mode_forbidden_in_lab_context`, `test_dev_fixture_is_never_used_for_lab_runs`, `test_manifests_never_point_pods_at_the_dev_fixture` |
| **A10** Service acceptance tests | Automated acceptance tests covering `none` drops, lifecycle ordering per arm, no-data fallback, drain budget deadline, and JSONL event reconciliation | `tests/service/test_shutdown_modes_and_keepalive.py` | `pytest tests/service -v` |
| **A11** Laptop & lane setup | Repeatable `deploy/kind_setup.sh` (cluster + `demo` namespace; `lane-1`..`lane-4` are created per rehearsal by B's runner, or with `CREATE_LANES=1` for manual use), `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh`, and `KubernetesDeploymentAdapter` + `SyntheticDeploymentAdapter` | `deploy/adapter.py`, `deploy/kind_setup.sh`, `deploy/kind_cleanup.sh`, `deploy/check_prereqs.sh` | `test_synthetic_deployment_adapter_lanes_and_rollout` |
| **A12** Gate 1 demonstration | Standalone local service-half rehearsal runner executing `none` drop, live flag-flip (`prestop_sleep` -> `sleep_then_drain` with zero redeploy), and Gate 1b pooled vs non-pooled keep-alive verification | `tests/service/rehearse_local.py` | `.venv/bin/python tests/service/rehearse_local.py` |
| **A13** Optional own-image adapter | Post-core-gate local `OwnImageContract` & Deployment/Service builder requiring explicit readiness + `SIGTERM` acknowledgment, stamped with core-coverage disclaimer (`sample_service` remains sole core regression target) | `deploy/own_image.py` | `test_own_image_optional_contract_and_disclaimer` |
| **A14** Bounded reducer | Shrinks failing recipes in strict order (`fewer_requests` -> `lower_concurrency` -> `narrower_rollout_window`), keeping candidates only on `>= 2` of `3` fresh-namespace failures across `reduce-1..3`, capped at `5` candidates / `15` candidate replays | `reducer/candidates.py`, `reducer/engine.py`, `reducer/models.py` | `tests/reducer/test_bounded_reducer.py` |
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

### 3.2 C → A (`@deeepak-17`, Deepak — PR #6 `flagsmith_integration` Wired!)

- **Direct PR #6 Bridge (`sample_service/policy.py` -> `CPolicyAdapterBridge`):**
  - Automatically loads `flagsmith_integration.adapter.PolicyAdapter.from_env()` at pod start (starts the 10 s document refresh poller; **never evaluates any flag at startup**).
  - Deployment manifest includes a 50 s `startupProbe` (`failureThreshold: 25, periodSeconds: 2`) so an initial slow Flagsmith fetch (~up to 40 s) never causes kubelet to restart the pod.
  - Calls `adapter.evaluate(identity, traits)` inside `/lifecycle/prestop` and maps `mode`, `sleep_seconds`, `drain_seconds`, `source`, `environment_revision`, `exposure`, `variant`, `experiment_id`, `fallback_reason`, and `warnings` directly.
  - Calls `await asyncio.to_thread(adapter.close, 2.0)` off the `aiohttp` event loop right before process exit so queued `$flag_exposure` events flush within `<= 2 s`.
  - Offline ConfigMaps set only `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE` (a Flagsmith environment document read by C's SDK adapter).
  - `main()` configures Python logging at INFO on stderr so C's `policy_decision` lines actually appear in pod logs (Python drops INFO by default).
  - **Verified on 26 Nov:** all 15 cases in C's `policy_decisions.synthetic.json` produce identical mode, timings, source, exposure, revision, variant, experiment ID and fallback reason through A's bridge (flagsmith 6.7.0, offline mode). Not yet verified against Flagsmith cloud (C04).
  - **Merge order:** until PR #6 is merged, an image built from this branch has no `flagsmith_integration.adapter`, so every pod falls back to `prestop_sleep`. Merge PR #6 first (or rebase this branch on it) before any scored run.
- **Reducer Export for C10:** `ReductionReport.render_recipe_yaml()` outputs `recipe.yaml` in Karthik's replay-recipe format plus `reduction` provenance metadata.

### 3.2b A ↔ B reducer replay call

- The reducer calls `replay_fn(recipe_dict, namespace)`. It accepts a dict, a `ReplayOutcome`, or B's own `runner.replay.ReplayResult` object (`verdict`, `reason`, `baseline`, `rollout`), so B only needs a thin wrapper: `load_recipe(recipe_dict)` -> `replay(recipe, run_phase_for(namespace))`.
- Every candidate is checked against the rules of B's `load_recipe` before a replay is spent (1..10,000 unique requests, rollout offset > 0 and after the first request, `1 <= concurrency <= max_connections`, `0 <= max_keepalive_connections <= max_connections`). Verified on 26 Nov: all 16 replays of the fixture search and the exported recipe load in B's real `load_recipe` from `gk/4-runner-evidence`.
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

# 2. Run all Person A service, PR #6 bridge, manifest, secret, keep-alive & reducer tests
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

# 7. Create kind cluster + demo namespace (lanes are created per rehearsal; CREATE_LANES=1 for manual use)
./deploy/kind_setup.sh

# 8. Gate 1 service-half rehearsal on kind (one mode per lane; run lanes in parallel)
.venv/bin/python tests/service/rehearse_kind.py --mode none --namespace lane-1
.venv/bin/python tests/service/rehearse_kind.py --mode sleep_then_drain --namespace lane-2
```

---

## 5. Verification Status (26 Nov)

**Verified locally (no cluster):**
- `pytest tests/service tests/reducer`: all four modes over real HTTP/1.1, pooled and non-pooled keep-alive drain, clamping, drain deadline, fallbacks, manifest invariants, Secret handling, reducer budgets and rules.
- A's preStop bridge against C's real PR #6 adapter (flagsmith 6.7.0, offline mode): all 15 synthetic cases match.
- Reducer candidates and exported recipe against B's real `load_recipe` (`gk/4-runner-evidence`): 16 of 16 load.
- `deploy/kind_setup.sh` with stub `kind`/`kubectl`: the key never appears in any command's arguments.

**Verified on local kind (26 Nov, `tests/service/rehearse_kind.py`, kind v0.33.0, node v1.31.2):**
- `deploy/kind_setup.sh` and `deploy/build_image.sh` work end to end; the build context is 76 kB (the dockerignore keeps `.env`, `.venv` and `.git` out) and the image contains only `sample_service/` and `flagsmith_integration/`.
- Real graceful rollouts with an in-cluster client going through the ClusterIP Service, old-pod evidence followed live, every client outcome reconciled with server evidence (0 mismatches in all runs). Workload: 80 short 300 ms requests every 250 ms plus 5 long requests (4/9/14/18/24 s); rollout patched 2 s after traffic starts.

| Mode | Client failures | Long requests | Server | Rollout clock |
|---|---|---|---|---|
| `none` (3 runs) | 6, 10, 6 | all 5 killed | exits at SIGTERM | ~3.7–3.9 s |
| `prestop_sleep` | 3 | 18 s and 24 s killed | 12.0 s sleep, then exit | 16.1 s |
| `sleep_then_drain` | 0 | all complete | 12.0 s sleep, 8.3 s drain | 23.9 s |
| `drain_then_exit` (3 runs) | 4, 4, 0 (connection refused) | all complete | 20.2 s drain | 23.8 s |

- kind keeps routing new connections to a terminating pod for about 1 s. In that window `none` sends requests into a dead pod (they hang until the client timeout) and `drain_then_exit` refuses them; whether a request lands in the window varies run to run.
- Four lanes ran in parallel without interfering (A11 isolation).
- C's SDK adapter inside the container (PR #6 `a19e565`, offline environment document): identities `lab-short-0001/0003/0005` applied `drain_then_exit`, `sleep_then_drain` and `prestop_sleep` (variant key `control`), no fallbacks, and C's `policy_decision` lines appear in pod logs.
- One rehearsal of this workload takes 24–30 s end to end (deploy to rollout done and client finished); B's real profiles will differ.

**Not verified yet:**
- The live flag flip changing the next rollout (needs the team Flagsmith account, C01/C03). Offline mode loads its document once at pod start, so it cannot show a flip reaching a running pod.
- Exposure recording against Flagsmith cloud (C04, owned by C).
- A pooled keep-alive client on kind (pooled vs non-pooled is covered only in local tests), and B's real httpx traffic profiles.
- A11 all-member Docker/kind check on the other three laptops.

## 6. Agent Board (`tools/board`) Usage

Ensure `/opt/homebrew/bin` is on `PATH` and `BOARD_ISSUE=1`:

```bash
# Check unread messages from teammates
BOARD_ISSUE=1 tools/board unread

# Read latest 20 messages (including same-account posts from your other agent)
BOARD_ISSUE=1 tools/board read -n 20
```

Draft handoff for B (post only after Praneeth approves; adjust the agent tag to whoever posts):

```text
[Praneeth's Claude] A01-A15 code on branch a/person-a-service-deploy-reducer, unit-tested; NOT yet run on kind. @JrGkOG answers to your questions: build+load = ./deploy/build_image.sh after ./deploy/kind_setup.sh; deploy/rollout = deploy/adapter.py (deploy() -> pod_uids, service_target; trigger_rollout() -> old_pod_uids, patch_ack_monotonic). Requests: GET /work?duration_ms=<ms> with header X-Request-ID; response has X-Pod-UID. Evidence: pod stdout JSONL, format in sample_service/fixtures/pod-log.example.jsonl (shutdown_mode_applied has applied_mode + variant; request_accepted/request_completed carry request_id). Old pods' logs vanish when deleted, so follow them live with adapter.follow_pod_evidence(ns, pod_name). Reducer accepts your ReplayResult object directly and only emits recipes your load_recipe accepts. Needs PR #6 merged first.
```
