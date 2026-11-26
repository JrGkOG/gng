# tests/service

Owner: **Person A — Praneeth (`@PraneethUday`)**

Service, policy, keep-alive, manifest, Secret isolation, and Gate 1 / Gate 1b rehearsal verification (`A01`–`A13`).

- `test_policy_and_clamping.py` — Startup non-evaluation (`A03`), `[0, 15]` / `[0, 25]` clamping (`A04`), unavailable-cache fallback (`A07`), bounded `<= 2 s` remote fallback & sleep accounting (`A08`), `FORCE_MODE` lab rejection & offline fixture refresh (`A09`).
- `test_shutdown_modes_and_keepalive.py` — Live HTTP/1.1 acceptance tests across all 4 modes (`none`, `prestop_sleep`, `sleep_then_drain`, `drain_then_exit`), pooled vs non-pooled `Connection: close` and idle keep-alive socket closing (`A06`), drain deadline enforcement (`A04`/`A10`), and live flag-flip proof (`A03`/`A12`).
- `test_policy_and_clamping.py` (adapter loading) — the dev-only fixture adapter is labelled `dev_fixture_not_sdk`, is never used for `lab`, ignores `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE`, and a missing SDK dependency is named in `fallback_reason` (`A07`, `A09`).
- `test_deploy_and_manifests.py` — Deployment invariants (`replicas=1`, `maxSurge=1`, `maxUnavailable=0`, `grace=50s`), runtime `.env` Secret injection, `lane-1..4` adapter, optional `OwnImageContract` (`A05`, `A11`, `A13`), live log following for B, pods never pointed at the dev fixture, and the pod-log fixture carrying every field B reconciles.
- `rehearse_local.py` — Standalone Gate 1 & Gate 1b local rehearsal proof runner (`A12`).
- `rehearse_kind.py` — Gate 1 service-half rehearsal on a real kind cluster (`A05`, `A10`–`A12`): deploys through `deploy.adapter`, sends traffic from an in-cluster client pod through the ClusterIP Service, follows the old pod's evidence live, times the rollout and reconciles client outcomes with server evidence. Not collected by pytest; needs `deploy/kind_setup.sh` and `deploy/build_image.sh` first. Writes to `artifacts/`.
