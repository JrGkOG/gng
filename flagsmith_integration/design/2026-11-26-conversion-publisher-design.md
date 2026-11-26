# C05 conversion publisher: short design

Status: approved by Deepak 2026-11-26. Issue #14. Owner: C (Deepak). Plan: `2026-11-26-conversion-publisher-plan.md`.

## Why

B's runner reports `zero_dropped_requests` for each scored run that completed every request,
and Flagsmith's experiment counts conversions per arm. A conversion that is lost or
double-counted corrupts the result. The plan (C05) asks for a durable delivery record,
reconciliation, retry/restart handling and duplicate handling. `max_buffer_items=1` on the SDK
is explicitly not enough.

## Approaches

- **A. SDK `track_event`.** Supported path, but the SDK's event worker reports no per-event
  outcome and silently drops rejected batches or overflow. We could only prove "handed to the
  SDK".
- **B. Own sender with a durable outbox (chosen by Deepak).** Record each conversion durably,
  POST the SDK-identical payload to the events API ourselves, mark delivered only on an
  accepted response, and retry pending records, including after a crash.

## Design (B)

- **Module:** `flagsmith_integration/conversions.py`. It has no dependency on B's code: it
  duck-types `identity.identifier` and `identity.traits`.
- **Runner hook:** a `ConversionPublisher` instance is awaitable as `await publisher(identity,
  event)`, matching `publish` in `runner/scoring.py`. It returns a `Disposition` (event_id,
  status, attempts, last_error) so B can record it. Returning a value is compatible with
  B's `Awaitable[None]` hook. It never raises into the runner.
- **Event identity:** `event_id = sha256(identifier + "\n" + event)`. One run is one
  identity, so this pair is unique per run.
- **Outbox:** an append-only JSONL file outside Git (default `artifacts/c05-outbox.jsonl`,
  already git-ignored). There are three record kinds:
  - `queued` (event_id, identifier, event, traits, original timestamp);
  - `attempt` (event_id, outcome, HTTP status or error type);
  - `final` (delivered or rejected).
  Each record is flushed and fsynced before sending. State is rebuilt by replaying the file,
  so a restart loses nothing. The file never contains the key.
- **Sending:** POST `{events_api_url}/v1/events` with `{"events": [payload]}`, header
  `X-Environment-Key`. The payload matches the shape pinned in our SDK characterisation tests,
  with `metadata = {event_id, source: "dr-doom-c05"}` and the original queued timestamp.
  Attempts time out at 3 s.
- **Outcomes:** the live events API (verified 2026-11-26 against lab-short) answers
  `202 {"accepted": N, "rejected": [...]}`, so the result can be read per event.
  - 2xx with the event counted as accepted and not listed in `rejected`: `delivered`.
  - 2xx with the event listed in `rejected`: `rejected` (permanent), with the reason recorded.
  - 4xx except 401, 403, 408 and 429: `rejected` (permanent; recorded and never retried).
  - 401 and 403 mean a bad or revoked key, which is a configuration fault rather than a bad event.
    These stay `pending` with `auth_error`, so fixing the key and retrying recovers them.
  - 2xx with an unparsable body: stays `pending` (`unconfirmed_response`), because delivery
    can't be confirmed.
  - 5xx, timeout, connection error, 408, 429: stays `pending`. Up to 3 attempts per
    `publish`, with short backoff; `retry_pending()` resends everything still pending.
- **Duplicates:**
  - Publishing an already delivered event_id sends nothing and returns `duplicate_suppressed`.
  - Publishing a pending one retries it.
  - Delivery is at-least-once: a timeout after Flagsmith already accepted the event leads to a
    resend. Duplicates are harmless only if the Flagsmith metric counts **identities with at
    least one occurrence**. Verifying the metric type in the UI is part of C05 configuration,
    done with the primary org's key. If the metric counts raw totals, that is a blocker to
    raise.
- **Reconciliation:** `reconcile()` returns counts per status plus the pending and rejected
  event_ids. The CLI is `python -m flagsmith_integration.conversions {reconcile,retry}
  --outbox PATH`, with the key taken from the environment.

## Non-goals

- Creating the metric or experiment in Flagsmith (needs the primary org; done after C06).
- Exposure events (pods send these via the policy adapter).
- Writing to B's SQLite ledger (B owns it; B records the returned disposition).

## Left to the builder

Backoff constants, file locking (single writer per outbox is assumed and documented), and
the exact CLI output format.
