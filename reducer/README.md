# reducer

Owner: **Person A — Praneeth (`@PraneethUday`)** *(moved from B10/B11 to A14/A15 in Revision 2)*

Bounded failure-inducing workload reducer built against Person B's replay contract (`runner/fixtures/replay-recipe.example.json` and `replay-results.example.json`).

## Rules & Budgets (`A14`, `A15`)

1. **Strict simplification order:**
   - Stage 1: `fewer_requests` (retaining requests straddling `rollout_offset_ms`)
   - Stage 2: `lower_concurrency` (`client_settings.concurrency` only; `max_connections` and `max_keepalive_connections` are the frozen keep-alive policy (C1) and never change)
   - Stage 3: `narrower_rollout_window` (compressing schedule span around `rollout_offset_ms`)
2. **2-of-3 fresh-namespace confirmation:** A smaller candidate is kept **only** if it returns `FAIL` in at least **2 of 3** replays, each executed in a fresh unique namespace across `reduce-1`, `reduce-2`, `reduce-3`.
3. **Hard search caps:** Maximum **5 candidates** and **15 candidate replays** per reduction run.
4. **Whole-search deadline:** **20 minutes (`1200.0 s`)** including initial baseline/confirmation and candidate replays.
5. **Honest labeling:** Reports `"smallest failing case found within budget"` when reduced, or exports the original recipe labeled `"not reduced"` if no smaller candidate reconfirms. Never claims a global minimum (`is_global_minimum: False`).
6. **Only replayable candidates:** a candidate that B's `runner.replay.load_recipe` would reject (rollout not after the first request, rollout offset 0, client settings out of range) is skipped before any replay is spent, so it never shows up as a wasted INCONCLUSIVE. See `reducer.candidates.runner_replay_problem`.

## B's replay call

`BoundedReducer(replay_fn)` calls `replay_fn(recipe_dict, namespace)` once per replay, each in a fresh namespace. The return value may be a dict, a `ReplayOutcome`, or B's `runner.replay.ReplayResult` object (`verdict`, `reason`, `baseline`, `rollout`); B's evidence dataclasses are stored as plain JSON in the report. B supplies the wrapper that turns `(recipe_dict, namespace)` into `replay(load_recipe(recipe_dict), run_phase)`.

## Quick Run

```bash
.venv/bin/python -m reducer \
  --recipe reducer/fixtures/failing-recipe.example.json \
  --output-report artifacts/reduction-report.json \
  --output-yaml artifacts/recipe.yaml
```
