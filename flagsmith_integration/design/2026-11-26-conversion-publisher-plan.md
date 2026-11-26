# C05 Conversion Publisher Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Durably publish `zero_dropped_requests` conversions for B's runner, with confirmed delivery, retry and restart recovery, duplicate suppression, and reconciliation.

**Architecture:** There are three small units:
- An append-only JSONL **outbox**, which is the durable record and state.
- A **sender**, which POSTs the SDK-identical payload and classifies the response per event.
- A **publisher**, which B awaits as `publish(identity, event)`. It writes to the outbox, sends with bounded retries, and returns a `Disposition`.

A CLI provides reconciliation and retry.

**Tech Stack:** Python 3.12, `requests==2.34.2` (already pinned), pytest, and the localhost fake API in `tests/experiments/flagsmith_fake_api.py`.

**Spec:** `flagsmith_integration/design/2026-11-26-conversion-publisher-design.md`

**Issue / branch:** #14, `14-conversion-publisher`.

## Global Constraints

- The event name is exactly `zero_dropped_requests` (case-sensitive). The publisher sends whatever name B passes, unchanged.
- `event_id = sha256(identifier + "\n" + event)` as a hex string.
- Events endpoint: `{events_api_url}/v1/events`. The default is `https://events.api.flagsmith.com`. The body is `{"events": [payload]}` and the header is `X-Environment-Key`.
- Payload keys:
  - `event`, `feature_name` (null), `identifier`, `value` (null), `traits`;
  - `metadata` = `{"event_id": ..., "source": "dr-doom-c05"}`;
  - `timestamp` (epoch ms, from the original queued time; it is never refreshed on retry).
- Per-attempt timeout is 3 s, with at most 3 attempts per `publish` call.
- The environment key never appears in the outbox, logs, dispositions or CLI output.
- The default outbox is `artifacts/c05-outbox.jsonl`, which is already git-ignored. Each outbox has a single writer; the module docstring says so.
- The live API returns `202 {"accepted": N, "rejected": [...]}`. Verified 2026-11-26.
- Only files under `flagsmith_integration/` and `tests/experiments/` change.

## Review Focus

1. **The process crashes mid-write, leaving a truncated last outbox line.** Replay ignores the partial line, keeps every complete record, and logs a warning. The test lives in Task 1.
2. **The key is bad or revoked (401/403).** This is a configuration fault, not the event's. The event stays `pending` (`last_error="auth_error"`) and is never marked `rejected`. The test lives in Task 2. This refines the design, which listed generic 4xx as permanent.
3. **The server answers 2xx with an unparsable or unexpected body.** Delivery can't be confirmed, so the event stays `pending` (`unconfirmed_response`). The test lives in Task 2.
4. **The same identity is published concurrently with `asyncio.gather`.** There is exactly one `queued` record and at most one successful POST. The test lives in Task 3.
5. **Traits aren't JSON-serialisable.** The publisher records `rejected` with reason `invalid_traits` locally, sends nothing and doesn't raise. The test lives in Task 3.

---

### Task 1: Durable outbox

**Files:**
- Create: `flagsmith_integration/conversion_outbox.py`
- Test: `tests/experiments/test_flagsmith_conversion_outbox.py`

**Interfaces:**
- Produces:
  - `event_id_for(identifier: str, event: str) -> str`
  - `@dataclass(frozen=True) OutboxEntry(event_id, identifier, event, traits: dict, queued_at_ms: int, status: str, attempts: int, last_error: str | None)`. `status` is one of `pending`, `delivered`, `rejected`.
  - `class Outbox(path: Path)` with:
    - `get(event_id) -> OutboxEntry | None`
    - `entries() -> tuple[OutboxEntry, ...]`
    - `append_queued(identifier, event, traits, queued_at_ms) -> OutboxEntry`, which is idempotent: an existing `event_id` returns the existing entry and writes nothing.
    - `append_attempt(event_id, outcome: str, detail: str | None) -> OutboxEntry`
    - `append_final(event_id, status: str, detail: str | None) -> OutboxEntry`
- Record lines are JSON with `kind` set to `queued`, `attempt` or `final`, plus an ISO `at` timestamp. Each append opens in `"a"` mode, writes one line, flushes and fsyncs. State is rebuilt by replaying the file on construction and kept in memory afterwards.

- [ ] **Step 1: Write the failing tests**
  - `test_event_id_is_stable_sha256`: asserts `event_id_for("sim-short_api-r1", "zero_dropped_requests") == hashlib.sha256(b"sim-short_api-r1\nzero_dropped_requests").hexdigest()`.
  - `test_queued_entry_survives_reopen`: append, then construct a new `Outbox(path)`. The entry equals the original with `status == "pending"` and `attempts == 0`.
  - `test_append_queued_is_idempotent`: the second call returns the same entry, and the file has 1 line.
  - `test_attempts_and_final_replay`: two attempts then final `delivered`. After reopening, the entry has `attempts == 2` and `status == "delivered"`.
  - `test_truncated_last_line_is_ignored` (Review Focus 1): write two complete records, then append `'{"kind": "queued", "event_'` with no newline. Reopening keeps the 2 records, raises nothing, and `caplog` holds a warning.
  - `test_outbox_never_contains_key`: traits `{"workload_profile": "short_api"}`. The file text doesn't contain `"ser."`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/experiments/test_flagsmith_conversion_outbox.py`. Expected: ImportError.
- [ ] **Step 3: Implement** `conversion_outbox.py` with the interfaces above. Create the parent directory when missing.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat: add durable JSONL outbox for C05 conversions`.

### Task 2: Sender and response classification

**Files:**
- Create: `flagsmith_integration/conversion_sender.py`
- Modify: `tests/experiments/flagsmith_fake_api.py`: add `events_responses: list[tuple[int, object]]`, consumed in order per POST to `EVENTS_PATH` (the default once it's empty is `202 {"accepted": n, "rejected": []}`).
- Test: `tests/experiments/test_flagsmith_conversion_sender.py`

**Interfaces:**
- Consumes: `OutboxEntry` (Task 1).
- Produces:
  - `build_payload(entry: OutboxEntry) -> dict`.
  - `@dataclass(frozen=True) SendResult(outcome: str, detail: str | None)`. `outcome` is one of `delivered`, `rejected` or `transient`.
  - `class EventSender(environment_key: str, events_api_url: str = DEFAULT_EVENTS_API_URL, timeout_seconds: float = 3.0)` with `send(entry: OutboxEntry) -> SendResult`. It is synchronous and never raises.
- Classification:

  | Response | Result |
  |---|---|
  | 2xx, parsable, event not in `rejected` and `accepted >= 1` | `delivered` |
  | 2xx with the event in `rejected` | `rejected`, with the reason text if present |
  | 2xx, unparsable or missing `accepted` | `transient`, `"unconfirmed_response"` |
  | 401 or 403 | `transient`, `"auth_error"` |
  | 408, 429, 5xx, timeout, connection error | `transient`, with the status or error type |
  | other 4xx | `rejected`, `"http_<status>"` |

- [ ] **Step 1: Write the failing tests** (against `FakeFlagsmith`):
  - `test_payload_matches_spec`: asserts the exact keys and values from Global Constraints. `timestamp == entry.queued_at_ms` and `metadata == {"event_id": entry.event_id, "source": "dr-doom-c05"}`.
  - `test_accepted_202_is_delivered`: the fake records one POST with header `X-Environment-Key` equal to the test key.
  - `test_rejected_list_is_permanent`: the response is `(202, {"accepted": 0, "rejected": [{"index": 0, "reason": "bad"}]})`, so the outcome is `rejected`.
  - `test_auth_error_is_transient_not_rejected` (Review Focus 2): 401 gives `transient` and `auth_error`.
  - `test_unparsable_2xx_is_unconfirmed` (Review Focus 3): `(202, "not json")` gives `transient` and `unconfirmed_response`.
  - Parametrised `test_transient_statuses`: 408, 429, 500 and 503 all give `transient`.
  - `test_other_4xx_rejected`: 400 gives `rejected` and `http_400`.
  - `test_timeout_is_transient`: the fake's `events_delay_seconds=2` with `timeout_seconds=0.5` gives `transient` in under 1.5 s.
- [ ] **Step 2: Run** the test file. Expected: ImportError.
- [ ] **Step 3: Implement** `conversion_sender.py` with `requests.post` (`data=json.dumps(...)`, `Content-Type: application/json; charset=utf-8`), and extend the fake.
- [ ] **Step 4: Run** the test file plus `tests/experiments`. Expected: all pass, and the existing fake-API users are unaffected.
- [ ] **Step 5: Commit** `feat: add C05 event sender with per-event outcome classification`.

### Task 3: Publisher (B's hook), retry and reconciliation

**Files:**
- Create: `flagsmith_integration/conversions.py`
- Test: `tests/experiments/test_flagsmith_conversions.py`

**Interfaces:**
- Consumes: `Outbox`, `event_id_for` (Task 1); `EventSender`, `SendResult` (Task 2).
- Produces:
  - `@dataclass(frozen=True) Disposition(event_id: str, status: str, attempts: int, last_error: str | None)`. `status` is one of `delivered`, `rejected`, `pending` or `duplicate_suppressed`. It has a `to_dict()` method.
  - `class ConversionPublisher(outbox: Outbox, sender: EventSender, *, max_attempts: int = 3, backoff_seconds: tuple[float, ...] = (0.5, 1.0))` with:
    - `async __call__(identity, event: str) -> Disposition`, where `identity` has `.identifier: str` and `.traits: dict`;
    - `async retry_pending() -> tuple[Disposition, ...]`;
    - `reconcile() -> dict` with keys `delivered`, `rejected`, `pending` (counts), `pending_ids`, `rejected_ids`.
  - `@classmethod from_env(environ=os.environ, outbox_path=DEFAULT_OUTBOX) -> ConversionPublisher` reads `FLAGSMITH_ENVIRONMENT_KEY` and optional `FLAGSMITH_EVENTS_API_URL`, and raises `ValueError` without the key. That error happens at runner startup, not during a scored run.
- Behaviour:
  - Sends run via `asyncio.to_thread`, and a single `asyncio.Lock` serialises outbox writes and sends.
  - Each attempt's result goes to `append_attempt`. `delivered` and `rejected` go to `append_final`.
  - Transient results are retried until `max_attempts`, then left `pending`.
  - Exceptions are caught, logged with the event_id only, and returned as `pending`.
  - Every disposition is logged as one line, `conversion_disposition {json}`.

- [ ] **Step 1: Write the failing tests** (a real `Outbox` in `tmp_path` and a real `EventSender` against `FakeFlagsmith`; `backoff_seconds=(0, 0)`):
  - `test_publish_delivers_and_records`: a `SimpleNamespace(identifier="sim-short_api-r1", traits={...})` gives `status == "delivered"` and `attempts == 1`. After reopening the outbox, the entry is `delivered`.
  - `test_republish_delivered_is_suppressed`: the second call returns `duplicate_suppressed`, and the fake saw 1 POST.
  - `test_transient_then_success_retries_within_call`: responses `[(503, {}), (202, accepted)]` give `delivered` with `attempts == 2`.
  - `test_exhausted_attempts_stay_pending_then_retry_pending_delivers`: three 503s give `pending` and `attempts == 3`. Then `retry_pending()` with the default 202 gives `delivered`.
  - `test_restart_recovers_pending`: three 503s, then a **new** publisher on the same outbox path, then `retry_pending()` delivers. The fake's second payload has the same `timestamp` and `event_id` as the first.
  - `test_rejected_is_final_and_not_retried`: a rejected-list response, then `retry_pending()`, gives no new POST.
  - `test_concurrent_same_identity_single_send` (Review Focus 4): `asyncio.gather` of two publishes produces one `queued` line and one POST.
  - `test_unserialisable_traits_rejected_locally` (Review Focus 5): traits `{"x": object()}` give `rejected` and `invalid_traits`, with no POST and no exception.
  - `test_reconcile_counts`: one delivered, one pending, one rejected give `{"delivered": 1, "pending": 1, "rejected": 1, ...}` with the correct id lists.
  - `test_works_as_runner_hook`: `await runner.scoring.deliver_conversion(lab_identity(...), Score(True, True, "all_requests_completed"), publisher)` returns `True`, and the fake got `identifier == "sim-short_api-<run_id>"`. `lab_identity` and `Score` are imported from `runner/`, read-only.
  - `test_from_env_requires_key`: `{}` raises `ValueError`.
- [ ] **Step 2: Run** the test file. Expected: ImportError.
- [ ] **Step 3: Implement** `conversions.py` with the interfaces above.
- [ ] **Step 4: Run** `tests/experiments` with `-W error`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: add C05 conversion publisher with retry and reconciliation`.

### Task 4: CLI, docs and live smoke

**Files:**
- Modify: `flagsmith_integration/conversions.py`: add `main(argv: list[str] | None = None) -> int` with `reconcile` and `retry` subcommands and `--outbox PATH`. It prints JSON. Exit codes:
  - `reconcile`: 0, or 1 when anything is pending or rejected.
  - `retry`: 0 when nothing is left pending, else 1.
- Modify: `flagsmith_integration/README.md`: add a "Conversions (C05, for B)" section covering the runner hook usage, dispositions, outbox location, CLI, the at-least-once note and the metric-type requirement.
- Test: extend `tests/experiments/test_flagsmith_conversions.py`.

- [ ] **Step 1: Write the failing tests:**
  - `test_cli_reconcile_reports_and_exit_code`: a pending entry gives exit 1, and the JSON has `pending == 1`.
  - `test_cli_output_never_contains_key`: the stdout of both commands doesn't contain the key.
- [ ] **Step 2: Run** them. Expected: fail on the missing `main`.
- [ ] **Step 3: Implement** `main` and the README section.
- [ ] **Step 4: Run** `tests/experiments -W error`, `make check`, and the CI script `bash runner/ci/python-tests.sh` in a fresh venv. Expected: all pass.
- [ ] **Step 5: Live smoke (manual, outside the test suite).** Publish one throwaway conversion with identifier `c05-live-smoke` and event `c05_live_smoke`, not the real metric name, using the main org's key from `.env`. Expected: `delivered`, and `reconcile` shows 0 pending. If `.env` still holds the backup org's key, run against it only and say which org was used.
- [ ] **Step 6: Commit** `feat: add C05 reconcile/retry CLI and docs`.
