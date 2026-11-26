# Person A — Praneeth

Source: revision 2, page 3. Task wording below is extracted from the source; all work starts unimplemented. Read the PDF for original table formatting.

```text
Person A service, Kubernetes and reducer
First handoﬀ: deployment and policy-call ﬁxtures. Done when lifecycle evidence, the ﬂag-ﬂip rehearsal and a bounded
reduction pass.
Open task and
source
What to build and how to check it
A01 Service and
image
P3,6,7; C16
Build Python 3.12 + aiohttp sample, readiness and request IDs; pin dependencies. Ship the Dockerﬁle and a make
image step that builds locally and runs kind load docker-image, so no registry is needed; record the local
image digest. Log accepted/completed requests so the observer can reconcile client outcomes. REV 2
A02 Four
shutdown modes
P2,3,6
Implement none for the demonstration only; control prestop_sleep, sleep_then_drain and drain_then_exit for the
experiment. Preserve the distinct sleep, readiness, stop-accepting and in-ﬂight-drain behavior.
A03 Read ﬂags at
shutdown
P3; C3
HTTP preStop calls C’s policy adapter with identity and traits; evaluate mode and timings there, never select at
startup. SIGTERM consumes that choice. Prove a refreshed ﬂag change aﬀects the next rollout.
A04 Bound
shutdown time
P2,3; C8
Default sleep 12 s and drain 25 s; validate and clamp sleep to 0–15 s and drain to 0–25 s. Freeze values during
experiments. Enforce drain deadline and exit.
A05 Kubernetes
lifecycle and
secrets
P3,6; C2, C16
Own Deployment, Service, readiness and preStop manifests; explicit terminationGracePeriodSeconds: 50. Scored
runs use one replica, maxSurge: 1 and maxUnavailable: 0. Pin kind node version and validate graceful replacement.
Inject the Flagsmith server-side environment key as a Kubernetes Secret created from a local, git-ignored env ﬁle at
run time; never in manifests, recipes, logs or the repo. CI replay and oﬄine mode need no key. REV 2
A06 Control keep-
alive behavior
C1
For both draining modes, send Connection: close on HTTP/1.1 responses during drain and close idle connections
without interrupting active requests. Test pooled and non-pooled clients; verify aiohttp APIs before
implementation.
A07 Fallback and
evidence
P3,7
On unavailable local environment data, use prestop_sleep/default timings. Log identity, pod UID, applied mode,
values, evaluation source and timestamps. Never silently substitute a mode without evidence.
A08 Bound remote
fallback
P3,7
With C, test local experiment exposure. If remote fallback is required, enforce a 2 s timeout and the same safe
fallback; account for time inside sleep where applicable. Measure immediate-drain timing rather than hiding added
latency.
A09 One
evaluation path
P3,6; C7
Integrate C’s veriﬁed oﬄine environment ﬁxture through the same SDK policy adapter. FORCE_MODE is limited to
none and explicit regression replay; never override lab assignment. Label replay and oﬄine runs separately.
A10 Service
acceptance tests
P1,3,7
Show none can reproduce drops, each arm obeys its lifecycle order, no-data fallback works, and active requests
drain within the conﬁgured budget. Capture hook/SIGTERM/exit evidence; do not assume 50 s prevents every
forced kill.
A11 Laptop and
lane setup
P4,7
Provide repeatable local kind setup/cleanup and the service deployment adapter to B. Validate all four members
can run Docker/kind, and namespace isolation works for lane-1 through lane-4.
A12 Gate 1
demonstration
P7
Run the service half of the end-to-end rehearsal with B and C on 26 Nov. Provide measured timing and the ﬂag-ﬂip
proof to D; ﬁx lifecycle defects before scored experiments.
A13 Optional own-
image adapter
P5,6
Only after core gates pass: support a user-supplied container on local kind with an explicit readiness/shutdown
contract. Document that core regression coverage remains the sample image only.
A14 Bounded
reducer
P1,5; C13 (was
B10)
Using B’s replay call, try fewer requests, then lower concurrency, then a narrower rollout window. Keep a candidate
only after failure in at least 2 of 3 fresh-namespace replays. Maximum 5 candidates/15 candidate replays over 3
lanes. Develop against B’s replay ﬁxture from Day 2; run on the second laptop while scoring continues. REV 2
A15 Reducer
deadline and
fallback
P5,7; C13 (was
B11)
Enforce 20 minutes for the whole search, including baseline and conﬁrmation work. Preserve stopping reason and
evidence. If no smaller case reconﬁrms, export the original as not reduced; never call it a global minimum. REV 2
```
