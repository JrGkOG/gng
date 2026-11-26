# Person D — Jayaram

Source: revision 2, page 6. Task wording below is extracted from the source; all work starts unimplemented. Read the PDF for original table formatting.

```text
Person D user experience and delivery
First handoﬀ: API ﬁxtures and ownership map. Done when a new user can run both judge paths and inspect truthful
results.
Open task and
source
What to build and how to check it
D01 Roster and
coordination
setup
Board; C11, C15
Before 12:00 on 26 Nov, collect four real names, GitHub logins, agents and the designated lead. Time-box agent-
board setup (page 8, Part 1) to 45 minutes; if it is not working by 12:45, use a pinned GitHub issue with the same
post format and ﬁnish the tooling later. Board tooling never blocks Gate 1. Enter ownership paths in AGENTS.md.
Only the designated lead can reassign work. REV 2
D02 Contracts
and FastAPI
P4,6
Own versioned shared schemas and API for runs, results and export. Freeze the contracts on page 2 with A–C;
validate inputs and statuses. Supply ﬁxtures immediately so UI, runner and Flagsmith work can proceed
independently.
D03 UI run list
and timeline
P4,6
Build React + TypeScript + Vite with API polling. Show start/run state, request and pod lifecycle evidence, applied
mode, errors and not-observed outcomes. Keep SIMULATED TRAFFIC visible; distinguish oﬄine, lab and demo.
D04 Results and
export UI
P4,6
Render both proﬁles, arm counts, native statistics, guardrail source, pairwise tie-break result, exclusions,
winner/control/inconclusive decisions and downloadable bundle. Use C’s results payload; never fabricate results
when native data is unavailable.
D05 Runnable
judge paths
P6; C7
Own root packaging/Makeﬁle: make demo-oﬄine and make demo. Oﬄine route must bootstrap all dependencies
from the documented Docker-only entry path; live route uses C’s bootstrap and judge-owned key. Test both from a
clean second laptop.
D06 README and
limitations
P1,5,6
Document setup, workﬂow, Flagsmith role, contracts, recipes and troubleshooting. Explain sample-only coverage,
real load-balancer diﬀerences, shared kind CPU noise, simulated rather than human UX, bounded reduction and no
production zero-downtime guarantee.
D07 Positioning
and references
P1,5,8
Describe wow factor: observed failure → bounded reproducer → tested settings → CI. Preserve prior art credit for
Chaos Mesh, LitmusChaos, kube-score and delta debugging. Check all 11 v3 references and link oﬃcial Flagsmith
SDK/docs, Kubernetes termination ﬂow and historical issue accurately.
D08 Scope
control
P6
Explicitly exclude hosted sandbox/queue/TLS/quotas, accounts/private sessions/feedback forms, user-cluster
runner and UI A/B tests. A13/C14 are optional only. Do not revive earlier hosted-feedback scope while building this
v3 plan.
D09 Integration
and release gates
P7; C3, C10, C11,
C14
Update date to 26 Nov 2026; remove tonight and stale Day 0 claims. Move SDK evaluation/exposure proof to Day 1.
Track evidence for Gates 1, 1b, 2 and 3 and task ownership; replace aliases with real roster before GitHub setup.
Verify oﬃcial dates/rules before submission. REV 2
D10 Evidence-led
video
P8; C5, C6, C17
Prepare the 3-minute sequence on page 7 with diﬀerent-winner, same-winner and inconclusive narration. Record
0:00–0:45 and 2:00–3:00 by noon on 29 Nov; only 0:45–2:00 waits for the 2 PM decision. Say without conﬁg change
or image rebuild; use actual run counts and recorded outcomes, not assumed failures or invented hundreds per
strategy. REV 2
D11 Rehearse
and submit
P7,8; C16, C17
Dry-run full demo on 28 Nov; record completed CI evidence. Target 29 Nov noon freeze, ~2 PM experiment
close/decision and 5 PM submission, subject to veriﬁed oﬃcial deadline. Check the submission form’s required
ﬁelds, video hosting and length limits and repo visibility. Scan the repo and its history for Flagsmith keys before
making it public. REV 2
D12 Honest
fallback
presentation
P7,8
If native results, reducer, CI or winners are inconclusive, show the evidence and limitation. Kill-switch narration must
say no new rollouts/queued work canceled; do not promise that every active disruption stops immediately.
D13 All-member
board readiness
Board; C15
Using page 8, Part 2, verify A, B, C and D each have separate clone/login, correct BOARD_ISSUE, readable board and
applicable hooks/polling. Track all four onboarding checks; keep ﬁle ownership, contract announcements and PR
handoﬀs current. If the fallback issue is in use, the same post format applies. REV 2
```
