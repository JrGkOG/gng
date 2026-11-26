# Runner fixtures

`run-record.example.json` is a proposed example for the results and rehearsal consumers. Its data is synthetic. D still owns confirmation of the shared schema. Sample client settings illustrate the shape and do not freeze the experiment protocol.

Offsets are integer milliseconds on one run timeline. An unavailable measurement will be represented as null. In this example the Deployment reports completion while an old pod still exists. The guardrail duration is `guardrail_complete_offset_ms` minus `patch_ack_offset_ms`, or 12,095 ms. The primary clock includes the time until the last old pod disappears and the replacement is ready. Applied modes belong to pod evidence; assignment alone cannot tell which mode actually ran.

The replay recipe and result files are proposals for A and C. The all-zero digest is synthetic and cannot be used to run the real sample image. Replay uses the recorded request schedule for both arms. First run it without a rollout. A baseline failure, setup error, or missing evidence yields INCONCLUSIVE. A clean baseline allows the rollout run to PASS or FAIL according to the recorded predicate. Each illustrated verdict describes one replay. The reducer and CI apply their own repetition rules.
