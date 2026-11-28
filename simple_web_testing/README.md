# Simple Web Testing UI (Development / Testing Use Only)

> **FOR DEVELOPMENT & TESTING USE ONLY FOR NOW.**
> Standalone Neo-Brutalist testing interface and local feature-flag sandbox for Dr Doom.
> Lives in `simple_web_testing/` and does **not** touch `web/`, `api/`, or the root `Makefile`.

## What's Inside

1. **1. Feature Switches (`FeatureControlPanel.tsx` + `dev_server.py`)**
   - Plain-English 3-step explanation of Dr Doom.
   - Real manual kill switch (`rehearsals_enabled` ON/OFF) — turning it OFF blocks new runs with HTTP `409 gate_disabled`.
   - 4-way shutdown strategy switch (`none`, `prestop_sleep`, `drain_then_exit`, `sleep_then_drain`), profile selector (`long_requests` / `short_api`), and PreStop Sleep / Drain Timeout sliders.
   - One-click **Run Live Test** and **Compare All 4 Modes Side-by-Side** running Area A's real local aiohttp `SampleServiceController` (time-scaled, zero Flagsmith keys).
2. **2. Runs & Timeline (`RunsPanel.tsx`)**
   - Big plain-English verdict banner (*All Saved* vs *Requests Dropped* vs *Incomplete*), 4 simple metric cards, visual request-vs-rollout bar, and collapsible engineering tables (`<details>`).
3. **3. Experiment Results (`ResultsPanel.tsx`)**
   - Plain-English glossary explaining Zero-Drop Rate, Win Probability, Over-60 s Guardrail, SRM, and Exclusions, paired with visual strategy cards and a collapsible 14-column C06 §7 breakdown.
4. **4. How It Works & API (`SystemGuidePanel.tsx`)**
   - Plain-English architecture overview, live `:8000` & `:8001` health diagnostics, `POST /api/v1/runs` `501` probe, and copy-paste commands.

## How to Run Locally

Terminal 1 (shared FastAPI v1 backend on `:8000`):

```sh
make api
```

Terminal 2 (Neo-Brutalist UI on `:5174` + local manual feature-switch bridge on `:8001`):

```sh
make -C simple_web_testing simpleUI
```

Open `http://localhost:5174/`.

## Tests & Build

```sh
make -C simple_web_testing test
make -C simple_web_testing build
```

## Security Invariant

No Flagsmith keys ever enter browser code, git, or logs. Manual switch state and sandbox runs live only under git-ignored `artifacts/dev_sandbox/`.
