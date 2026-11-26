# Person B implementation plan

Build the runner for the local Dr Doom rehearsal. It schedules reproducible traffic, observes graceful rollouts, records evidence in SQLite, and supplies a replay entry point for A’s reducer and C’s export. D owns shared contract approval. B owns the implementation and proposed fixtures under `runner/` and `tests/runner/`.

The plan calls for Python 3.12, async HTTPX, SQLite and the official Kubernetes client. The runner is a local process for simulated traffic on kind, with four lanes and no customer data or cloud availability target. Timing and throughput come from pilot runs. Verify dependency signatures before importing them. A’s deployment and service hooks, C’s identity and event adapters, and D’s final schemas are integration dependencies. Begin with synthetic fixtures so those handoffs can proceed in parallel.

Use each line as a candidate commit with an observable result. Combine adjacent items if they only make sense together. The 100+ commit target is for the whole project. These are Person B’s changes, with their tests included where they prove behavior.

| Slice | Source | Change | Done when |
|---|---|---|---|
| 01 | B04/B09 | Propose a synthetic RunRecord fixture | JSON includes the request, pod, assignment, client settings and clock evidence consumers need. |
| 02 | B09 | Propose replay fixtures and verdict vocabulary | A and C have a recipe and examples of PASS, FAIL and INCONCLUSIVE. |
| 03 | B02 | Define profile settings and reject invalid values | Concurrency and client settings are explicit and bounded. |
| 04 | B02 | Implement short API duration sampling | Same seed yields the same durations inside 50–500 ms. |
| 05 | B02 | Implement truncated long-request sampling | Samples stay within 2–30 s and the pilot can measure their median. |
| 06 | B03 | Build the seeded request and rollout plan | Request IDs, offered offsets, and rollout offset reproduce from input. |
| 07 | B01 | Build the treatment-independent identity | A run yields a stable identity and traits with no mode selection. |
| 08 | B04 | Define runner evidence types | The internal types express known, missing, and failed outcomes without conflating them. |
| 09 | B04 | Initialize the versioned SQLite ledger | A new local ledger opens and records its schema version. |
| 10 | B04 | Write and read run records | A run survives reopening the ledger. |
| 11 | B04 | Persist offered requests and their observations | Request IDs correlate across plan and evidence. |
| 12 | B04 | Persist pod and endpoint observations | Events retain timestamps and pod UIDs. |
| 13 | B04 | Finalize a run transactionally | An interrupted finalization cannot mark a partial run complete. |
| 14 | B04/B05 | Reconcile client and server evidence | Missing, duplicate and conflicting observations have explicit outcomes. |
| 15 | B01/B02 | Configure and verify the async HTTP client | HTTP/1.1, pooling limits and timeout settings match the run record. |
| 16 | B03 | Dispatch timed requests under a concurrency limit | Actual dispatch timing is captured and work stays bounded. |
| 17 | B04 | Classify request outcomes | Reset, refusal, timeout and server errors remain distinguishable. |
| 18 | B01 | Integrate the deployment and identity adapters | A’s deployment receives C’s verified identity and traits. |
| 19 | B03 | Start rollout during traffic | Requests begin before the graceful rollout is triggered. |
| 20 | B06 | Capture patch acknowledgement and old pod UIDs | The guardrail starts from the specified event. |
| 21 | B06 | Observe Deployment status completion | That time is recorded separately from drain completion. |
| 22 | B06 | Observe old UID disappearance and replacement readiness | The guardrail stops only after both conditions hold. |
| 23 | B07 | Add namespace lifecycle cleanup | Failure or timeout does not leave an owned lane occupied. |
| 24 | B07 | Schedule up to four isolated lanes | A lane never runs two rehearsals at once. |
| 25 | B07 | Apply stop control before new rollouts | Queued runs cancel and active work stays bounded. |
| 26 | B05 | Evaluate conversion eligibility | Zero traffic, failed requests, incomplete records and mode mismatch cannot convert. |
| 27 | B05 | Hand eligible outcomes to C’s event adapter | Delivery uses the same identity and records the disposition. |
| 28 | B09 | Validate replay recipes | Unsupported or incomplete replay inputs produce explicit errors. |
| 29 | B09 | Run the no-rollout baseline | A dirty baseline produces INCONCLUSIVE and retains evidence. |
| 30 | B09 | Run the rollout replay and return its verdict | A and C can consume the same evidence and verdict interface. |
| 31 | B12 | Collect comparison replays | Losing failures and three consecutive valid winning passes can be audited; absence of a winner stays exploratory. |
| 32 | B08 | Measure one rehearsal and a four-lane pilot | The recorded durations support a floor and target forecast with overhead. |
| 33 | B13 | Track scored-run counts and exclusion reasons | Per-profile and per-arm progress is visible without counting baseline runs as scored. |
| 34 | B13 | Run the frozen experiment protocol | C approves the protocol before launch. Results distinguish validated runs, exclusions and any separately registered fallback. |

B10 and B11 moved to A in revision 2. B provides replay support but does not own the reducer search or stopping rule.

## Current verification

**28 slices meet their local checks:** 01–11, 13–17, 19–26, 28–30, and 33. Kubernetes unit tests use mocked observations. The HTTP workload and service completion evidence were verified against A's built image. These checks do not establish live experiment results.

The earlier count of 29 included slice 12. Its ledger persistence and pod log capture are implemented, but endpoint observation is incomplete. The six remaining acceptance checks are:

| Slice | Status | Dependency and remaining work |
|---|---|---|
| 12 | Partial | B can finish this independently. Capture live EndpointSlice changes and persist them alongside pod events. |
| 18 | Partial | A's HTTP/log contract is wired. C's published exposure-free lookup and stop gate are wired and tested against their interface. Run the combined A/C/B setup with the live lab environment. |
| 27 | Partial | B gates conversions and calls an injected publisher. C05 must supply native delivery and reconciliation before B can verify delivery. |
| 31 | Partial | Replay verdicts and the repair rule are tested. Prepare the replay path with A's image now. A defensible selected setting from C is required for the final losing-versus-selected evidence. |
| 32 | Partial | B can proceed with A's published image and deployment. Measure one complete rehearsal and a four-lane pilot on the intended Service network path. |
| 34 | Partial | Batch execution is implemented. Run it after C provides the frozen protocol and native delivery and the integrated A/B setup passes its pilot. |
