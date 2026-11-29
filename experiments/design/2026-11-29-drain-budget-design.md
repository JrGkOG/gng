# Drain budget experiment (#53)

A second, separate campaign: does a 10 s drain budget shorten the handoff without losing too much long-request reliability compared with 25 s?

## Frozen design (`experiments/budget.py`, protocol `c07-drain-budget-v1`)

| Setting | Value |
|---|---|
| Environment / profile | `lab-long` / `long_requests` (20 requests, 1 s apart, client 20/20/0/45 s) |
| Held fixed | `shutdown_mode = drain_then_exit`, no experiment on it; image, rollout settings and workload are the same in both arms |
| Varies | `shutdown_drain_seconds`: control 25, one variant 10, 50/50 per identity, one active Flagsmith experiment |
| Identities | fresh seeds 3001–3300 (scored) and 3901–3910 (pilot); they never overlap c06 (1001–1300, 2001–2300) or the c06 pilots (43–46) |
| Primary metric | `zero_dropped_requests`; `handoff_within_60_seconds` (#52) and the measured handoff time are shown next to it |

The long workload covers the range under test: every one of the first 20 scored seeds has at least one request between 10 s and 25 s, so a 10 s drain can cut a request that a 25 s drain lets finish.

## Per-run evidence

Each terminating pod logs the budget it applied on its `shutdown_mode_applied` line (`drain_timeout_seconds`, A07). A run is excluded, and counted under its reason, when:

- a pod logged nothing (`budget_evidence_missing`) or no old pod was seen (`old_pods_not_observed`);
- a pod used the fallback policy (`applied_policy_fallback`);
- a pod applied a mode other than `drain_then_exit` (`mode_mismatch`);
- the applied budget differs from the assigned one (`budget_mismatch`).

## Decision rule (recorded before scoring)

`BudgetRules` must hold the maximum acceptable reliability loss, the floor per arm and the stop time before any scored run. Without them, `analyse` returns `inconclusive / rules_not_recorded`.

- Report the reliability difference (10 s minus 25 s) with a 95% normal-approximation interval, and the median handoff time per arm.
- Below the floor in either arm: `inconclusive`.
- The whole interval at or above `-max_reliability_loss`: `promote_10s`.
- Otherwise: `keep_25s`.
- Native Flagsmith results stay `unverified` until they are checked in the dashboard.

## Still open (needs the live lab, after #38)

1. Team decision on `BudgetRules` (proposal: 5-point maximum loss, 50 per arm, stop time agreed on the board).
2. Configure the `shutdown_drain_seconds` experiment in `lab-long` and check it with `check_budget_environment`.
3. One pilot identity from 3901+ showing native exposure and an eligible `zero_dropped_requests` event, kept out of the scored results.
4. Wire `applied_budgets` into the runner's log collection (`runner/sample_service.py` currently keeps the mode but drops `drain_timeout_seconds`), then run both budgets once on kind to confirm each pod applies its assigned value.
