# Dr Doom experiment protocol (C06), frozen v1

Status: **FROZEN v1 (`c06-v1`)** at Gate 1b, 27 Nov 2026, before 12:00 IST. Deepak approved it; the
pilot values come from Karthik's B08 evidence (board, 26 Nov 14:08). After the freeze nothing in this file may change on the
basis of observed arm results. Any change after the freeze needs a new protocol version and a fresh
run set (C13).

Source: revision 2 task split, page 2 ("Freeze before the first scored run", "Decision rule, including
the tie-break") and C06–C09, C13.

## 1. Question and hypotheses

Question: for each simulated workload, which shutdown mode best preserves in-flight requests during a
graceful Kubernetes rollout, decided at preStop through Flagsmith?

Arms (`shutdown_mode`): `prestop_sleep` (**control**), `sleep_then_drain`, `drain_then_exit`.
`none` is demo-only and never scored.

- **H1 (long_requests):** both draining arms have a higher `zero_dropped_requests` rate than
  `prestop_sleep`. Why: the control sleeps 12 s and then lets SIGTERM end in-flight work, so requests
  longer than the remaining window are killed. A12's unscored rehearsal killed 18 s and 24 s requests
  under control.
- **H2 (short_api):** the draining arms are at least as good as control. Short requests (50–500 ms)
  usually finish inside control's 12 s sleep, so control may also succeed. `short_api` may pay
  **unnecessary sleep overhead** under `prestop_sleep` and `sleep_then_drain`, and this experiment does
  not penalise that overhead. `drain_then_exit` risks refused connections while endpoint removal
  propagates (A12 saw 0–4 refusals per run).

One experiment per profile environment: `lab-short` uses only `short_api` and `lab-long` uses only
`long_requests`. Results are never pooled across profiles.

## 2. Fixed controls (identical across arms and both profiles)

| Control | Frozen value |
|---|---|
| Replicas per scored Deployment | 1 |
| Rollout strategy | maxSurge 1, maxUnavailable 0 |
| terminationGracePeriodSeconds | 50 |
| Sleep (`shutdown_sleep_seconds`) | 12 s, both profiles |
| Drain budget (`shutdown_drain_seconds`) | 25 s |
| Flag evaluation | at preStop via the C policy adapter (flagsmith==6.7.0, local evaluation, 10 s refresh) |
| Client | httpx, HTTP/1.1 only, **non-pooled (`max_keepalive_connections` 0), no retries**, `trust_env` off, no redirects. This matches the B08 throughput pilot (aiohttp `force_close=True`). Deepak chose non-pooled at the freeze because the throughput forecast was measured that way; A's pooled fix (85/85) is not scored. No retries, because aiohttp silently retried GETs and hid drops (A12) |
| Traffic path | in-cluster client through the ClusterIP Service only (never port-forward or API proxy) |
| short_api durations | uniform integer 50–500 ms (`runner/profiles.py`) |
| long_requests durations | log-normal, median 10 000 ms, σ 0.55, truncated to 2 000–30 000 ms (`runner/profiles.py`) |
| Requests per rehearsal | short_api **80**; long_requests **20** (B08 pilot settings) |
| Request interval | short_api one request offered every **250 ms**; long_requests one every **1 000 ms**. Requests are sent at their offered times |
| Rollout offset window | rollout starts **1 750–2 250 ms** after the first offered request (planned offset drawn from the seed) |
| `ClientSettings` (concurrency, max_connections, max_keepalive_connections, timeout_ms) | short_api **(80, 80, 0, 45 000)**; long_requests **(20, 20, 0, 45 000)**. Concurrency equals the request count, so the cap never binds, as in the uncapped pilot |
| Concurrent rehearsals | up to **4** lanes (lane-1 … lane-4), one profile batch at a time, as in the pilot |
| Seeds | lab-short (`short_api`): **1001–1300**; lab-long (`long_requests`): **2001–2300**. Each run takes the next unused seed in order, before Flagsmith assigns its arm, so a seed never depends on the arm. A run that is excluded keeps its seed (seeds are not reused). Pilot seeds 43–46 are never scored |
| Identity | `sim-<profile>-<run_id>`, traits `workload_profile`, `traffic=simulated` (runner/identity.py) |

Flag changes during the experiment are forbidden except `rehearsals_enabled`, which is the run gate.

## 3. Assignment, sample size and stopping

- **Assignment:** Flagsmith's experiment assigns each identity (equal thirds, control 33.34%). B never
  chooses an arm; it may use `lookup()` only to record the expected arm.
- **Floor:** 50 valid runs per arm per environment, 300 total (about 1 h 28 min, B08 forecast).
  **Target:** 100 per arm per environment, 600 total (about 2 h 55 min).
- **Stopping rule (pre-registered):** run until every arm in an environment has 100 valid runs, or until
  18:00 IST on 27 Nov, whichever comes first. **Results are never looked at to decide when to stop.**
  If any arm in an environment has fewer than 50 valid runs at the cut-off, that environment has **no
  winner** (insufficient sample, C07).
- **Fallback trigger (C13):** if scored runs have not started by 18:00 IST on 27 Nov, use the separately
  recorded fallback below.

### C13 fallback proposal (`c06-v1-fallback`)

The board handoff retains the three equal-third arms for `short_api` in `lab-short`: `prestop_sleep`
(control, 33.34%), `sleep_then_drain`, and `drain_then_exit`. The floor is 50 valid runs per arm.
Reserve seeds 1001–1300 in order. Keep pilot identities and seeds out of the scored experiment data.

The demo can bind this fallback to `Development` by explicitly passing
`--environment Development`. The key must resolve to that environment. Keep the pilot and the
scored campaign in separate native Flagsmith experiments, with distinct identities and separate
campaign directories. Record both experiment IDs before comparing results.

Proposed stopping rule: stop starting runs once all arms meet the floor, the agreed cutoff is reached,
or unused seeds are exhausted, whichever happens first. If any arm is below the floor at the stop,
record insufficient evidence and keep control. Do not use lift or win probability to decide when to stop.

For the Development fallback, every arm uses Compare's host HTTP client forwarded to a relay pod
that connects to the real ClusterIP Service. Keep the same relay, request profile, and disabled
keep-alive pool across the batch. The original `c06-v1` retains its in-cluster client requirement.
Record the cutoff in IST in #48 before running scored traffic. Verify native exposure and conversion
with the separate pilot experiment before launching the scored experiment.

## 4. Outcome, exclusions and data quality

- **Conversion:** `zero_dropped_requests`, sent by B through the C05 publisher. A run qualifies only
  when every offered request completed and reconciled (B05). Delivery is at-least-once, so the Flagsmith
  metric is type **Occurrence** ("whether an event is seen at least once"), event name exactly
  `zero_dropped_requests`, direction **higher**. Jayaram confirmed on 26 Nov that this type exists in the
  main org's Create Metric form.
- **A run is excluded (counted and reported, never silently dropped) when:**
  - setup or infrastructure errors, zero traffic, or missing or incomplete evidence (B04/B05);
  - the applied mode differs from the assigned mode;
  - the policy decision has `source == "fallback"`;
  - the policy decision has **any timing warning** (`sleep_*`, `drain_*`). The run did not test the
    pre-registered timings;
  - the conversion disposition is `rejected`, or still `pending` after `retry` at analysis time.
- **SRM:** a sample-ratio-mismatch warning (Flagsmith's, or ours when observed arm counts fail a
  χ² test at p < 0.001 against equal thirds) means the environment has no winner until explained.

## 5. Decision rule (frozen; page 2, C08)

Per environment, an arm **qualifies** only if all of the following hold:

1. Flagsmith's win probability vs control is **≥ 95%**;
2. the lift interval vs control is **entirely above zero**;
3. there is **no SRM warning**;
4. its **over-60 s rate ≤ control's + 5 percentage points**. This is our own ledger guardrail: a run is
   "over 60 s" when the guardrail clock (old pod UIDs gone **and** the new replica Ready) exceeds 60 s.

Outcome:
- **Neither arm qualifies:** keep `prestop_sleep` (control).
- **One arm qualifies:** roll it out.
- **Both arms qualify:** control has lost and is **never** kept. Compare the two arms directly from
  the ledger (Beta–Binomial with a Beta(1, 1) prior on the same seed set, labelled **our own
  analysis**). If one arm has ≥ 95% probability of beating the other, roll it out. Otherwise roll out
  the pre-registered default **`sleep_then_drain`** (it contains both the propagation sleep and the
  drain) and report the choice between the two arms as **unresolved**.

Labels: native Flagsmith statistics are reported as Flagsmith's. The guardrail, the pairwise
comparison and SRM checks are reported as **our own analysis**. Comparing two arms against control
and two profiles makes the results **exploratory**, not family-wide 95% certainty (C09).

## 6. Demo overrides (C09)

Apply the selected arm to the `demo` environment as segment overrides by `workload_profile`. Keep
`prestop_sleep` for a profile only if no arm qualified there.

## 7. Results payload for D (`GET /api/v1/results`), proposal v1

This section is an interface between C and D, not part of the frozen analysis. It may change by agreement
without a new protocol version, as long as sections 1–6 stay as they are.

```json
{
  "protocol_version": "c06-v1",
  "synthetic": false,
  "generated_at": "2026-11-27T18:30:00+00:00",
  "environments": [
    {
      "environment": "lab-long",
      "profile": "long_requests",
      "arms": [
        {"mode": "prestop_sleep", "role": "control", "valid_runs": 100, "conversions": 41,
         "excluded": {"fallback": 0, "timing_warning": 0, "mode_mismatch": 0, "evidence": 2, "delivery": 0},
         "native": {"win_probability_vs_control": null, "lift_interval": null},
         "guardrail_over_60s_rate": 0.02}
      ],
      "srm_warning": false,
      "pairwise": {"computed": false, "p_a_beats_b": null, "label": "our own analysis"},
      "decision": {"selected_mode": "sleep_then_drain", "reason": "one_arm_qualified",
                   "unresolved_between_arms": false, "label": "exploratory"},
      "provenance": {"native": "flagsmith-experimentation", "guardrail": "our own analysis (B ledger)"}
    }
  ]
}
```

`reason` ∈ `no_arm_qualified`, `one_arm_qualified`, `both_qualified_pairwise_winner`,
`both_qualified_default_unresolved`, `insufficient_sample`, `srm_warning`. Values above are illustrative
only and must never be displayed as results.

## 8. Approval

- [x] Deepak approves sections 1–6 (C06 owner), 27 Nov 2026
- [x] Pilot settings from B's B08 evidence; scored seed lists set by C
- [ ] D confirms the section 7 payload shape
- [ ] Frozen at commit `<sha>` before the first scored run; link posted on the board
