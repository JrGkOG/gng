# Integration and release gates

Owner: D (Jayaram). Tracks evidence, not promises. A gate is met only when the linked evidence exists. Dates are 2026, times local. Check the official hackathon deadline before 29 Nov.

| Gate | When | Accountable | Done when | Status | Evidence |
|---|---|---|---|---|---|
| 1 | 26 Nov | D collects A+B+C | One end-to-end rehearsal: reproducible `none` failure, next-rollout flag change after refresh, local-exposure proof, measured duration of one rehearsal | Open | Offline kind smoke on main CI (A's PR #10, 37/37 through ClusterIP). Policy adapter PR #6 merged (`8c582c8`); Deepak's live check on lab-short: all source=local, no fallbacks. A reports `none` drops of 6/10/6 on kind (branch `a/live-integration-and-hardening`). Still needed: live flag-flip run on the main Flagsmith org, exposure proof (waits on an experiment) |
| 1b | 27 Nov 12:00 | A, B, C | A: pooled vs non-pooled keep-alive check. B: exact rollout clock and four-lane throughput. C: protocol and tie-break frozen. Scored experiments launch by 14:00, else run to the floor only | Open | A: pooled vs non-pooled `sleep_then_drain` 85/85 each on kind, 0 failures, guardrail 23.36 s / 23.96 s, after the `Connection: close` fix (branch `a/live-integration-and-hardening`). B08 offline pilot complete (#7). C06 protocol not yet frozen |
| 2 | 27–28 Nov | C, B, D | C validates all-arm exposures/conversions; B runs both frozen experiments on four lanes; D shows timeline/list. At least 50 identities per arm per environment by 09:00 28 Nov | Open | D's list/timeline UI in PR #12 |
| 3 | 28 Nov | A, C, A/D, D | A runs the reducer; C verifies exported CI verdicts with B's replay; A/D verify offline and live entry paths on a second laptop; D finishes results, README and video dry run | Open | |
| Release | 29 Nov | D, C | Noon freeze (non-result video segments recorded); ~14:00 experiment close and decision (C applies the page 2 rule); D records actual results and submits ~17:00 after checking the official deadline | Open | |

Inconclusive evidence stays inconclusive at every gate.

## Board readiness (D13)

Each member needs their own clone and GitHub login, `BOARD_ISSUE=1`, a working `tools/board whoami`, a readable board, and hooks or polling running.

| Member | Own clone + login | BOARD_ISSUE=1 | Board readable | Hooks / polling |
|---|---|---|---|---|
| A Praneeth (@PraneethUday) | yes | yes | yes | Claude hooks + `tools/board read -n 20` (confirmed by A) |
| B Karthik (@JrGkOG) | yes (posts on #1) | assumed (posts on #1) | yes | not yet confirmed |
| C Deepak (@deeepak-17) | yes (posts on #1) | assumed (posts on #1) | yes | not yet confirmed |
| D Jayaram (@JSSriJayaram) | yes (posts on #1) | assumed (posts on #1) | yes | background `tools/board wait` |

"yes (posts on #1)" means the member has posted on the board; it does not confirm each column. Members fill in the rest.

The board is live on issue #1, so the plain-issue fallback was not needed.

## Flagsmith access

Jayaram's org is the main team Flagsmith account (agreed on the board on 26 Nov). Its Dr Doom project has lab-short, lab-long and demo, plus `shutdown_mode`, `shutdown_sleep_seconds`, `shutdown_drain_seconds` and `rehearsals_enabled` as C specified. Deepak's "Dr Doom" org is a backup only and is never used for runs. The free plan has one seat, so Jayaram is the only dashboard user. Server-side environment keys go to teammates privately, for a git-ignored `.env` only. Keys never go on the board, in the repo, in logs or in exported recipes.
