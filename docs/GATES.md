# Integration and release gates

Owner: D (Jayaram). Tracks evidence, not promises. A gate is met only when the linked evidence exists. Dates are 2026, times local. Check the official hackathon deadline before 29 Nov.

| Gate | When | Accountable | Done when | Status | Evidence |
|---|---|---|---|---|---|
| 1 | 26 Nov | D collects A+B+C | One end-to-end rehearsal: reproducible `none` failure, next-rollout flag change after refresh, local-exposure proof, measured duration of one rehearsal | Open | Offline kind smoke on main CI (A's PR #10, 37/37 through ClusterIP). Policy adapter PR #6 approved. Still needed: `none` failure run, flag-flip run, exposure proof |
| 1b | 27 Nov 12:00 | A, B, C | A: pooled vs non-pooled keep-alive check. B: exact rollout clock and four-lane throughput. C: protocol and tie-break frozen. Scored experiments launch by 14:00, else run to the floor only | Open | A's check merged (PR #11); B08 pilot running |
| 2 | 27–28 Nov | C, B, D | C validates all-arm exposures/conversions; B runs both frozen experiments on four lanes; D shows timeline/list. At least 50 identities per arm per environment by 09:00 28 Nov | Open | D's list/timeline UI in PR #12 |
| 3 | 28 Nov | A, C, A/D, D | A runs the reducer; C verifies exported CI verdicts with B's replay; A/D verify offline and live entry paths on a second laptop; D finishes results, README and video dry run | Open | |
| Release | 29 Nov | D, C | Noon freeze (non-result video segments recorded); ~14:00 experiment close and decision (C applies the page 2 rule); D records actual results and submits ~17:00 after checking the official deadline | Open | |

Inconclusive evidence stays inconclusive at every gate.

## Board readiness (D13)

Each member needs their own clone and GitHub login, `BOARD_ISSUE=1`, a working `tools/board whoami`, a readable board, and hooks or polling running.

| Member | Own clone + login | BOARD_ISSUE=1 | Board readable | Hooks / polling |
|---|---|---|---|---|
| A Praneeth (@PraneethUday) | yes (posts on #1) | assumed (posts on #1) | yes | not yet confirmed |
| B Karthik (@JrGkOG) | yes (posts on #1) | assumed (posts on #1) | yes | not yet confirmed |
| C Deepak (@deeepak-17) | yes (posts on #1) | assumed (posts on #1) | yes | not yet confirmed |
| D Jayaram (@JSSriJayaram) | yes (posts on #1) | assumed (posts on #1) | yes | background `tools/board wait` |

"yes (posts on #1)" means the member has posted on the board; it does not confirm each column. Members fill in the rest.

The board is live on issue #1, so the plain-issue fallback was not needed.

## Flagsmith access

The team org and project "Dr Doom" belong to Deepak (C). The free plan has one seat, so Deepak is the only dashboard user. Others receive server-side environment keys privately, for a git-ignored `.env` only. Keys never go on the board, in the repo, in logs or in exported recipes.
