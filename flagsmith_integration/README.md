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

# in the HTTP preStop handler:
decision = adapter.evaluate("svc-short_api", {"workload_profile": "short_api"})
log(decision.to_dict())                     # identity, mode, values, source, revision, exposure
adapter.flush_events()                      # send the exposure before the pod exits
# SIGTERM handler consumes decision.mode / sleep_seconds / drain_seconds
```

`from_env` picks, in order:

| Variable | Result |
|---|---|
| `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE` | offline evaluation from an environment-document JSON; no key, no network, no events |
| `FLAGSMITH_ENVIRONMENT_KEY` (`ser.` server key, from the K8s Secret) | local evaluation + exposure events. Optional `FLAGSMITH_API_URL`, `FLAGSMITH_EVENTS_API_URL` |
| neither | every call returns the control fallback, `fallback_reason="no_flagsmith_configuration"` |

`evaluate` never raises and never calls the network. With no usable local document it returns
the control fallback instead of letting the SDK silently call the remote API (10 s timeout).

## Decision fields

| Field | Values |
|---|---|
| `mode` | `none`, `prestop_sleep`, `sleep_then_drain`, `drain_then_exit` |
| `sleep_seconds`, `drain_seconds` | floats, clamped to 0–15 and 0–25; defaults 12 and 25 |
| `source` | `local`, `offline`, `fallback` |
| `environment_revision` | environment document `updated_at` (ISO 8601) or null |
| `variant`, `experiment_id` | SDK variant key (`control` for the control arm) and experiment id, or null |
| `exposure` | `queued` (buffered, **not** delivery proof), `not_tracked_offline`, `not_in_experiment`, `flag_disabled`, `flag_missing`, `no_variant`, `not_evaluated` |
| `fallback_reason` | null, or e.g. `invalid_identity`, `invalid_traits`, `local_environment_unavailable`, `local_init_error:<Err>`, `offline_file_unavailable:<Err>`, `shutdown_mode_missing/disabled/unknown_value`, `evaluation_error:<Err>`, `no_flagsmith_configuration` |
| `warnings` | e.g. `sleep_clamped`, `drain_disabled`, `sleep_invalid`, `sleep_missing` |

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
- `get_experiment_flag` queues `$flag_exposure` with `value=<variant key>`,
  `metadata={experiment_id, sdk_version}` and traits. It skips the exposure when the flag is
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
  on the final attempt drops the batch. `flush_events()` blocks until each batch is delivered,
  dropped or kept. So `queued` means buffered, not delivered (C05 owns reconciliation).
- `_environment_updated_at` (the revision) is a private SDK attribute. Re-check it on any SDK
  upgrade.
