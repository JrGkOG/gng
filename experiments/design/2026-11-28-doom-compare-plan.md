# `doom compare` (#24) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `doom compare run|report` command that runs the frozen C06 scored comparison on local kind and writes evidence that C07–C09 can analyse.

**Architecture:** Thin C-owned modules in `experiments/` compose B's `run_scored_batch`, C02's `PolicyAdapter` (through B's `LabPolicy`), C05's `ConversionPublisher` and A's lab `DeploymentRequest`. All state lives in a campaign directory, so a campaign can be resumed and reported without a cluster.

**Tech Stack:** Python 3.12, httpx, pytest 9.2.0 (async tests via `asyncio.run`), kubernetes client (CLI wiring only).

**Spec:** `experiments/design/2026-11-28-doom-compare-design.md`; the values come from `experiments/PROTOCOL.md` §2–§4.

## Global Constraints

- Protocol IDs: exactly `c06-v1` and `c06-v1-fallback`. The fallback allows `short_api` only.
- short_api: 80 requests, interval 250 ms, `ClientSettings(80, 80, 0, 45000)`, seeds 1001–1300, environment `lab-short`.
- long_requests: 20 requests, interval 1000 ms, `ClientSettings(20, 20, 0, 45000)`, seeds 2001–2300, environment `lab-long`.
- Rollout window (1750, 2250) ms. Up to 4 lanes. Arms: `prestop_sleep` (control), `sleep_then_drain`, `drain_then_exit`. Sleep 12, drain 25.
- Floor 50 valid runs per arm. The guardrail is "over 60 s" when guardrail_complete − patch_ack > 60 000 ms.
- Never print, log or write a Flagsmith key. No `force_mode` in lab runs. The event is `zero_dropped_requests`.
- Every test command: `.venv/bin/python -m pytest -q -p no:cacheprovider -W error tests/experiments`.

## Review Focus

- A campaign is resumed with a different protocol, environment or profile → refuse with exit 2 (test in Task 2).
- Seeds are exhausted: more runs requested than remain → refuse before launching anything (Task 1).
- The key resolves to the wrong environment (for example "Development") → refuse and name the environment, without the key (Task 3).
- Results exist for runs that never reached the ledger (lane error before `start_run`) → the report counts them as errored, not as missing ledger rows (Task 4).
- The gate turns off mid-batch → canceled runs are reported as canceled, keep their seeds and never publish (Task 5).

---

### Task 1: Frozen protocol values and seed allocation

**Files:**
- Create: `experiments/compare_protocol.py`, `experiments/__init__.py` (empty, if missing)
- Test: `tests/experiments/test_compare_protocol.py`

**Interfaces:**
- Produces:
  - `PROTOCOLS: frozenset[str]`;
  - `ARMS: tuple[str, ...]`, `CONTROL = "prestop_sleep"`, `FLOOR = 50`;
  - `@dataclass(frozen=True) FrozenProfile(profile: TrafficProfile, environment: str, request_count: int, interval_ms: int, client: ClientSettings, seeds: range)`;
  - `frozen_profile(protocol: str, profile: TrafficProfile) -> FrozenProfile`, which raises `ValueError` for an unknown protocol or for long_requests under the fallback;
  - `allocate_seeds(frozen: FrozenProfile, used: Iterable[int], count: int) -> tuple[int, ...]`;
  - `plan_runs(frozen: FrozenProfile, seeds: Sequence[int]) -> tuple[tuple[WorkloadPlan, ClientSettings], ...]`.

- [ ] **Step 1: Write failing tests**
  - `test_short_api_values_match_protocol`: environment `lab-short`, 80, 250, `ClientSettings(80,80,0,45000)`, `seeds == range(1001, 1301)`.
  - `test_long_requests_values_match_protocol`: `lab-long`, 20, 1000, `(20,20,0,45000)`, `range(2001, 2301)`.
  - `test_fallback_rejects_long_requests`: `pytest.raises(ValueError)`.
  - `test_allocate_takes_next_unused_in_order`: used `{1001, 1003}`, count 3 → `(1002, 1004, 1005)`.
  - `test_allocate_refuses_when_exhausted`: used = all but 2, count 3 → `ValueError` whose message contains "seeds".
  - `test_plan_runs_uses_seed_and_window`: every plan has `seed` equal to its input seed, `len(requests) == 80`, and `1750 <= rollout_offset_ms <= 2250`.
- [ ] **Step 2:** Run → FAIL (ModuleNotFoundError).
- [ ] **Step 3:** Implement. `plan_runs` calls `runner.workload.plan_workload(profile, seed=, request_count=, request_interval_ms=, rollout_window_ms=(1750, 2250))`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(experiments): frozen C06 compare values and seed allocation (#24)`.

### Task 2: Campaign directory store

**Files:**
- Create: `experiments/compare_store.py`
- Test: `tests/experiments/test_compare_store.py`

**Interfaces:**
- Consumes: Task 1 `FrozenProfile`.
- Produces:
  - `@dataclass(frozen=True) Campaign(protocol: str, environment: str, profile: str, image: str, image_digest: str)`;
  - `open_campaign(root: Path, campaign: Campaign) -> Campaign`, which creates `campaign.json` on first use and raises `ValueError("campaign mismatch: <field>")` if any field differs on resume;
  - `read_campaign(root) -> Campaign`;
  - `write_batch(root, protocol_id: str, runs: Sequence[tuple[str, int]]) -> Path`, which writes `batches/<0001>.json` with `{"protocol": ..., "runs": [{"run_id", "seed"}]}` and refuses to overwrite;
  - `used_seeds(root) -> frozenset[int]`;
  - `append_result(root, row: Mapping[str, object]) -> None` (JSONL, fsync);
  - `read_results(root) -> tuple[dict, ...]`;
  - paths `ledger_path(root)` and `outbox_path(root)`.

- [ ] **Step 1: Write failing tests**
  - `test_resume_with_same_campaign_ok`.
  - `test_resume_with_other_environment_refused`: the message contains "environment".
  - `test_used_seeds_spans_all_batches`: two batches → union.
  - `test_write_batch_never_overwrites`: sequential names `0001.json` and `0002.json`.
  - `test_results_round_trip_and_survive_partial_last_line`: a truncated trailing line is ignored and earlier rows stay intact.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. Write files atomically: write `*.tmp`, then `os.replace`. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(experiments): compare campaign store (#24)`.

### Task 3: Preflight checks

**Files:**
- Create: `experiments/compare_preflight.py`
- Test: `tests/experiments/test_compare_preflight.py` (uses `flagsmith_integration/fixtures/environment.lab-short.synthetic.json` as a base and edits copies)

**Interfaces:**
- Consumes: Task 1 `FrozenProfile`, `ARMS`.
- Produces:
  - `check_environment_document(doc: Mapping, frozen: FrozenProfile) -> tuple[str, ...]`, which returns problems; empty means OK;
  - `fetch_environment_document(key: str, *, api_url: str = "https://edge.api.flagsmith.com/api/v1/", transport: httpx.BaseTransport | None = None) -> dict`, which raises `ValueError` with the HTTP status only (never the key);
  - `check_gate(gate: RehearsalGate-like with .enabled/.reason) -> tuple[str, ...]`.

- [ ] **Step 1: Write failing tests**
  - `test_synthetic_lab_short_passes`: after setting `name` to `"lab-short"` → `()`.
  - `test_wrong_environment_named`: name `"Development"` → a problem containing `"Development"` and `"lab-short"`.
  - `test_mode_values_must_be_exactly_three_arms`: drop `drain_then_exit` → a problem.
  - `test_sleep_and_drain_must_be_12_and_25`: drain 30 → a problem containing "shutdown_drain_seconds".
  - `test_gate_off_is_a_problem`.
  - `test_fetch_error_never_contains_key`: `httpx.MockTransport` returns 401. Assert the key string is not in `str(error)`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. The `X-Environment-Key` header goes to `environment-document/`. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(experiments): compare preflight checks (#24)`.

### Task 4: Comparison report

**Files:**
- Create: `experiments/compare_report.py`
- Test: `tests/experiments/test_compare_report.py` (build a real `EvidenceLedger` in `tmp_path` and add timings through `start_run`/`finish_run`, or write the `results.jsonl` and outbox fixtures directly)

**Interfaces:**
- Consumes: Task 2 store readers, `runner.ledger.EvidenceLedger.read_run`, `flagsmith_integration.conversions._reconcile_outbox` (through `ConversionPublisher.reconcile` semantics; import the module function), Task 1 `ARMS`, `FLOOR`.
- Produces: `build_comparison(root: Path) -> dict` and `write_comparison(root) -> Path` (`comparison.json`, 0644). Keys:
  - `protocol`, `environment`, `profile`, `generated_at`;
  - `arms: {mode: {assigned, valid, conversions, over_60s, over_60s_rate}}`;
  - `exclusions: {reason: n}`, `errored`, `canceled`;
  - `receipts: {delivered, pending, rejected}`;
  - `native: {"status": "checked manually in the dashboard"}`;
  - `labels: {"guardrail": "our own analysis (B ledger)"}`;
  - `verdict: "ready_for_analysis" | "inconclusive"`, `reasons: [...]`.

- [ ] **Step 1: Write failing tests**
  - `test_counts_per_arm_and_exclusions`: 3 rows, of which one is eligible+converted under `sleep_then_drain`, one is eligible not converted under control, and one is `mode_mismatch` → counts match, `exclusions == {"mode_mismatch": 1}`.
  - `test_under_floor_is_inconclusive`: reasons contain `"prestop_sleep below floor 50"`.
  - `test_pending_receipt_is_inconclusive`.
  - `test_errored_lane_row_without_ledger_counts_as_errored`.
  - `test_over_60s_from_ledger_timing`: guardrail − patch = 60 001 → counted. 60 000 → not counted.
  - `test_never_reports_a_winner`: no key named `winner` or `selected_mode`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(experiments): compare report (#24)`.

### Task 5: Orchestration and CLI

**Files:**
- Create: `experiments/compare_cli.py`
- Test: `tests/experiments/test_compare_cli.py`

**Interfaces:**
- Consumes: Tasks 1–4; `runner.scored_run.build_frozen_batch`, `run_scored_batch`, `SampleTarget`; `runner.lab_policy.LabPolicy`; `ConversionPublisher`.
- Produces:
  - `async run_campaign(root: Path, frozen: FrozenProfile, protocol: str, runs: int, *, assign, enabled, publish, prepare, lanes: int = 4, client_factory=open_client) -> int`. It allocates seeds, writes the batch **before** launch, runs `run_scored_batch`, appends one result row per `LaneResult` and returns the shared exit code: 0 when all are completed, 1 when any lane errored or was canceled.
  - `add_arguments(parser)`, `run_command(args) -> int`. The subcommands are `run` and `report`, with flags as in the spec. `run_command` maps `ValueError`/`OSError` to exit 2, with the message on stderr.
  - `_kube_prepare(...)`: an async context manager that does the kube wiring. It deploys `DeploymentRequest(run_context="lab", inject_flagsmith_secret=True, force_mode=None, identity=identity.identifier, traits=identity.traits, ...)` inside `rehearsal_namespace`, then `service_via_relay` + `bind_sample_target`, following `runner/rehearse_cli.py::_run`. It is not unit-tested; it is covered by the live run.

- [ ] **Step 1: Write failing tests** (fakes: `prepare` yields a `SampleTarget` whose rollout and collect return canned evidence where every request completed, and whose applied mode equals the assigned arm; `client_factory` returns `httpx.AsyncClient(transport=MockTransport(200))`)
  - `test_batch_written_before_first_assign`: the fake `assign` asserts that `batches/0001.json` exists.
  - `test_converted_run_publishes_once_and_records_result`.
  - `test_mode_mismatch_never_publishes`: the fake applied mode differs → the publisher is not called and the row reason is `mode_mismatch`.
  - `test_fallback_assignment_never_publishes`: `LabPolicy` over a fake decision with `source="fallback"` → the row has an error and no publish.
  - `test_gate_off_midway_cancels_rest_keeps_seeds`: `enabled` turns False after the first run → the later rows are `canceled`, and `used_seeds` still includes their seeds.
  - `test_dispatcher_exposes_compare`: `doom.cli.build_parser()` parses `compare report --campaign x` without `_missing`.
  - `test_report_subcommand_writes_comparison_json`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS. Also run `make check` → passes.
- [ ] **Step 5:** Commit `feat(experiments): doom compare run/report (#24)`.

### Task 6: Docs

**Files:** Modify `experiments/README.md` (usage, campaign files, exit codes, the fact that Experiment and Metric are checked manually, and that the live run needs the lab-short key in `.env`).

- [ ] Commit `docs(experiments): doom compare usage (#24)`.
