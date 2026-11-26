# Scope (D08)

Dr Doom follows the v3 local demo scope. Anything below that is not in scope does not get built, even if there is time left.

## In scope

- A sample aiohttp service on a local kind cluster, one replica per scored Deployment (`maxSurge: 1`, `maxUnavailable: 0`, grace 50 s, sleep 12 s, drain 25 s).
- Shutdown strategy chosen at preStop through Flagsmith (`shutdown_mode`, `shutdown_sleep_seconds`, `shutdown_drain_seconds`), with a safe `prestop_sleep` fallback.
- Simulated traffic, an evidence ledger, replay, a bounded reducer, and a CI regression recipe.
- A local API and UI that show runs, timelines and results, with simulated, offline, lab and demo data always labelled.

## Out of scope

- Hosted sandbox, job queue, TLS, quotas.
- User accounts, private sessions, feedback forms.
- A runner that operates on the user's own cluster.
- A/B tests of the UI itself.
- Reviving the earlier hosted-feedback idea.

## Optional, never blocking

- A13: own-image adapter (A).
- C14: Discord notification (C).

These have owners but start only after the core gates in `docs/GATES.md` pass.
