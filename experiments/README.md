# experiments

Owner: C.

The frozen experiment protocol (`PROTOCOL.md`, `c06-v1`) and `doom compare` (#24), the scored
Flagsmith comparison. Analysis, the decision rule and demo overrides (C07–C09) come next. Ledger
analysis is labelled separately from Flagsmith's native results.

## `doom compare`

```bash
# Run 10 scored rehearsals into a campaign (repeat to add more; seeds continue where they stopped)
python -m doom compare run --context kind-dr-doom --environment lab-short --profile short_api \
  --protocol c06-v1-fallback --image dr-doom-sample:local --campaign artifacts/compare/lab-short --runs 10

# Summarise at any time (no cluster or key needed)
python -m doom compare report --campaign artifacts/compare/lab-short [--json]
```

Flagsmith assigns every arm. The command never chooses or forces a mode. Before any rollout it refuses
(exit 2) unless:
- the context is a registered local kind cluster;
- the server key (environment or git-ignored `.env`) belongs to the named environment, `lab-short` for
  short_api or `lab-long` for long_requests. With `c06-v1-fallback` and `short_api`,
  `--environment Development` selects the explicit demo binding and requires a Development key;
- `shutdown_mode` has an active experiment with control `prestop_sleep` and variants
  `sleep_then_drain` / `drain_then_exit` at equal-thirds allocation;
- sleep is 12 and drain is 25;
- `rehearsals_enabled` is on and fresh.

The gate is checked again before every rollout. If it turns off, the remaining runs are canceled. A gate-off,
fallback or assigned/applied-mismatch run never sends `zero_dropped_requests`.

Campaign directory:

| File | Content |
|---|---|
| `campaign.json` | protocol, environment, profile, image and digest (a resume must match) |
| `batches/NNNN.json` | run IDs and seeds, written before launch; seeds are never reused |
| `results.jsonl` | per run: status, assigned arm, eligibility, conversion, exclusion reason |
| `ledger.sqlite` | B's evidence ledger: requests, pod events, rollout timings, receipts |
| `conversions.outbox.jsonl` | C05 durable delivery log |
| `comparison.json` | `report` output: per-arm counts, exclusions, receipts, over-60 s guardrail (our own analysis) and `ready_for_analysis` or `inconclusive` with reasons |

Per-arm assignment totals include recorded assignments from errored or canceled runs. Only completed,
eligible runs enter the outcome totals. `unassigned` counts result rows without an observed assignment.
A process crash before result rows are saved can still leave reserved seeds without recorded outcomes.

The report labels native evidence unverified and evaluates readiness from local evidence only.
It does not select a winner. The Flagsmith Experiment and Metric
(`zero_dropped_requests`, Occurrence, higher) cannot be read with a server key, so they are checked by hand
in the dashboard. Exit codes: 0 all runs completed, 1 some runs errored or were canceled, 2 refused.
Results rows are written when a batch finishes, so use batches of 10–20 runs.
