# Simple Web Testing UI (`simple_web_testing/`)

> **Development & Testing Use Only (for now).**
> This is an alternate, lightweight **Neo-Brutalist** developer dashboard created in a separate directory so Jayaram's Doomsday-themed UI in `web/` remains untouched. It connects to the exact same read-only FastAPI v1 backend (`api/dr_doom_api/app.py` on `:8000`).

## Why This Exists

- **Clean, unembellished metric inspection:** Displays every field from `GET /health`, `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}`, and `GET /api/v1/results` with high-contrast Neo-Brutalist cards and responsive semantic tables (zero 3D/Three.js overhead).
- **Truthful evidence separation:** Always distinguishes `scheduled`, `completed`, `failed`, and `unobserved` requests, displays both rollout clocks (Deployment completion vs. Primary Guardrail clock `<= 60 s`), flags `assigned_mode` vs. `applied_mode` mismatches, labels `synthetic: true` fixtures prominently, and shows all 5 C06 exclusion categories.
- **Built-in developer guide:** Includes a **What We Built & Guide** tab explaining everything implemented across Areas A, B, C, and D, the 4 shutdown modes, metric formulas, and local commands.

## Quick Start

1. Start the shared FastAPI backend (Terminal 1):
   ```bash
   make api
   ```
   *(Or run `make demo-offline` first to generate a measured `kind` `RunRecord` in `artifacts/demo/runs/`.)*

2. Start the Simple Testing UI (Terminal 2):
   ```bash
   make -C simple_web_testing simpleUI
   ```
   Opens on **http://localhost:5174** (proxying `/api` and `/health` to `http://127.0.0.1:8000`, so it can run side-by-side with `web/` on `:5173`).

## Makefile Targets (`simple_web_testing/Makefile`)

- `make -C simple_web_testing setup` — Install npm dependencies
- `make -C simple_web_testing simpleUI` — Start Vite dev server on `:5174` (override with `PORT=5175 API_URL=http://127.0.0.1:8000`)
- `make -C simple_web_testing test` — Run Vitest unit tests (`src/api.test.ts`)
- `make -C simple_web_testing build` — Type-check (`tsc -p .`) and build production bundle (`vite build`)
- `make -C simple_web_testing api` — Convenience wrapper to launch the shared FastAPI backend on `:8000`

## Components

- `src/components/TopBar.tsx` — Dev/Testing + `SIMULATED TRAFFIC` banner, live `/health` status pill, auto-poll toggle (3 s), manual Refresh, and keyboard-accessible single-row tablist.
- `src/components/OverviewPanel.tsx` — Aggregate KPI strip, runs table, and live FastAPI endpoint diagnostics (including a `POST /api/v1/runs` `501 start_not_wired` contract check).
- `src/components/RunsPanel.tsx` — Run selector, assigned vs. applied mode check, dual rollout clocks (B06), frozen HTTP/1.1 `ClientSettings`, observed latency percentiles (`min`/`p50`/`p95`/`max`), visual rollout/request span strip, filterable per-request table, pod/endpoint lifecycle table, chronological timeline, and raw JSON inspector/download.
- `src/components/ResultsPanel.tsx` — Full C06 §7 (`c06-v1` and `c06-v1-fallback`) results cards, SRM & decision badges, pairwise provenance, zero-drop conversion bars, and 14-column per-arm metrics + 5-category exclusions table.
- `src/components/SystemGuidePanel.tsx` — Plain-English explanation of the full Dr Doom architecture, all 4 shutdown modes, Areas A–D status, metric rules, and CLI commands.
