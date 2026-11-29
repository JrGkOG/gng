# Simple Web Testing UI (Development / Testing Use Only)

> **FOR DEVELOPMENT & TESTING USE ONLY FOR NOW.**
> Standalone **Obsidian Telemetry** testing interface and local feature-flag sandbox for Dr Doom.
> Lives in `simple_web_testing/` and does **not** touch `web/`, `api/`, or the root `Makefile`.

## What's Inside

1. **Welcome Page (`WelcomePage.tsx`)**
   - Full-viewport Obsidian blueprint launch screen featuring the interactive HTTP request particle canvas, ticking pod drain countdown, hexagonal pod emblem, live telemetry ticker backed strictly by real loaded runs, illustrative pod-demise race diagram, 4-stage pipeline, interactive 3-strategy cards (each able to jump directly into Feature Switches with that strategy preselected), and Flagsmith Track 01 overview.
   - Clicking **ENTER THE ENGINE ->** (or pressing `Enter`) smoothly transitions into the dashboard via the View Transitions API (`document.startViewTransition` with graceful fallback and programmatic focus routing). Clicking the **Dr Doom** brand block in the sidebar returns to the Welcome Page anytime.
2. **Feature Switches (`FeatureControlPanel.tsx` + `dev_server.py`)**
   - Real manual kill switch (`rehearsals_enabled` ON/OFF) — turning it OFF blocks single, 4-mode, and batch runs with HTTP `409 gate_disabled`.
   - 4-way shutdown strategy switch (`none`, `prestop_sleep`, `drain_then_exit`, `sleep_then_drain`), profile selector (`long_requests` / `short_api`), and PreStop Sleep / Drain Timeout sliders.
   - Adjustable **Synthetic Users & Virtual Load** controls (`4–100` virtual users/requests, `1–64` concurrent HTTP/1.1 sockets, `0–80%` slow-job mix, plus quick presets) and a **Multi-Identity Traffic Split Simulator** (`POST /dev-api/simulate-batch` for `3–15` distinct synthetic identities across all 3 experiment arms, using sandbox seed range `900001+`).
   - One-click **Run Live Rollout** and **Compare All 4 Modes Side-by-Side** running Area A's real local aiohttp `SampleServiceController` (time-scaled, zero Flagsmith keys).
   - **Real Kubernetes (`kind`) Rollout & Auto-Sync (`POST /dev-api/kind-rehearse`):** Runs the real `doom rehearse` CLI against `kind-dr-doom` using the selected strategy and traffic profile, validates the resulting measured (`synthetic: false`) `RunRecord`, and automatically publishes it into `artifacts/demo/runs/` so `make api` (`:8000`) and the main `web/` UI (`:5173`) update live. (Time-scaled `synthetic: true` sandbox runs never enter `artifacts/demo/runs/`.)
3. **Runs List (`RunsListPanel.tsx`)**
   - 4 Obsidian Telemetry KPI blocks (Total Runs Loaded, Zero-Drop Pass Rate, Request Survival, Worst Single-Run Drop), strategy/source filters, search, and 2-column run telemetry cards.
4. **Run Detail (`RunDetailPanel.tsx`)**
   - 6-up telemetry metric strip, plain-English verdict banner, Pod Orchestration Status, synchronized Rollout & Request Gantt Timeline, clickable In-Flight Request Status Glyphs with an inline Request Inspector, and collapsible engineering disclosures (`<details>`).
5. **Strategy Results (`ResultsPanel.tsx`)**
   - Plain-English guardrail glossary, winner/decision hero banner, 3-column strategy comparison cards with shutdown phase chips, and a collapsible 14-column C06 §7 statistical & exclusions breakdown.
6. **System & API (`SystemGuidePanel.tsx`)**
   - Plain-English architecture overview, live `:8000` & `:8001` endpoint telemetry, `POST /api/v1/runs` `501` read-only contract check, team areas matrix, and copy-paste local commands.

## How to Run Locally

Terminal 1 (shared FastAPI v1 backend on `:8000`):

```sh
make api
```

Terminal 2 (Obsidian Telemetry UI on `:5174` + local manual feature-switch bridge on `:8001`):

```sh
make -C simple_web_testing simpleUI
```

Open `http://localhost:5174/`.

## Tests & Build

```sh
make -C simple_web_testing test
make -C simple_web_testing build
```

> Note: `simple_web_testing/test_dev_server.py` lives inside `simple_web_testing/` (outside `tests/`) to keep this dev-only sandbox isolated, so root `make test` does not run it. Use `make -C simple_web_testing test` to run both Vitest and `test_dev_server.py`.

## Evidence & Security Invariants

- All local sandbox runs exported by `dev_server.py` are strictly marked `"synthetic": true` (and carry `dev_sandbox_manual_switch` in `exclusions`) because they run against an in-process time-scaled `sample_service` rather than a measured `kind` Deployment rollout.
- No Flagsmith keys ever enter browser code, git, or logs. Manual switch state and sandbox runs live only under git-ignored `artifacts/dev_sandbox/`.
