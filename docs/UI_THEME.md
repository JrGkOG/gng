# UI theme guide: Dr Doom × Infinity Saga (fan tribute)

The dashboard (`web/`, PR #12) is themed as a fan-made tribute to the Marvel films. Every themed element maps to a real part of Dr Doom, so the theme explains the project instead of decorating it.

**Rules for everyone adding to the theme**
- Names and ideas only. No Marvel logos, official artwork, movie stills, movie fonts or footage. Effects are our own CSS, SVG or three.js.
- The hero image added in PR #30 (`web/public/hero/doom.jpg`) is the one exception: an AI-generated fan image, not official artwork. It was cropped to remove a third-party logo and badge. The footer credits it as a fan tribute. Replace it if the team prefers an image we made ourselves.
- Keep the footer line: "fan-made tribute, not affiliated with or endorsed by Marvel".
- Every themed label must say what it really is (tooltip, caption or subtitle). A judge who has never seen the films must still understand the screen.
- Never show synthetic or missing data as real. Keep the SIMULATED TRAFFIC and SYNTHETIC labels.

## The six stones = the six parts of Dr Doom
| Stone | Part | Owner | Value shown today | Better value wanted |
|---|---|---|---|---|
| Space | Kubernetes cluster and lanes | A | `4 lanes` (constant) | live lane count and namespaces in use |
| Mind | Flagsmith (`shutdown_mode`, timings, kill switch) | C | latest decision | current flag values and environment revision |
| Reality | Evidence ledger and reconciliation | B | requests recorded | client/server mismatches found, per run |
| Power | Traffic generator | B | requests sent | requests per second and client settings |
| Time | Replay timeline | B | events in the selected run | replay verdicts (PASS / FAIL / INCONCLUSIVE) |
| Soul | Reducer | A | confirmed failures and unobserved requests to study | reduced recipe size (e.g. 8 → 6 requests) and red-to-green proof |

## Avenger powers = shutdown variants
| Variant | Power | Meaning |
|---|---|---|
| `none` | Hulk's smash | stops instantly; requests in flight are crushed (demo only) |
| `prestop_sleep` | Captain's shield | holds the line 12 s, then lets go (the control) |
| `sleep_then_drain` | Strange's time spell | waits 12 s, then lets in-flight requests finish within a bounded 25 s drain window (not a promise that every request finishes) |
| `drain_then_exit` | Thor's lightning gate | seals the gate at once, then lets in-flight requests finish within the bounded drain window |

## Other mappings in the UI
| On screen | Real meaning |
|---|---|
| The snap (preview button) | `rehearsals_enabled` OFF: the runner starts no new rehearsals once it next reads the flag. The button itself changes nothing in Flagsmith. |
| Assemble / Missions | rollouts (one run = one mission under one variant) |
| Time heist | the replay of one run |
| Endgame / the multiverse verdict | the experiment decision; each rollout ran in its own "universe" with its own variant |
| Completed / failed / unobserved | three separate counts: confirmed answers, confirmed errors, and requests with no observed outcome. Unobserved is never shown as a failure or a pass. |
| Threat level | 1 star per 10% of scheduled requests confirmed failed |

## Content wanted (pick one, comment on the board, open a PR)
- [ ] **A:** expose reducer output (recipe size before/after, verified repair) so the Soul stone shows real numbers.
- [ ] **A:** lane/namespace status for the Space stone.
- [ ] **B:** RunRecord export folder and first real `run_id` (see the board), so Missions and Time heist show measured runs.
- [ ] **B:** replay verdict summary per recipe for the Time stone.
- [ ] **C:** the C06 results payload shape so Endgame shows native Flagsmith statistics instead of the synthetic fixture.
- [ ] **C:** read-only current flag values (no keys in the browser) for the Mind stone.
- [ ] **Anyone:** more power mappings that stay accurate, e.g. Ant-Man for the reducer (shrinks a failure), Spider-sense for reconciliation (matches client and server records, flags unobserved requests), Iron Man for CI (automation that guards every change). Add the mapping here first, then the visual.
