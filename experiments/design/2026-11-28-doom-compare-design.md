# `doom compare` (#24): design

Approved by Deepak, 28 Nov 2026. Owner: C.

## Intent

Run the scored Flagsmith shutdown comparison frozen in `experiments/PROTOCOL.md` (`c06-v1`, or
`c06-v1-fallback`: short_api only, three arms, floor 50 per arm). Save evidence that C07–C09 can analyse.
It is the lab command for B13. Nothing here picks an arm: Flagsmith assigns, B's runner rehearses,
A's pod applies the mode at preStop and records the exposure, and C05 sends the conversion.

Non-goals: the analysis and decision rule (C07–C09), applying a winner, creating Flagsmith
experiments or metrics (dashboard work), and pooled clients.
Anti-goals: a run that is gate-off, fallback, stale or mismatched must never become a conversion.
A key must never reach stdout, logs or the report. No forced mode is allowed in a lab run.

## Approach

Approaches considered:
1. **Compose what is already on main (chosen).** Wire `runner.scored_run.run_scored_batch` (B),
   `runner.lab_policy.LabPolicy` over `PolicyAdapter.lookup` (C02), `ConversionPublisher` (C05) and
   `KubernetesDeploymentAdapter` with `run_context="lab"` (A) into a CLI.
2. A new scored loop inside `experiments/`. It would duplicate B's lanes, checkpoint and ledger, so it was rejected.
3. Extend `runner/rehearse_cli.py`. That file belongs to B, and its offline preset forces a mode, so it was rejected.

## Shape

```
doom compare run    --context kind-<name> --environment lab-short --profile short_api
                    --image dr-doom-sample:local --campaign <dir> --runs N
                    [--protocol c06-v1|c06-v1-fallback] [--lanes 1-4]
doom compare report --campaign <dir> [--json]
```

The campaign directory persists across invocations:

| File | Writer | Content |
|---|---|---|
| `campaign.json` | compare | protocol, environment, profile, image digest, created_at (fixed at the first run; later runs must match) |
| `batches/<n>.json` | compare | frozen batch written **before** launch: run IDs and seeds |
| `results.jsonl` | compare | one row per run: run_id, identity, seed, assigned arm, eligible, converted, reason, lane error/cancel |
| `ledger.sqlite` | B `EvidenceLedger` | requests, pod events, rollout timings, conversion receipt |
| `conversions.outbox.jsonl` | C05 publisher | durable delivery log |
| `comparison.json` | `report` | the summary below |

## Modules (`experiments/`)

- `compare_protocol.py`: frozen constants per profile (requests, interval, offset window,
  `ClientSettings`, seed range, sleep 12 / drain 25, arms). It also does seed allocation: the next unused seeds in
  order, taken from all batch files, never reused, and it errors when the range is exhausted.
- `compare_preflight.py`: refuses to start (exit 2) unless:
  - the context is `kind-*` and registered locally (`runner.kind_service.local_kind_config`);
  - the key's environment document names `--environment`, which must be `lab-short` for short_api or
    `lab-long` for long_requests;
  - `shutdown_mode` has exactly the three frozen values, with sleep 12 and drain 25;
  - `rehearsals_enabled` is on and fresh;
  - `campaign.json` matches when the campaign is resumed.
  
  It prints names only and never the key.
- `compare_report.py`: reads results, ledger timings and outbox reconciliation, then writes
  per-arm assigned, eligible and conversion counts, exclusions by reason, receipts (delivered, pending,
  rejected), and the over-60 s guardrail rate (our own analysis), labelled separately. A run whose
  conversion is rejected or still pending is excluded (`delivery_rejected`, `delivery_pending`), as
  PROTOCOL §4 requires. The verdict is `inconclusive` with reasons whenever any arm is under the floor or
  a receipt is still pending. Errored runs are counted but don't block the verdict (§4 exclusions). It never claims a winner, because that is C08.
- `compare_cli.py`: `add_arguments` / `run_command` for the shared dispatcher. It does the kube wiring
  (deploy with Secret, relay to the Service, sample target binding) and nothing else.

Exit codes follow `doom/cli.py`: 0 success, 1 the run finished with errored lanes, 2 config or preflight refused.

## Testing

Test-first with pytest under `tests/experiments/`. Fakes for the policy, gate, publisher and
`prepare` target run `run_scored_batch` end to end with no network, keys or cluster. Tests cover
seed allocation, preflight refusals, report counts and inconclusive reasons, and the guarantee that
gate-off, fallback and mismatch runs never call the publisher. The live run on kind waits for the lab-short key.

## Left to the builder

The Experiment and Metric configuration can't be read with a server key. The report marks it as
"checked manually in the dashboard" rather than verified.
