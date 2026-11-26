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
| `prestop_sleep` | Experiment control | Sleeps `effective_prestop_sleep_seconds` (default 12 s) while serving (leaves HTTP/1.1 keep-alive untouched) | Exits immediately on `SIGTERM` without draining |
| `sleep_then_drain` | Experiment arm | Sets `closing_keepalive=True` so `/work` responses send `Connection: close` during `prestop_sleep` (shedding pooled client sockets cleanly onto the new pod before `SIGTERM`), while continuing to accept/complete propagation-window traffic | Fails `/readyz`, stops accepting, closes remaining idle keep-alive sockets, sends `Connection: close`, drains up to `drain_timeout_seconds` (default 25 s) |
| `drain_then_exit` | Experiment arm | Sets `closing_keepalive=True` and returns immediately (0 s sleep; never hides remote latency) | Immediately fails `/readyz`, stops accepting, closes idle keep-alive sockets, sends `Connection: close`, drains up to `drain_timeout_seconds` |

## Policy evaluation (`A03`, `A07`–`A09`)

- At pod start the service loads C's adapter, `flagsmith_integration.adapter.PolicyAdapter.from_env()` (merged on `main` via PR #6 at `8c582c8`). It starts the 10 s environment refresh but evaluates nothing. Forced `none` demo and `replay` runs (`FORCE_MODE` set) skip Flagsmith SDK initialization entirely.
- `/lifecycle/prestop` calls `evaluate(identity, traits)` once; SIGTERM uses that decision. Before exit the service calls the adapter's bounded `close(2.0)` off the event loop to flush queued `$flag_exposure` events and records `policy_flush_duration_ms` / `policy_flush_error` on `process_exiting`.
- Inputs: `FLAGSMITH_ENVIRONMENT_KEY` (server key starting with `ser.` from the Kubernetes Secret, sourced from Jayaram's main team Flagsmith org) for lab/demo, or `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE` (Flagsmith environment document) for offline runs. Both are read by C's adapter.
- Any failure (including `local_init_error:*`, `offline_file_unavailable:*`, `local_environment_unavailable`, `no_flagsmith_configuration`, `c_adapter_dependency_missing:flagsmith`) falls back to `prestop_sleep` 12 s / 25 s and records `fallback_reason` in `shutdown_mode_applied` (which B's `runner.sample_service.collect_service_evidence` records as `shutdown_mode_fallback`).
- `OfflineFixturePolicyAdapter` is **dev/test only**: a simple JSON format used when `OFFLINE_FIXTURE_PATH` is set and C's adapter is not installed. It is never used for `lab` runs or set in pod manifests, and its decisions are labelled `evaluation_source="dev_fixture_not_sdk"`.
- Logging: stdout carries only JSONL evidence. C's `policy_decision {json}` lines go to stderr at INFO.

## Evidence (stdout JSONL)

One JSON object per line with `schema_version`, `event`, `timestamp_utc`, `offset_ms`, `pod_uid`, `pod_name`, `namespace`, `run_id`, `identity`, `run_context`. The observer must **follow** each pod's logs while it runs: once Kubernetes deletes an old pod its logs are gone. See `deploy.adapter.KubernetesDeploymentAdapter.follow_pod_evidence`.

## Building the image

`deploy/build_image.sh` builds from the repo root with `sample_service/Dockerfile`. [Dockerfile.dockerignore](Dockerfile.dockerignore) limits the build context to `sample_service/` and `flagsmith_integration/`, so `.env` (the Flagsmith key), `.venv` and `.git` are never sent to Docker.

## Fixtures (`sample_service/fixtures/`)

All fixtures are synthetic; never display them as measured results.

- [pod-log.example.jsonl](fixtures/pod-log.example.jsonl) — A full `drain_then_exit` lifecycle (two requests, preStop, SIGTERM, drain, exit), generated from a real local run through C's adapter in offline mode. Each line carries `"synthetic": true`; real pod lines do not.
- [policy-decision.example.json](fixtures/policy-decision.example.json) — A `PolicyDecision` produced through C's adapter for identity `lab-short-0001`.
- [policy-offline.example.json](fixtures/policy-offline.example.json) — Input for the dev-only `OfflineFixturePolicyAdapter` (not a Flagsmith environment document).
