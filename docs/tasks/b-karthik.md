# Person B — Karthik

Source: revision 2, page 4. Task wording below is extracted from the source; all work starts unimplemented. Read the PDF for original table formatting.

```text
Person B runner, evidence and experiments
First handoﬀ: RunRecord and replay ﬁxtures. Done when measured runs, replay verdicts and outcome evidence are
reliable and both experiments have run.
Open task and
source
What to build and how to check it
B01 Runner and
identity
P3,4,6
Build Python runner using the oﬃcial Kubernetes client and async httpx. Ask C’s integration to create sim-
<proﬁle>-<run> with workload_proﬁle and traﬃc=simulated. Deploy identity/traits only, never an experiment
mode.
B02 Fixed traﬃc
proﬁles
P4; C1
short_api: 50–500 ms, high concurrency. long_requests: truncated log-normal 2–30 s, median about 10 s. Pin
concurrency, distribution parameters, client limits/timeouts, HTTP/1.1 and keep-alive settings before launch.
B03 Seeded
workload execution
P3,4
Seed request durations and rollout oﬀset, record the oﬀered schedule and actual timing, and start traﬃc before
graceful rollout. Use the same proﬁle controls across arms. Keep none out of experiment results.
B04 Evidence ledger
P3,4
SQLite stores runs, requests, pod/endpoint events, applied modes and timings. Reconcile completed, failed and
not-observed requests. Record resets, refusals and 5xx; zero traﬃc or missing evidence cannot count as success.
B05 Outcome
eligibility
P3; C9
Only complete, reconciled runs qualify for zero_dropped_requests. Send the same run identity to C’s event
adapter. Preserve assigned/applied mismatches and exclusion reasons; report counts so exclusions cannot
silently bias results.
B06 Two rollout
clocks
P4; C2
Record rollout-status completion separately. Primary guardrail clock starts when rollout patch is acknowledged
and ends only when all captured old pod UIDs are gone AND the new desired replica is Ready. Missing
completion is not a pass.
B07 Four lanes and
stop control
P2,4,7
Schedule across lane-1..4. When rehearsals_enabled is false, start no new rollouts and cancel queued work;
bound active runs with local timeouts and cleanup. Record CPU/load and distribute proﬁle/arm timing fairly.
B08 Measure
experiment
throughput
P4,7; C14
Time one complete rehearsal at Gate 1 today. Measure four-lane throughput at Gate 1b (27 Nov, by 11:00) and
recalculate both-proﬁle ﬂoor/target completion estimates including overhead. Keep laptop powered; use OS-
appropriate sleep prevention for overnight runs. REV 2
B09 Baseline, result
types and replay call
P5; C13
Implement PASS, FAIL and INCONCLUSIVE and expose them through the replay call on page 2. Run the same
recipe without rollout ﬁrst; baseline failures, setup errors, unavailable targets and insuﬃcient observations are
inconclusive for shutdown attribution. Deliver a replay ﬁxture to A and C by end of 27 Nov. REV 2
B10 Moved to A14 Reducer search now owned by A. B supports it only through the replay call.
B11 Moved to A15 Reducer deadline and fallback now owned by A.
B12 Verify repaired
recipe
P5,7
Retain evidence that losing settings fail and winning settings pass three consecutive valid replays. Supply replay
outcomes to C for CI export. If no defensible winner exists, label the comparison exploratory and do not claim
veriﬁed repair.
B13 Run scored
experiments
P4,7; C14
After C freezes the protocol at Gate 1b, launch both proﬁles by 14:00 on 27 Nov; monitor counts and data
quality. If not launched by 18:00, run only to the ﬂoor and apply C13’s two-arm short_api fallback. Keep
reducer/CI load on a second laptop while scoring. Never manufacture failures or tune mid-test. REV 2
```
