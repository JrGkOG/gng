# tests/reducer

Owner: **Person A — Praneeth (`@PraneethUday`)**

Bounded reducer unit and integration tests (`A14`, `A15`):

- `test_bounded_reducer.py` — Verifies ordered simplification (`fewer_requests` -> `lower_concurrency` -> `narrower_rollout_window`), 2-of-3 fresh-namespace confirmation across 3 lanes, 5-candidate / 15-replay caps, 20-minute whole-search deadline, baseline `INCONCLUSIVE` handling, `"not reduced"` fallback (never `"global minimum"`), and red-to-green repair verification (`verify_repair_against_winner`).
- Compatibility with B's real replay call: B's `ReplayResult` object is read directly, every replayed candidate passes B's `load_recipe` rules, and the keep-alive pool settings never change.
