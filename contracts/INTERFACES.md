# Proposed version 1 interfaces

These are design boundaries, not existing Python functions or HTTP routes. D coordinates confirmation; each provider supplies a fixture before consumers integrate.

| Provider | Consumer | Input | Output |
|---|---|---|---|
| C policy | A | identity and workload traits at preStop | mode, sleep/drain seconds, source/cache revision, exposure status |
| A deployment | B | run ID, namespace, identity, traits, pinned image | resource names, pod UIDs, service target |
| B replay | A and C | recorded recipe | PASS/FAIL/INCONCLUSIVE, evidence and reasons |
| B evidence | C and D | run lookup | RunRecord with profile, seed, client settings, assignments/applied mode, request/pod events, clocks, exclusions and artifact references |
| C decision/export | D | eligible evidence | arm counts, native statistics, ledger guardrail/tie-break, decision reason, recipe/workflow bundle |
| D API | web | validated start/status/list/results/export requests | versioned payloads and explicit errors |

Keep run state (pending/running/completed/canceled/error) distinct from replay verdict. No traffic, setup error or missing evidence cannot count as success. B owns SQLite writes.

Freeze HTTP/1.1 keep-alive settings and both profiles before scoring. The guardrail clock ends only when old UIDs are gone and the new desired replica is Ready; record Deployment-status completion separately. Default sleep 12 s, drain 25 s and explicit grace 50 s.

Exact field types, endpoint paths and event schemas remain for the owners to confirm. Fixtures must be labeled synthetic; never display them as measured experiment results.
