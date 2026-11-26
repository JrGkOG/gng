"""Characterisation of flagsmith==6.7.0 track_event against a localhost fake.

These pin SDK facts the experiment relies on (C02/C05). They test the SDK, not our
code, so a failure here after an upgrade means re-verify before changing the pin.
"""

import copy
import json
from importlib.metadata import version
from pathlib import Path

import pytest
from flagsmith import Flagsmith
from flagsmith.analytics import EventProcessorConfig

from flagsmith_fake_api import EVENTS_PATH, FakeFlagsmith

FIXTURE = Path(__file__).parents[2] / "flagsmith_integration/fixtures/environment.lab-short.synthetic.json"
TEST_KEY = "ser.test-only-not-a-real-key"


@pytest.fixture
def fake():
    server = FakeFlagsmith(document=copy.deepcopy(json.loads(FIXTURE.read_text()))).start()
    yield server
    server.stop()


@pytest.fixture
def client(fake):
    sdk = Flagsmith(
        environment_key=TEST_KEY,
        api_url=fake.api_url,
        enable_local_evaluation=True,
        enable_events=True,
        event_processor_config=EventProcessorConfig(events_api_url=fake.base_url),
    )
    yield sdk
    sdk.close()


def test_pinned_versions():
    assert version("flagsmith") == "6.7.0"
    assert version("flagsmith-flag-engine") == "11.1.2"


def test_track_event_payload_shape_and_exact_name(client, fake):
    client.track_event("zero_dropped_requests", identifier="lab-short-0001", traits={"workload_profile": "short_api"})
    client.flush_events()

    [event] = fake.events()
    assert event["event"] == "zero_dropped_requests"  # sent verbatim; matching is case-sensitive (C05)
    assert event["identifier"] == "lab-short-0001"
    assert event["feature_name"] is None
    assert event["value"] is None
    assert event["traits"] == {"workload_profile": "short_api"}
    assert event["metadata"] == {"sdk_version": "6.7.0"}
    assert isinstance(event["timestamp"], int)  # epoch milliseconds, set client-side


def test_conversions_are_not_deduplicated_client_side(client, fake):
    for _ in range(3):
        client.track_event("zero_dropped_requests", identifier="lab-short-0001")
    client.flush_events()
    assert len(fake.events()) == 3  # duplicate handling is ours (C05)


def test_batch_is_posted_with_environment_key_header(client, fake):
    client.track_event("zero_dropped_requests", identifier="lab-short-0001")
    client.flush_events()
    [post] = [r for r in fake.requests if r.method == "POST" and r.path == EVENTS_PATH]
    assert post.headers["X-Environment-Key"] == TEST_KEY
    assert post.headers["Flagsmith-SDK-User-Agent"] == "flagsmith-python-sdk/6.7.0"


def test_reserved_dollar_prefix_is_rejected(client):
    with pytest.raises(ValueError, match="reserved"):
        client.track_event("$zero_dropped_requests", identifier="lab-short-0001")


def test_events_require_enable_events(fake):
    sdk = Flagsmith(environment_key=TEST_KEY, api_url=fake.api_url, enable_local_evaluation=True)
    try:
        with pytest.raises(ValueError, match="Events must be enabled"):
            sdk.track_event("zero_dropped_requests", identifier="lab-short-0001")
        with pytest.raises(ValueError, match="Events must be enabled"):
            sdk.get_experiment_flag("shutdown_mode", "lab-short-0001")
    finally:
        sdk.close()


def test_in_experiment_is_copied_from_document_not_computed_per_identity(client):
    # Every identity, including ones the experiment might not target, reports the
    # document's in_experiment value under local evaluation (C04 must confirm with a
    # real exported document).
    flags = [client.get_identity_flags(f"anyone-{i}").get_flag("shutdown_mode") for i in range(20)]
    assert {f.experiment.in_experiment for f in flags} == {True}


def test_exposures_are_deduplicated_only_within_one_flush(client, fake):
    for _ in range(5):
        client.get_experiment_flag("shutdown_mode", "lab-short-0007")
    client.flush_events()
    client.get_experiment_flag("shutdown_mode", "lab-short-0007")
    client.flush_events()
    # 5 evaluations in one interval -> 1 event; the next interval sends again, so
    # unique-identity counting must happen server side (C04).
    assert len([e for e in fake.events() if e["event"] == "$flag_exposure"]) == 2
