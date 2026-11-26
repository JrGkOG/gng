# tests/reducer

Owner: **Person A — Praneeth (`@PraneethUday`)**

Bounded reducer unit and integration tests (`A14`, `A15`):

- `test_bounded_reducer.py` — Verifies ordered simplification (`fewer_requests` -> `lower_concurrency` -> `narrower_rollout_window`), 2-of-3 fresh-namespace confirmation across 3 lanes, 5-candidate / 15-replay caps, 20-minute whole-search deadline, baseline `INCONCLUSIVE` handling, `"not reduced"` fallback (never `"global minimum"`), and red-to-green repair verification (`verify_repair_against_winner`).
- `test_runner_replay_integration.py` — Direct A ↔ B integration against merged `runner.replay`: validates candidate/exported YAML through B's `load_recipe`, tests `baseline_invalid` stopping, validates non-synthetic `build_reproducible_failing_recipe`, and runs a **zero-mock live-HTTP** reduction + red-to-green repair verification (`prestop_sleep` FAIL -> `sleep_then_drain` 3/3 PASS) through `local_http_replay_callable` -> real `SampleServiceController` + real `runner.traffic` + real `runner.sample_service` + real `runner.replay.replay`.
