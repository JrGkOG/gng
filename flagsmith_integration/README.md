# flagsmith_integration

Owner: C (Deepak). Status: **C02 policy adapter delivered (proposed contract v1)**. Everything
else in C's list (exposure proof against real Flagsmith, conversions, export) is still open.

## Install

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r flagsmith_integration/requirements-dev.txt   # runtime-only: requirements.txt
.venv/bin/python -m pytest -q tests/experiments                       # ~15 s; -m "not slow" skips the 10 s refresh test
```

## Use at preStop (for A)

```python
from flagsmith_integration.adapter import PolicyAdapter

adapter = PolicyAdapter.from_env()          # once, at pod start (fetches the document, then refreshes every 10 s)

# in the HTTP preStop handler (evaluate is local-only and fast; it logs the decision itself):
decision = adapter.evaluate("svc-short_api", {"workload_profile": "short_api"})
# SIGTERM handler consumes decision.mode / sleep_seconds / drain_seconds

# last step before exit, after the drain timers are already running:
await loop.run_in_executor(None, adapter.close)   # bounded: waits at most 2 s for queued exposures
```

`close(timeout_seconds=2.0)` is the only network call on the shutdown path. It is blocking (run it
off the aiohttp event loop) and bounded. Exposures not sent in time are lost and are logged by
the SDK. C05 owns reconciliation. Budget: sleep ≤ 15 s + drain ≤ 25 s + close ≤ 2 s fits the
50 s grace period.

Startup: `PolicyAdapter.local` blocks for the first document fetch with the SDK defaults (10 s
request timeout, 3 retries). If the API hangs this can take about 40 s, and A's readiness
should allow for it. If the fetch fails, `evaluate` falls back until a later 10 s refresh succeeds.

Every `evaluate` call logs one `policy_decision {json}` line: INFO for flag decisions, WARNING for
fallbacks. The key is never logged.

## Use from the runner (for B)

```python
decision = adapter.lookup(identity, traits)   # same PolicyDecision as evaluate, but never queues an exposure
gate = adapter.rehearsals_enabled()            # RehearsalGate(enabled, source, environment_revision, reason, checked_at)
if not gate.enabled:
    ...                                        # do not patch; gate.reason says why
```

- `lookup` applies the same rules and fallbacks as `evaluate`. Where `evaluate` would queue an
  exposure it reports `exposure="lookup_only"`; all other statuses are unchanged. Only the pod's
  preStop `evaluate` records the exposure, so each rollout counts once.
- `rehearsals_enabled` reads the environment-level `rehearsals_enabled` flag (its enabled state)
  from the locally refreshed document at call time, so it can be up to 10 s stale. It
  **fails closed**: `enabled=False` with reason `rehearsals_disabled`,
  `rehearsals_enabled_missing`, `local_environment_unavailable`,
  `no_flagsmith_configuration`, `local_init_error:<Err>` or `evaluation_error:<Err>`. It never
  raises, makes no network call, and logs one `rehearsal_gate {json}` line (WARNING when closed).

`from_env` picks, in order:

| Variable | Result |
|---|---|
| `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE` | offline evaluation from an environment-document JSON; no key, no network, no events |
| `FLAGSMITH_ENVIRONMENT_KEY` (`ser.` server key, from the K8s Secret) | local evaluation + exposure events. Optional `FLAGSMITH_API_URL`, `FLAGSMITH_EVENTS_API_URL` |
| neither | every call returns the control fallback, `fallback_reason="no_flagsmith_configuration"` |

`evaluate` never raises and never calls the network. With no usable local document it returns
the control fallback instead of letting the SDK silently call the remote API (10 s timeout).

If you override `FLAGSMITH_API_URL` (self-hosted or a fake), set `FLAGSMITH_EVENTS_API_URL` too.
Otherwise exposures go to Flagsmith cloud with that key (the adapter logs a warning).

## Decision fields

| Field | Values |
|---|---|
| `mode` | `none`, `prestop_sleep`, `sleep_then_drain`, `drain_then_exit` |
| `sleep_seconds`, `drain_seconds` | floats, clamped to 0–15 and 0–25; defaults 12 and 25 |
| `source` | `local`, `offline`, `fallback` |
| `environment_revision` | environment document `updated_at`, normalised to UTC ISO 8601 (`+00:00`), or null |
| `variant`, `experiment_id` | SDK variant key (`control` for the control arm) and experiment id, or null |
| `exposure` | `queued` (buffered, **not** delivery proof), `not_tracked_offline`, `not_in_experiment`, `flag_disabled`, `flag_missing`, `no_variant`, `skipped_fallback` (enrolled, but the served value was unusable so control was applied and **no** exposure was sent), `lookup_only` (from `lookup`: would have been queued), `not_evaluated` |
| `fallback_reason` | null, or e.g. `invalid_identity`, `invalid_traits`, `local_environment_unavailable`, `local_init_error:<Err>`, `offline_file_unavailable:<Err>`, `shutdown_mode_missing/disabled/unknown_value`, `evaluation_error:<Err>`, `no_flagsmith_configuration` |
| `warnings` | e.g. `sleep_clamped`, `drain_disabled`, `sleep_invalid`, `sleep_missing` |

An exposure is queued only for the arm that is actually applied. With `source="fallback"` from
a bad `shutdown_mode` value, the timing fields still come from valid timing flags; only
evaluation-wide fallbacks (bad input, no data, init error) use the 12 s / 25 s defaults. A
missing timing flag keeps the assigned mode and uses the default for that timing, with a
`*_missing` warning.

`none` is accepted from any environment (the plan says demo only). Keep it out of lab
environments in Flagsmith (C03).

Flags read (C03, proposed): `shutdown_mode` (multivariate, control value `prestop_sleep`),
`shutdown_sleep_seconds`, `shutdown_drain_seconds`.

## Fixtures (SYNTHETIC: never display as measured results)

- `fixtures/environment.lab-short.synthetic.json` is a hand-written environment document: equal
  thirds, control `prestop_sleep`, sleep 12, drain 25. It is the same document format the
  offline handler reads.
- `fixtures/policy_decisions.synthetic.json` holds expected adapter outputs for 12 lab
  identities plus fallbacks. Regenerate it with `.venv/bin/python -m flagsmith_integration.decision_fixture`.
  A test fails if it drifts.

## SDK facts verified against flagsmith 6.7.0 (tests in `tests/experiments/`)

Verified locally against the real SDK and a localhost fake of the API. **Not yet verified
against Flagsmith cloud.**

- Local evaluation needs a `ser.` server key. A client key fails at init (`ValueError`), which
  maps to the fallback.
- Startup fetches the document twice: once in `__init__`, then again when the poller starts.
  After that it refreshes every 10 s, and a flag change was observed in about 10.3 s.
- If a fetch fails, the SDK logs it and keeps no document. Without the adapter's guard,
  identity calls would go remote.
- `Flags.get_flag` raises `FlagsmithFeatureDoesNotExistError` for an absent feature when no
  `default_flag_handler` is set. The adapter maps that to "missing".
- `get_experiment_flag` queues `$flag_exposure` with `value=<variant key>`,
  `metadata={experiment_id, sdk_version}` and traits. The adapter sends that same payload
  itself through `track_exposure_event`, after validating the mode, so a value it rejects
  is never counted. It skips the exposure when the flag is
  missing or disabled, the identity is not in the experiment, or the flag has no variant.
- Exposure de-duplication happens client-side only within one flush (10 s). The next interval
  sends the exposure again, so unique-identity counting must happen server-side (C04).
- **`in_experiment` under local evaluation is copied from the document's feature-state
  metadata. It is not computed per identity.** C04 must check this against a real exported
  document.
- `track_event` sends the name verbatim (case-sensitive) and does no client-side de-dup
  (duplicates are ours to handle, C05). The `$` prefix is reserved. Batches POST to
  `<events_url>/v1/events` with `X-Environment-Key`. Events need `enable_events=True`.
- The event buffer drops the oldest events when full and drops batches the API rejects. A 500
  on the final attempt drops the batch. `flush()` waits with no timeout (up to ~12 s with
  retries). `close(timeout)` joins the worker with a timeout, which is why the adapter only
  exposes `close`. So `queued` means buffered, not delivered (C05 owns reconciliation).
- `_environment_updated_at` (the revision) is a private SDK attribute. Re-check it on any SDK
  upgrade.

## Conversions (C05, for B)

Durable, confirmed delivery of `zero_dropped_requests`. The design and plan are in
`design/2026-11-26-conversion-publisher-*.md`.

```python
from flagsmith_integration.conversions import ConversionPublisher

publisher = ConversionPublisher.from_env()   # at runner start; raises ValueError without FLAGSMITH_ENVIRONMENT_KEY
# pass it as B's hook: await deliver_conversion(identity, score, publisher)
disposition = await publisher(identity, "zero_dropped_requests")   # never raises
```

- **Disposition:** `{event_id, status, attempts, last_error}`. `status` is one of:
  - `delivered`: the events API accepted it;
  - `rejected`: permanently refused (the API's `rejected` list, a 4xx, or unserialisable
    traits);
  - `pending`: transient failure after 3 attempts, or a bad key (`auth_error`);
  - `duplicate_suppressed`: already delivered earlier, so nothing was sent.

  It is also logged as one `conversion_disposition {json}` line.
- **Outbox:** `artifacts/c05-outbox.jsonl` (git-ignored, append-only, fsynced). It survives
  restarts and never holds the key. Use one publisher process per outbox file.
- **Event identity:** `event_id = sha256(identifier + "\n" + event)`. One run is one identity,
  so each run converts at most once.
- **Recovery:** `python -m flagsmith_integration.conversions retry` resends pending
  conversions (it needs the key in the environment).
  `python -m flagsmith_integration.conversions reconcile` prints counts and IDs and needs no
  key. Both take `--outbox PATH`. Exit code 1 means something still needs attention.
- **At-least-once:** if Flagsmith accepted a conversion but the reply was lost, the event is
  sent again. That is harmless only if the Flagsmith metric for `zero_dropped_requests` counts
  **identities with at least one occurrence**. Check the metric type when creating it (C05/C06).
- **Payload:** the same shape the pinned SDK sends, with `metadata = {event_id, source:
  "dr-doom-c05"}` and the original timestamp kept across retries. It goes to
  `FLAGSMITH_EVENTS_API_URL` (default `https://events.api.flagsmith.com`) at `/v1/events`.
