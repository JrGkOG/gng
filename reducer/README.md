# reducer

Owner: **Person A — Praneeth (`@PraneethUday`)** *(moved from B10/B11 to A14/A15 in Revision 2; `doom replay` CLI in Issue #25)*

Bounded failure-inducing workload reducer and `doom replay` CLI built against Person B's replay contract (`runner/replay.py`, `runner/offline_repair.py`, `runner/fixtures/replay-recipe.example.json`).

## `doom replay` CLI (`reducer/replay_cli.py`, Issue #25)

Reproduces a recorded (non-synthetic) YAML or JSON rollout failure recipe against an explicit local `kind` cluster using **no Flagsmith credentials**, verifies a proposed shutdown-mode repair (`--repair-mode`), and optionally runs bounded workload reduction (`--reduce`).

### Shared Dispatcher Contract (`#21` / `#22`)

`reducer.replay_cli` exposes `add_arguments(parser)` and `run_command(args) -> int` (matching `runner.rehearse_cli`) so the top-level `doom` CLI can register `doom replay` directly, and can also be run standalone as `python -m reducer.replay_cli`.

### Pre-flight Validation (Before Any Cluster Work)

Before creating any Kubernetes namespace or pod, `doom replay` rejects invalid or mismatched inputs with exit code `2`:
- `--context` is verified against a locally registered `kind` cluster via `runner.kind_service.local_kind_config` (`kind get clusters`, `kind get kubeconfig`, private `0o600` kubeconfig, HTTPS on loopback). Synthetic or remote kubeconfigs (even with a `kind-*` prefix) are rejected before any cluster call. If `--kubeconfig` is also passed explicitly, it is verified to point to the same HTTPS loopback endpoint.
- Recipe must parse as a YAML or JSON mapping and pass `runner.replay.load_recipe()` (`schema_version == 1`, `failure_predicate == "request_dropped"`, valid timings, HTTP/1.1 `client_settings`, and request bounds).
- `synthetic: true` recipes and all-zero synthetic digests are rejected.
- Local Docker image (`--image`) is inspected via `docker image inspect --format '{{.Id}}'` and must exactly match `recipe.image_digest`.
- `--repair-mode` accepts only the three real strategies (`prestop_sleep`, `sleep_then_drain`, `drain_then_exit`; demo-only `none` is excluded), must differ from `recipe.shutdown_mode`, and validates cleanly through `load_recipe()`.
- No Flagsmith credentials are read or injected; cleanup is strictly scoped to command-owned UID-guarded `reduce-*` namespaces. Output directory or file `OSError`s return a clean error message with exit code `2`.

### Process Exit Codes

| Exit code | Single / multi-attempt replay | Repair mode (`--repair-mode`) | Reduce-only (`--reduce`) | Pre-flight / input error |
|---|---|---|---|---|
| `0` | `PASS` (clean baseline, 0 drops) | `verified_repair` (3/3 original `FAIL` → 3/3 repair `PASS`) | Reduction completed (failure confirmed) | — |
| `1` | `FAIL` (`request_dropped` reproduced) | `repair_not_verified` | Original failure not reconfirmed | — |
| `2` | `INCONCLUSIVE` (broken baseline / missing evidence / runtime error) | `inconclusive` | `baseline_inconclusive` | Rejected before cluster work |

### Machine-Readable Artifacts (`--output-dir`)

Written atomically into `--output-dir`:
- `replay-report.json` — Versioned (`schema_version: 1`) report containing target metadata (`flagsmith_credentials_used: false`), full recipe summary + preserved provenance (`reduction`, `provenance` keys from exported YAML), verdict, exit code, and every attempt's namespace, duration, baseline evidence, and rollout evidence.
- When `--reduce` is enabled: `reduction-report.json` and `reduced-recipe.yaml` (re-validated via `load_recipe()`).

### Clean-Checkout & CI Usage (6-Request Reduced Recipe)

1. Build and load the pinned sample image into `kind` (records `artifacts/image-digest.json`):
   ```bash
   ./deploy/kind_setup.sh
   ./deploy/build_image.sh
   ```
2. Stamp the committed 6-request reduced recipe template ([reduced-failing-recipe.example.yaml](fixtures/reduced-failing-recipe.example.yaml)) with your freshly built image digest (preserving its `reduction` provenance):
   ```bash
   .venv/bin/python -m reducer \
     --stamp-recipe reducer/fixtures/reduced-failing-recipe.example.yaml \
     --digest-file artifacts/image-digest.json \
     --output-yaml artifacts/recipe-6req.yaml
   ```
   *(If you downloaded a packaged CI image `sample-image.tar.gz` alongside its recorded recipe, skip stamping — `doom replay` checks the digest directly.)*
3. Reproduce the failure once on `kind` (expects exit `1` / `FAIL`):
   ```bash
   .venv/bin/python -m doom replay artifacts/recipe-6req.yaml \
     --context kind-dr-doom \
     --image dr-doom-sample:local \
     --output-dir artifacts/replay-single
   ```
4. Verify the 3×3 repair comparison (`prestop_sleep` 3/3 `FAIL` → `sleep_then_drain` 3/3 `PASS`; expects exit `0` / `verified_repair`):
   ```bash
   .venv/bin/python -m doom replay artifacts/recipe-6req.yaml \
     --context kind-dr-doom \
     --image dr-doom-sample:local \
     --repair-mode sleep_then_drain \
     --output-dir artifacts/replay-repair
   ```

### Offline CI Integration Notes (`.github/workflows/runner-ci.yml`)

The `offline-kind` job already creates `kind-doom-ci`, runs `bash deploy/build_image.sh` (writing `artifacts/image-digest.json`), and uploads `artifacts/ci/`. A CI replay step runs right after `runner.ci.kind_smoke` with **no Flagsmith key**:
```bash
python -m reducer \
  --stamp-recipe reducer/fixtures/reduced-failing-recipe.example.yaml \
  --digest-file artifacts/image-digest.json \
  --output-yaml artifacts/ci/replay/recipe-6req.yaml

python -m doom replay artifacts/ci/replay/recipe-6req.yaml \
  --context "kind-${KIND_CLUSTER_NAME}" \
  --image "${IMAGE_NAME}" \
  --repair-mode sleep_then_drain \
  --output-dir artifacts/ci/replay
```
**GitHub check conclusion note:** Per C-owner CI handoff, exit `2` (`INCONCLUSIVE`) fails the workflow job directly (no `checks: write` or `neutral` conclusion) so inconclusive evidence can **never** read as a verified pass.

---

## Bounded Reducer Rules & Budgets (`A14`, `A15`)

1. **Strict simplification order:**
   - Stage 1: `fewer_requests` (mode-aware ranking: retains requests straddling `rollout_offset_ms + prestop_sleep_ms` for `prestop_sleep`, or `rollout_offset_ms` for other modes)
   - Stage 2: `lower_concurrency` (`client_settings.concurrency` only; `max_connections` and `max_keepalive_connections` are the frozen keep-alive policy (C1) and never change)
   - Stage 3: `narrower_rollout_window` (compressing schedule span around `rollout_offset_ms`)
2. **2-of-3 fresh-namespace confirmation:** A smaller candidate is kept **only** if it returns `FAIL` in at least **2 of 3** replays, each executed in a fresh unique namespace across `reduce-1`, `reduce-2`, `reduce-3`.
3. **Hard search caps:** Maximum **5 candidates** and **15 candidate replays** per reduction run.
4. **Whole-search deadline:** **20 minutes (`1200.0 s`)** including initial baseline/confirmation and candidate replays.
5. **Honest labeling:** Reports `"smallest failing case found within budget"` when reduced, or exports the original recipe labeled `"not reduced"` if no smaller candidate reconfirms. Never claims a global minimum (`is_global_minimum: False`).
6. **Only replayable candidates:** a candidate that B's `runner.replay.load_recipe` would reject (rollout not after the first request, rollout offset 0, client settings out of range) is skipped before any replay is spent, so it never shows up as a wasted INCONCLUSIVE. See `reducer.candidates.runner_replay_problem`.

## B's Replay Call & Built-in Bridges ([runner_bridge.py](runner_bridge.py))

`BoundedReducer(replay_fn)` calls `replay_fn(recipe_dict, namespace)` once per replay, each in a fresh namespace. The return value may be a dict, a `ReplayOutcome`, or B's `runner.replay.ReplayResult` object (`verdict`, `reason`, `baseline`, `rollout`); B's evidence dataclasses are stored as plain JSON in the report.

Built-in replay adapters via `--replay-adapter`:
- `synthetic` — Deterministic in-memory fixture (`SyntheticReplayCallable`) for quick unit/CLI smoke.
- `local-http` — Zero-mock localhost bridge (`local_http_replay_callable`): runs A's real `SampleServiceController` + B's real `runner.traffic`, `runner.sample_service.collect_service_evidence`, and `runner.replay.replay`.
- `kind` — Live `kind` cluster bridge (`kind_replay_callable`): runs B's real `runner.replay.replay`, `runner.kube_rollout.observe_rollout`, `runner.endpoints.EndpointObserver`, and `runner.sample_service.PodLogCapture` against A's pinned sample image in fresh UID-guarded `reduce-*` namespaces through the ClusterIP Service.
- `module:callable` — Any custom B replay wrapper.

## Existing Reducer Commands (Preserved)

```bash
# 1. Generate a reproducible 8-request non-synthetic failing recipe stamped with your built image digest
.venv/bin/python -m reducer \
  --generate-failing-recipe artifacts/failing-recipe.json \
  --digest-file artifacts/image-digest.json \
  --failing-mode prestop_sleep

# 2. Reduce + red-to-green repair verification against real SampleServiceController + B's runner.replay (no cluster)
.venv/bin/python -m reducer \
  --recipe reducer/fixtures/failing-recipe.example.json \
  --replay-adapter local-http --time-scale 0.05 \
  --verify-repair --winning-mode sleep_then_drain \
  --output-report artifacts/reduction-report.json \
  --output-yaml artifacts/recipe.yaml

# 3. Reduce + repair verification live on kind (Gate 3 / B12)
.venv/bin/python -m reducer \
  --recipe artifacts/failing-recipe.json \
  --replay-adapter kind --image dr-doom-sample:local \
  --verify-repair --winning-mode sleep_then_drain \
  --output-report artifacts/reduction-report-kind.json \
  --output-yaml artifacts/recipe-kind.yaml
```
