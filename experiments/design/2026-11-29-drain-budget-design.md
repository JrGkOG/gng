# Drain budget experiment (#53)

A second, separate campaign: does a 10 s drain budget shorten the handoff without losing too much long-request reliability compared with 25 s?

## Frozen design (`experiments/budget.py`, protocol `c07-drain-budget-v1`)

| Setting | Value |
|---|---|
| Environment / profile | `lab-long` / `long_requests` (20 requests, 1 s apart, client 20/20/0/45 s) |
| Held fixed | `shutdown_mode = drain_then_exit`, no experiment on it; image, rollout settings and workload are the same in both arms |
| Varies | `shutdown_drain_seconds`: control 25, one variant 10, 50/50 per identity, one active Flagsmith experiment |
| Identities | fresh seeds from 3001–3300 (scored) and 3901–3910 (pilot); they never overlap c06 (1001–1300, 2001–2300) or the c06 pilots (43–46) |
| Scored seeds | only those whose plan exercises the budgets (`scored_seeds()`, 216 of 300), taken in order. The choice uses the plan alone, before any run |
| Primary metric | `zero_dropped_requests`; `handoff_within_60_seconds` (#52) and the measured handoff time are shown next to it |

A seed exercises the budgets when a request is **in flight at drain start with more than 10 s and at most 25 s left**: the 10 s budget can cut it and the 25 s budget lets it finish. Total duration isn't enough (a 15 s request that has run for 8 s has 7 s left, and neither budget touches it). Drain start defaults to the planned rollout offset, which is the earliest it can be; the live kind acceptance run must confirm it against the SIGTERM time each pod logs.

## Per-run evidence

Each terminating pod logs the budget it applied on its `shutdown_mode_applied` line (`drain_timeout_seconds`, A07). A run is excluded, and counted under its reason, when:

- a pod logged nothing (`budget_evidence_missing`) or no old pod was seen (`old_pods_not_observed`);
- a pod used the fallback policy (`applied_policy_fallback`);
- a pod applied a mode other than `drain_then_exit` (`mode_mismatch`);
- the applied budget differs from the assigned one (`budget_mismatch`).

## Decision rule (recorded before scoring)

`BudgetRules` must hold the maximum acceptable reliability loss, the minimum handoff improvement, the floor per arm and the stop time before any scored run. Without them, `analyse` returns `inconclusive / rules_not_recorded`.

- Report the reliability difference (10 s minus 25 s) with a 95% Newcombe hybrid score interval built from Wilson intervals, and the median handoff time per arm. Unlike the normal approximation, it doesn't collapse to [0, 0] when every run succeeds: with 50 successes in each arm it can't rule out a 5-point loss, so the result is `keep_25s`.
- Below the floor in either arm: `inconclusive`.
- A counted run without a measured handoff: `inconclusive / handoff_missing`.
- Lower end of the interval below `-max_reliability_loss`: `keep_25s / loss_may_exceed_limit`.
- Median handoff for 10 s not at least `min_handoff_improvement_ms` faster than for 25 s (including a slower 10 s): `keep_25s / handoff_not_improved`.
- Otherwise: `promote_10s / faster_within_loss_limit`. The point of 10 s is a faster handoff, so reliability alone never promotes it.
- Native Flagsmith results stay `unverified` until they are checked in the dashboard.

## Still open (needs the live lab, after #38)

1. Team decision on `BudgetRules` (proposal: 5-point maximum loss, at least 5 s faster median handoff, 50 per arm, stop time agreed on the board). Note that 50 all-successful runs per arm can't rule out a 5-point loss; about 120 per arm can.
2. Configure the `shutdown_drain_seconds` experiment in `lab-long` and check it with `check_budget_environment`.
3. One pilot identity from 3901+ showing native exposure and an eligible `zero_dropped_requests` event, kept out of the scored results.
4. Wire `applied_budgets` into the runner's log collection (`runner/sample_service.py` currently keeps the mode but drops `drain_timeout_seconds`), then run both budgets once on kind to confirm each pod applies its assigned value, and that a request in flight at the logged SIGTERM time has more than 10 s and at most 25 s left.
