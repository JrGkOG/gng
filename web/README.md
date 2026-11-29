# Dr Doom Web UI

Obsidian Telemetry v2 frontend + Stitch Blueprint Welcome Page for Dr Doom.

## Contract & Scope
- Strictly **read-only** against the FastAPI v1 backend on `:8000` (`GET /health`, `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}`, `GET /api/v1/results`). `POST /api/v1/runs` remains `501 start_not_wired`.
- Zero Flagsmith keys in browser code.
- Preserves measured vs synthetic fixture badges, separate `completed`/`failed`/`unobserved` counts, measured pod cutover timelines, and C06 §7 exclusion/provenance reporting.
- Leaves a dedicated `flagsmithSlot` mount point at the top of `RunsListPanel.tsx` for Area D's upcoming `FlagsmithLivePanel.tsx`.

## Local Usage
```sh
make api
make web
```

Open http://localhost:5173/ (Vite proxies `/api` and `/health` to `DR_DOOM_API`, default `http://127.0.0.1:8000`).

## Build & Test
```sh
cd web && npm test
cd web && npm run build
```
