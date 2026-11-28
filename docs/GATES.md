# Integration and release gates

Owner: D (Jayaram). Tracks evidence, not promises. A gate is met only when the linked evidence exists. Dates are 2026, times IST. Last updated 28 Nov. Check the official hackathon deadline before 29 Nov.

| Gate | When | Accountable | Done when | Status | Evidence |
|---|---|---|---|---|---|
| 1 | 26 Nov | D collects A+B+C | One end-to-end rehearsal: reproducible `none` failure, next-rollout flag change after refresh, local-exposure proof, measured duration of one rehearsal | Partly met | Offline: `doom rehearse` (#31) and `doom watch` (#34) on main; offline kind CI green on main (`47044cd`); `make demo-offline` from a clean clone: 37/37 through ClusterIP, handoff 9.5 s, plus a PASS rehearse run of 64/64 (#39). A reproduced `none` drops of 6/10/6 on kind (#20). Policy adapter #6 merged; Deepak confirmed local evaluation in `Development`. The intended `lab-short` environment still needs confirmation. Still needed: live flag-flip run (A, #42) and exposure proof, both waiting on the lab-short key |
| 1b | 27 Nov 12:00 | A, B, C | A: pooled vs non-pooled keep-alive check. B: exact rollout clock and four-lane throughput. C: protocol and tie-break frozen. Scored experiments launch by 14:00, else run to the floor only | Partly met; launch missed | A: pooled vs non-pooled `sleep_then_drain` 85/85 each, 0 failures. B08 offline pilot complete (#7). C06 protocol v1 frozen and merged (#33, `47044cd`). Scored experiments missed both deadlines. The checked-in C13 fallback specifies two arms. The proposed `c06-v1-fallback` uses short_api only, three arms, and a floor of 50 per arm. Record the revised protocol and stopping rule before starting scored runs. |
| 2 | 27–28 Nov | C, B, D | C validates all-arm exposures/conversions; B runs both frozen experiments on four lanes; D shows timeline/list. At least 50 identities per arm per environment by 09:00 28 Nov | Open; floor missed | D: list/timeline UI merged (#12, #30) and results UI on section 7 merged (#35); the API also accepts `c06-v1-fallback`. No scored runs yet: B01, the flag flip and the metric wait on the lab-short key |
| 3 | 28 Nov | A, C, A/D, D | A runs the reducer; C verifies exported CI verdicts with B's replay; A/D verify offline and live entry paths on a second laptop; D finishes results, README and video dry run | Open | A: the reducer shrank the kind reproducer from eight requests to six within its search budget. `doom replay` merged (#28); its CI step is on main via #41 (`593290d`): offline-kind runs the 6-request recipe with no Flagsmith key. D: offline path verified from a clean clone on this Mac (not a second laptop), 28 Nov. Flagsmith setup through `make demo` awaits C12 bootstrap. The target then runs the offline rehearsal. The live rehearsal entry point is still pending. Repo history scanned for Flagsmith keys on 28 Nov: only test placeholders, no `.env` ever committed |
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
