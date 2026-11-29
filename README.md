# Dr Doom

Dr Doom is a local Kubernetes pod-shutdown experimentation, telemetry, and deterministic replay engine. It rehearses rolling pod replacements on `kind` under simulated HTTP/1.1 traffic, compares graceful shutdown strategies dynamically through Flagsmith, exports reconciled client-and-pod evidence, and reduces failing rollouts into deterministic CI regression tests.

## Why Dr Doom Exists

When Kubernetes replaces a running pod during a deployment rollout, `SIGTERM` delivery and `EndpointSlice` / `kube-proxy` deregistration occur asynchronously. If an application exits immediately or relies on an unverified `preStop` sleep without draining keep-alive sockets and active requests, live callers see `connection_reset`, `connection_refused`, or HTTP `502` errors.

Dr Doom turns pod termination from guesswork into a four-step engineering workflow:

1. **Rehearse** — Replace a real pod on a local `kind` cluster under deterministic HTTP/1.1 traffic and reconcile client observations with pod lifecycle logs.
2. **Experiment** — Evaluate shutdown strategies at `preStop` through Flagsmith local evaluation (never at pod startup) and measure both zero-dropped-request reliability and 60-second handoff compliance.
3. **Roll Out** — Promote a verified shutdown policy through Flagsmith without rebuilding the container image, protected by a fail-closed kill switch (`rehearsals_enabled`).
4. **Keep the Test** — Shrink a failing rollout through bounded delta reduction into a compact, deterministic YAML recipe that runs offline in CI with zero cloud credentials.

## Shutdown Strategies and Workloads

| Strategy | Flag Value | Behavior |
|---|---|---|
| Immediate Exit | `none` | Exits immediately on `SIGTERM` with no `preStop` pause and no request draining (broken baseline). |
| Pre-Stop Sleep Only | `prestop_sleep` | Pauses during `preStop` so `kube-proxy` stops routing new traffic, then exits on `SIGTERM` without draining long in-flight work (control). |
| Immediate Graceful Drain | `drain_then_exit` | Skips `preStop` sleep, stops accepting new connections on `SIGTERM`, and drains already-running requests (risks late-arrival resets). |
| Coordinated Sleep & Drain | `sleep_then_drain` | Waits during `preStop` for endpoint propagation, signals `Connection: close` to shed HTTP/1.1 keep-alive connections, and drains all active requests within the pod grace budget. |

Workloads evaluated under frozen HTTP/1.1 client settings:

- `short_api` — Short API calls (`150-450 ms`) testing endpoint propagation lag and burst resets.
- `long_requests` — Mixed traffic including long-running jobs (up to `20 s`) testing keep-alive shedding and active-request drain behavior inside the bounded 50 s pod grace budget (`12 s` preStop + `25 s` drain + `13 s` margin).

## Prerequisites

- Docker (running)
- `kind` and `kubectl`
- Python 3.12 via [uv](https://docs.astral.sh/uv/)
- Node.js 20+ and npm

Verify local tooling with:

```bash
./deploy/check_prereqs.sh
```

## Quick Start

```bash
make setup
make test
make demo-offline
make api
make web
```

Target summary:

| Target | Purpose |
|---|---|
| `make setup` | Creates `.venv` (Python 3.12 via `uv`), installs pinned Python dependencies, installs the `doom` CLI in editable mode, and runs `npm ci` in `web/`. |
| `make test` | Runs all Python unit/integration suites under `tests/` and the `web/` Vitest suite. |
| `make check` | Validates repository layout, metadata contracts, and shell scripts. |
| `make demo-offline` | Creates the local `kind` cluster (`dr-doom`), builds and loads `dr-doom-sample:local`, runs the offline ClusterIP smoke test and one `doom rehearse` run into `artifacts/demo/runs/`, requiring no Flagsmith key. |
| `make api` | Starts the read-only FastAPI v1 evidence server on `http://127.0.0.1:8000` (automatically serves `artifacts/demo/runs/` when populated, otherwise falls back to `runner/fixtures/`). |
| `make web` | Starts the main Obsidian Telemetry v2 dashboard on `http://localhost:5173` (proxying `/api` and `/health` to `:8000`). |
| `make demo-down` | Deletes the local `dr-doom` `kind` cluster. |

To load a pre-built CI sample image tarball instead of building locally:

```bash
make demo-offline IMAGE_TAR=path/to/sample-image.tar.gz
```

For live Flagsmith runs, create a git-ignored `.env` containing `FLAGSMITH_MANAGEMENT_API_KEY` and run `make demo` (which provisions Flagsmith resources via `scripts/bootstrap_flagsmith.py` and writes `FLAGSMITH_ENVIRONMENT_KEY` to `.env`). Flagsmith keys are never committed to Git, logged in artifacts, or exposed to browser code.

## The `doom` CLI

`make setup` installs `.venv/bin/doom` (also runnable via `.venv/bin/python -m doom`).

| Command | Description |
|---|---|
| `doom inspect` | Read-only (`GET`-only, no Flagsmith key) check of a Deployment and Service covering replicas, rollout strategy, readiness probes, `preStop` hooks, grace period, and selector matching. Supports `--json` (`doom.inspect/v1`) and `--fail-on error`. |
| `doom rehearse` | Executes a real local `kind` pod rollout under deterministic HTTP/1.1 traffic and exports reconciled evidence (`evidence.json`, `run-record-*.json`, and `recipe.yaml` on failure). |
| `doom compare` | Runs or summarizes a frozen multivariate Flagsmith comparison campaign across shutdown strategies and publishes conversion receipts. |
| `doom replay` | Reproduces a recorded failure recipe offline on local `kind` (and in GitHub Actions CI with zero cloud keys) and verifies a candidate repair mode across consecutive trials. |
| `doom watch` | Passively observes an externally triggered rollout and records lifecycle evidence. |

### Common CLI Examples

Inspect a deployment configuration (read-only):

```bash
.venv/bin/doom inspect --context kind-dr-doom -n lane-1 -d sample-run1 -s svc-run1
.venv/bin/doom inspect --context kind-dr-doom -n lane-1 -d sample-run1 -s svc-run1 --json
.venv/bin/doom inspect --context kind-dr-doom -n lane-1 -d sample-run1 --fail-on error
```

Run an offline `kind` rehearsal with a specific shutdown strategy and workload:

```bash
.venv/bin/python -m doom rehearse \
  --context kind-dr-doom \
  --profile long_requests \
  --mode sleep_then_drain \
  --seed 1 \
  --image dr-doom-sample:local \
  --out artifacts/demo/run-sleep-then-drain
```

Valid `--mode` values: `none`, `prestop_sleep`, `drain_then_exit`, `sleep_then_drain`.
Valid `--profile` values: `short_api`, `long_requests`.

Copy measured run records into `artifacts/demo/runs/` to view them in the main dashboard:

```bash
mkdir -p artifacts/demo/runs && cp artifacts/demo/run-*/run-record-*.json artifacts/demo/runs/
```

Exit codes for `doom inspect`: `0` success, `1` a `--fail-on` threshold failed, `2` usage or kubeconfig error, `3` forbidden (missing RBAC `get`), `4` object not found.
Exit codes for `doom rehearse`: `0` pass (zero drops), `1` fail (observed dropped requests), `2` inconclusive or CLI error.

## Web Interfaces

Dr Doom includes two clearly separated web interfaces serving distinct roles:

| Interface | Location | Command & URL | Role & Data Scope |
|---|---|---|---|
| **Main Read-Only Dashboard** | `web/` | `make web` (`http://localhost:5173`) | Primary presentation and evidence viewer. Strictly read-only against `make api` (`:8000`, `POST /api/v1/runs` returns `501`). Displays measured `kind` rollouts, per-request timelines, C06 experiment verdicts, and explicit `MEASURED` vs `SYNTHETIC FIXTURE` labeling. |
| **Local Interactive Testing Console** | `simple_web_testing/` | `make -C simple_web_testing simpleUI` (`http://localhost:5174`) | Standalone development and interactive testing console (`:5174` UI + `:8001` control bridge). Used for rapid strategy experimentation, synthetic load tuning, and one-click real `kind` rollout automation without modifying `api/` or `web/`. |

### 1. Main Read-Only Dashboard (`web/` on `:5173`)

The main dashboard is built with React, TypeScript, and Vite in the Obsidian Telemetry v2 design system:

- **Welcome Page** — Blueprint entry screen with live `/api/v1/runs` ticker, termination lifecycle overview, and smooth View Transitions entry into the console.
- **Rollout Runs** — Spotlights the best-performing strategy across loaded runs, provides plain-English strategy and evidence filters (`Measured Only` vs `Synthetic Fixtures`), and lists every recorded rollout with completion, failure, and unobserved counts kept strictly separate.
- **Run Lifecycle** — Full measured pod cutover inspector: terminating vs replacement ReplicaTargets, 60-second handoff guardrail verification, applied-vs-assigned mode check, synchronized Gantt timeline, clickable request matrix, request inspector, chronological trace stream, and raw `RunRecord` v1 JSON export.
- **Strategy Benchmarks** — Displays C06 section 7 experiment verdicts from `GET /api/v1/results` across environments (`lab-long` and `lab-short`), Sample Ratio Mismatch (SRM) status, win probabilities, lift intervals, 5-category exclusion counts, and a full cross-strategy loaded-run breakdown.
- **System & API** — Live `:8000` health telemetry and interactive verification that `POST /api/v1/runs` enforces HTTP `501` read-only protection.

To display scored `doom compare` results in the main dashboard:

```bash
.venv/bin/python -m api.dr_doom_api.results_export path/to/campaign \
  --empty lab-long=long_requests \
  --decisions decisions.json \
  --out artifacts/results.json
DR_DOOM_RESULTS_FILE=artifacts/results.json make api
```

If native statistics or scored decisions are unavailable, the UI reports them as `not reported` or `insufficient_sample` rather than fabricating numbers.

### 2. Local Interactive Testing Console (`simple_web_testing/` on `:5174`)

Use `simple_web_testing/` during local development or live interactive walkthroughs when you want to adjust shutdown parameters, test the kill switch, or trigger rollouts directly from a browser:

```bash
make api
make -C simple_web_testing simpleUI
```

It provides two isolated execution paths through its local bridge (`simple_web_testing/dev_server.py` on `:8001`, zero Flagsmith keys):

1. **Fast Time-Scaled Local Sandbox (`synthetic: true`):**
   - Interactive kill switch (`rehearsals_enabled`, returning HTTP `409 gate_disabled` when OFF), 4-way shutdown strategy switcher, Pre-Stop Sleep (`0-15 s`) and Drain Timeout (`0-25 s`) sliders, and traffic profile switcher.
   - Adjustable synthetic user load (`4-100` virtual HTTP/1.1 users, `1-64` concurrent sockets, `0-80%` slow-job mix, plus presets).
   - One-click **Run Live Rollout**, **Compare All 4 Modes Side-by-Side**, and **Multi-Identity Traffic Split Simulator** (`POST /dev-api/simulate-batch` across 3-15 virtual identities and all 3 experiment arms) running Area A's real `aiohttp` `SampleServiceController` locally at `0.05x` time scale (~1-2 s per run).
   - All sandbox runs are strictly tagged `"synthetic": true`, stored under git-ignored `artifacts/dev_sandbox/`, and never written into `artifacts/demo/runs/`.
2. **Automated Real Kubernetes (`kind`) Rollout & Sync to `:5173` (`POST /dev-api/kind-rehearse`):**
   - From **Feature Switches**, select a strategy, traffic profile, and seed, then click **Run on kind** to execute the real `python -m doom rehearse` CLI against `kind-dr-doom` (~30-90 s real 1x rollout with a live elapsed progress timer).
   - Validates the resulting `RunRecord` v1 payload, enforces `synthetic: false`, and atomically publishes it into `artifacts/demo/runs/` so `make api` (`:8000`) and the main `web/` dashboard (`:5173`) update live.

Run `simple_web_testing/` tests and production build independently with:

```bash
make -C simple_web_testing test
make -C simple_web_testing build
```

## Repository Structure

| Path | Description |
|---|---|
| `sample_service/` | `aiohttp` HTTP/1.1 service implementing all 4 shutdown modes, `Connection: close` keep-alive shedding, `/lifecycle/prestop`, and structured JSONL pod evidence logging. |
| `deploy/` | Docker image build script (`build_image.sh`), `kind` cluster config, Kubernetes Deployment/Service adapter, and live Flagsmith secret injection. |
| `runner/` | Deterministic HTTP/1.1 traffic driver, dual rollout/guardrail clocks, SQLite evidence ledger, `doom rehearse`, `doom watch`, and `kind_smoke` CI runner. |
| `reducer/` | Bounded delta reduction engine, `doom replay` CLI, and shared-clock Kubernetes replay bridge. |
| `flagsmith_integration/` | Local-evaluation Flagsmith policy adapter, fail-closed `rehearsals_enabled` stop gate, and durable conversion outbox (`zero_dropped_requests`, `handoff_within_60_seconds`). |
| `experiments/` | Frozen experiment protocols (`PROTOCOL.md`), `doom compare` orchestration, and drain-budget analysis. |
| `export/` | Recipe and regression artifact exporters. |
| `api/` | Read-only FastAPI v1 server (`:8000`) serving validated `RunRecord` and C06 `Results` payloads, plus `results_export`. |
| `web/` | Main Obsidian Telemetry v2 React/TypeScript/Vite frontend (`:5173`, strictly read-only against `/api/v1/*`). |
| `simple_web_testing/` | Standalone local interactive testing console (`:5174`) and `:8001` dev bridge (time-scaled sandbox + automated real `kind` rollout publisher). |
| `doom/` | Shared `doom` CLI dispatcher and `doom inspect`. |
| `contracts/` | Versioned cross-component interface specs (`INTERFACES.md`) and contract fixtures. |
| `tests/` | Python unit and integration test suites (`service/`, `reducer/`, `runner/`, `experiments/`, `api/`, `cli/`). |

## Technology Stack

- **Backend & Cluster Tooling:** Python 3.12, `aiohttp`, FastAPI, `httpx`, Pydantic v2, SQLite, official Kubernetes Python client, Flagsmith Python SDK.
- **Frontend:** React 19, TypeScript 5.9, Vite 7, Vitest.
- **Infrastructure & CI:** Docker, `kind`, `kubectl`, GitHub Actions (including automated offline `kind` rollout and `doom replay` CI verification with zero cloud keys).

## Limitations

- Targets the bundled `sample_service` HTTP/1.1 workload rather than arbitrary third-party applications.
- Local `kind` `kube-proxy` load balancing differs from managed cloud load balancers; measurements isolate pod shutdown ordering rather than cloud-specific ingress behavior.
- Concurrent lanes share a single `kind` node, so local CPU contention can influence absolute timings.
- Traffic is deterministically simulated rather than live production user traffic.
- Delta reduction is bounded for speed, so exported failing recipes are compact rather than guaranteed globally minimal.
- Passing local rehearsals is a regression check, not a production zero-downtime guarantee.

## Contributors

| Name | GitHub | Focus Areas |
|---|---|---|
| Karthik G | [@JrGkOG](https://github.com/JrGkOG) | Project lead; runner, traffic generator, evidence ledger, replay engine, experiment execution |
| Praneeth U | [@PraneethUday](https://github.com/PraneethUday) | Sample service, Kubernetes deployment adapter, Docker image, bounded reducer, `doom replay`, Obsidian Telemetry UI and local testing console |
| Deepak | [@deeepak-17](https://github.com/deeepak-17) | Flagsmith integration, experiment protocols, statistical scoring, bootstrap, CI export |
| J. S. Sri Jayaram | [@JSSriJayaram](https://github.com/JSSriJayaram) | Read-only FastAPI v1 server, main web UI architecture, `doom` CLI dispatcher, packaging, contracts and documentation |
