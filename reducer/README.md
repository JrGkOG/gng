# reducer

Owner: **Person A — Praneeth (`@PraneethUday`)** *(moved from B10/B11 to A14/A15 in Revision 2)*

Bounded failure-inducing workload reducer built against Person B's replay contract (`runner/fixtures/replay-recipe.example.json` and `replay-results.example.json`).

## Rules & Budgets (`A14`, `A15`)

1. **Strict simplification order:**
   - Stage 1: `fewer_requests` (retaining requests straddling `rollout_offset_ms`)
   - Stage 2: `lower_concurrency` (`client_settings.concurrency` & `max_connections`)
   - Stage 3: `narrower_rollout_window` (compressing schedule span around `rollout_offset_ms`)
2. **2-of-3 fresh-namespace confirmation:** A smaller candidate is kept **only** if it returns `FAIL` in at least **2 of 3** replays, each executed in a fresh unique namespace across `reduce-1`, `reduce-2`, `reduce-3`.
3. **Hard search caps:** Maximum **5 candidates** and **15 candidate replays** per reduction run.
4. **Whole-search deadline:** **20 minutes (`1200.0 s`)** including initial baseline/confirmation and candidate replays.
5. **Honest labeling:** Reports `"smallest failing case found within budget"` when reduced, or exports the original recipe labeled `"not reduced"` if no smaller candidate reconfirms. Never claims a global minimum (`is_global_minimum: False`).

## Quick Run

```bash
.venv/bin/python -m reducer \
  --recipe reducer/fixtures/failing-recipe.example.json \
  --output-report artifacts/reduction-report.json \
  --output-yaml artifacts/recipe.yaml
```
