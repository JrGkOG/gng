# sample_service

Owner: **Person A — Praneeth (`@PraneethUday`)**

Python 3.12 + `aiohttp==3.14.5` workload service with shutdown-time Flagsmith policy evaluation, four distinct shutdown strategies, HTTP/1.1 keep-alive drain control, bounded fallbacks, and structured JSONL lifecycle evidence (`A01`–`A04`, `A06`–`A10`).

## Endpoints

- `GET /healthz` — Liveness probe (`200 OK` while process is alive).
- `GET /readyz` — Readiness probe (`200 OK` when ready; `503 Service Unavailable` once draining/shutting down).
- `GET|POST /work?duration_ms=200` (or `/work/{duration_ms}`) — Simulated workload endpoint accepting `X-Request-ID`, returning `X-Pod-UID`, `X-Request-ID`, and setting `Connection: close` during drain (`A06`).
- `GET|POST /lifecycle/prestop` — Kubernetes HTTP `preStop` hook; evaluates `shutdown_mode` and timings **at shutdown time, never at startup** (`A03`).
- `GET /lifecycle/evidence` — Diagnostic snapshot of current readiness, drain state, applied policy decision, and buffered JSONL events.

## Four Shutdown Modes (`A02`)

| Mode | Role | `preStop` behavior | `SIGTERM` behavior |
|---|---|---|---|
| `none` | Demo baseline only (never in `lab`) | Returns immediately (0 s sleep) | Aborts active connections and exits immediately |
| `prestop_sleep` | Experiment control | Sleeps `effective_prestop_sleep_seconds` (default 12 s) while serving | Exits immediately on `SIGTERM` without draining |
| `sleep_then_drain` | Experiment arm | Sleeps `effective_prestop_sleep_seconds` while serving | Fails `/readyz`, stops accepting, closes idle keep-alive sockets, sends `Connection: close`, drains up to `drain_timeout_seconds` (default 25 s) |
| `drain_then_exit` | Experiment arm | Returns immediately (0 s sleep; never hides remote latency) | Immediately fails `/readyz`, stops accepting, closes idle keep-alive sockets, sends `Connection: close`, drains up to `drain_timeout_seconds` |

## Fixtures (`sample_service/fixtures/`)

- [policy-offline.example.json](fixtures/policy-offline.example.json) — Synthetic offline Flagsmith environment fixture (`synthetic: true`).
- [policy-decision.example.json](fixtures/policy-decision.example.json) — Synthetic `PolicyDecision` output example (`synthetic: true`).
