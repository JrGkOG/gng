"""C05 sender: SDK-identical payload, per-event outcome from the events API response."""

import time

import pytest
from flagsmith_fake_api import EVENTS_PATH, FakeFlagsmith

from flagsmith_integration.conversion_outbox import Outbox
from flagsmith_integration.conversion_sender import EventSender, build_payload

TEST_KEY = "ser.test-only-not-a-real-key"
TRAITS = {"workload_profile": "short_api", "traffic": "simulated"}


@pytest.fixture
def fake():
    server = FakeFlagsmith(document={}).start()
    yield server
    server.stop()


@pytest.fixture
def entry(tmp_path):
    return Outbox(tmp_path / "outbox.jsonl").append_queued(
        "sim-short_api-r1", "zero_dropped_requests", TRAITS, queued_at_ms=1_764_000_000_000
    )


def sender(fake: FakeFlagsmith, **kwargs) -> EventSender:
    return EventSender(TEST_KEY, events_api_url=fake.base_url, **kwargs)


def test_payload_matches_spec(entry):
    assert build_payload(entry) == {
        "event": "zero_dropped_requests",
        "feature_name": None,
        "identifier": "sim-short_api-r1",
        "value": None,
        "traits": TRAITS,
        "metadata": {"event_id": entry.event_id, "source": "dr-doom-c05"},
        "timestamp": 1_764_000_000_000,
    }


def test_accepted_202_is_delivered(fake, entry):
    result = sender(fake).send(entry)

    assert (result.outcome, result.detail) == ("delivered", None)
    [post] = [r for r in fake.requests if r.method == "POST" and r.path == EVENTS_PATH]
    assert post.headers["X-Environment-Key"] == TEST_KEY
    assert post.body == {"events": [build_payload(entry)]}


def test_rejected_list_is_permanent(fake, entry):
    fake.events_responses.append((202, {"accepted": 0, "rejected": [{"index": 0, "reason": "bad"}]}))
    result = sender(fake).send(entry)
    assert result.outcome == "rejected"
    assert "bad" in result.detail


@pytest.mark.parametrize("status", [401, 403])
def test_auth_error_is_transient_not_rejected(fake, entry, status):
    fake.events_responses.append((status, {"detail": "invalid key"}))
    result = sender(fake).send(entry)
    assert (result.outcome, result.detail) == ("transient", "auth_error")


def test_unparsable_2xx_is_unconfirmed(fake, entry):
    fake.events_responses.append((202, "not json"))
    result = sender(fake).send(entry)
    assert (result.outcome, result.detail) == ("transient", "unconfirmed_response")


def test_2xx_without_accepted_count_is_unconfirmed(fake, entry):
    fake.events_responses.append((202, {}))
    result = sender(fake).send(entry)
    assert (result.outcome, result.detail) == ("transient", "unconfirmed_response")


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_transient_statuses(fake, entry, status):
    fake.events_responses.append((status, {}))
    result = sender(fake).send(entry)
    assert (result.outcome, result.detail) == ("transient", f"http_{status}")


def test_other_4xx_rejected(fake, entry):
    fake.events_responses.append((400, {"detail": "bad payload"}))
    result = sender(fake).send(entry)
    assert (result.outcome, result.detail) == ("rejected", "http_400")


def test_timeout_is_transient(fake, entry):
    fake.events_delay_seconds = 2
    started = time.monotonic()
    result = sender(fake, timeout_seconds=0.5).send(entry)
    assert result.outcome == "transient"
    assert time.monotonic() - started < 1.5


def test_connection_error_is_transient(entry):
    result = EventSender(TEST_KEY, events_api_url="http://127.0.0.1:9", timeout_seconds=0.5).send(entry)
    assert result.outcome == "transient"


def test_detail_never_contains_key(fake, entry):
    fake.events_responses.append((401, {"detail": TEST_KEY}))  # even if the server echoes it
    assert TEST_KEY not in (sender(fake).send(entry).detail or "")


@pytest.mark.parametrize("body", [
    {"accepted": 1, "rejected": {"x": 1}},     # rejected not a list
    {"accepted": 1, "rejected": "nope"},
    {"accepted": 1, "rejected": [None]},
])
def test_unexpected_2xx_shapes_are_unconfirmed_and_never_raise(fake, entry, body):
    # Review I1: send() promises never to raise; odd 2xx shapes can't confirm delivery.
    fake.events_responses.append((202, body))
    result = sender(fake).send(entry)
    assert (result.outcome, result.detail) == ("transient", "unconfirmed_response")
