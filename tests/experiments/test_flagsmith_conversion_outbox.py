"""C05 durable outbox: an append-only JSONL record that survives restarts."""

import hashlib
import logging

from flagsmith_integration.conversion_outbox import Outbox, event_id_for

TRAITS = {"workload_profile": "short_api", "traffic": "simulated"}
EVENT = "zero_dropped_requests"


def queue(outbox: Outbox, identifier: str = "sim-short_api-r1"):
    return outbox.append_queued(identifier, EVENT, TRAITS, queued_at_ms=1_764_000_000_000)


def test_event_id_is_stable_sha256():
    expected = hashlib.sha256(b"sim-short_api-r1\nzero_dropped_requests").hexdigest()
    assert event_id_for("sim-short_api-r1", EVENT) == expected


def test_queued_entry_survives_reopen(tmp_path):
    path = tmp_path / "nested" / "outbox.jsonl"
    entry = queue(Outbox(path))

    reopened = Outbox(path).get(entry.event_id)

    assert reopened == entry
    assert (reopened.status, reopened.attempts, reopened.last_error) == ("pending", 0, None)
    assert reopened.traits == TRAITS and reopened.queued_at_ms == 1_764_000_000_000


def test_append_queued_is_idempotent(tmp_path):
    path = tmp_path / "outbox.jsonl"
    outbox = Outbox(path)
    first = queue(outbox)
    second = outbox.append_queued("sim-short_api-r1", EVENT, {"other": "x"}, queued_at_ms=1)

    assert second == first
    assert len(path.read_text().splitlines()) == 1


def test_attempts_and_final_replay(tmp_path):
    path = tmp_path / "outbox.jsonl"
    outbox = Outbox(path)
    entry = queue(outbox)
    outbox.append_attempt(entry.event_id, "transient", "status_503")
    outbox.append_attempt(entry.event_id, "delivered", None)
    outbox.append_final(entry.event_id, "delivered", None)

    reopened = Outbox(path).get(entry.event_id)

    assert (reopened.attempts, reopened.status, reopened.last_error) == (2, "delivered", None)
    assert [e.event_id for e in Outbox(path).entries()] == [entry.event_id]


def test_truncated_last_line_is_ignored(tmp_path, caplog):
    path = tmp_path / "outbox.jsonl"
    outbox = Outbox(path)
    entry = queue(outbox)
    outbox.append_attempt(entry.event_id, "transient", "status_503")
    with path.open("a") as handle:
        handle.write('{"kind": "queued", "event_')  # crash mid-write

    with caplog.at_level(logging.WARNING):
        reopened = Outbox(path)

    assert reopened.get(entry.event_id).attempts == 1
    assert len(reopened.entries()) == 1
    assert "truncated" in caplog.text.lower()


def test_append_after_truncated_line_stays_readable(tmp_path):
    path = tmp_path / "outbox.jsonl"
    entry = queue(Outbox(path))
    with path.open("a") as handle:
        handle.write('{"kind": "attempt", "ev')  # crash mid-write

    Outbox(path).append_final(entry.event_id, "delivered", None)

    assert Outbox(path).get(entry.event_id).status == "delivered"


def test_outbox_never_contains_key(tmp_path):
    path = tmp_path / "outbox.jsonl"
    outbox = Outbox(path)
    entry = queue(outbox)
    outbox.append_final(entry.event_id, "delivered", None)
    assert "ser." not in path.read_text()
