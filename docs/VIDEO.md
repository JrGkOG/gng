# Demo video plan (D10)

Three minutes, recorded in two parts so only the results segment waits for the decision.

| Time | Segment | Recorded by | Content |
|---|---|---|---|
| 0:00–0:20 | Failure | noon 29 Nov | `none` mode drops requests during a normal rollout. Show the real dropped count from the ledger. |
| 0:20–0:45 | Measured sleep control | noon 29 Nov | The common `prestop_sleep` fix, with its measured guardrail time. |
| 0:45–1:30 | Experiments | after ~14:00 decision | Flagsmith assigns `shutdown_mode` per identity at preStop. Show actual arm counts per profile. |
| 1:30–2:00 | Decision and flag rollout | after ~14:00 decision | The decision and the refreshed flag taking effect on the next rollout, with no config change and no image rebuild. |
| 2:00–2:35 | Reducer and CI | noon 29 Nov | The failure shrunk to a bounded reproducer and replayed in CI. |
| 2:35–2:55 | Kill switch | noon 29 Nov | `rehearsals_enabled` off: no new rollouts start and queued work is canceled. Do not claim every active disruption stops at once. |
| 2:55–3:00 | Close | noon 29 Nov | "Dr Doom" and the real repository URL. |

## Narration for the decision segment

Use the one that matches the recorded outcome. Never pick in advance.

- **Different winners:** "Short API calls and long requests need different shutdowns: the data picked X for one and Y for the other."
- **Same winner:** "Both profiles support the same strategy."
- **Both beat the common sleep:** "Both fixes beat the common sleep; the direct comparison picked X."
- **Inconclusive:** "The evidence is inconclusive, so we keep the control."

## Rules

- Use actual run and request counts from the ledger. Never use assumed failures or round numbers such as "hundreds per strategy".
- Keep the SIMULATED TRAFFIC banner visible in every UI shot.
- Say "without a config change or image rebuild" only for the flag flip that was actually shown.
