"""PolicyAdapter local evaluation + exposure events against the real flagsmith==6.7.0
SDK, talking to a localhost fake of the Flagsmith API (no cloud key, no network)."""

import copy
import json
import time
from pathlib import Path

import pytest

from flagsmith_integration.adapter import PolicyAdapter
from flagsmith_fake_api import ENV_DOCUMENT_PATH, FakeFlagsmith

FIXTURE = Path(__file__).parents[2] / "flagsmith_integration/fixtures/environment.lab-short.synthetic.json"
DOCUMENT = json.loads(FIXTURE.read_text())
TRAITS = {"workload_profile": "short_api"}
TEST_KEY = "ser.test-only-not-a-real-key"


@pytest.fixture
def fake():
    server = FakeFlagsmith(document=copy.deepcopy(DOCUMENT)).start()
    yield server
    server.stop()


def local_adapter(fake: FakeFlagsmith, **kwargs) -> PolicyAdapter:
    return PolicyAdapter.local(TEST_KEY, api_url=fake.api_url, events_api_url=fake.base_url, **kwargs)


def exposures(fake: FakeFlagsmith) -> list[dict]:
    return [e for e in fake.events() if e["event"] == "$flag_exposure"]


def test_local_decision_uses_fetched_document_and_queues_exposure(fake):
    adapter = local_adapter(fake)
    try:
        decision = adapter.evaluate("lab-short-0001", TRAITS)
    finally:
        adapter.close()

    assert decision.source == "local"
    assert decision.environment_revision == "2026-11-26T00:00:00+00:00"
    assert decision.exposure == "queued"
    assert decision.experiment_id == 9001
    assert decision.fallback_reason is None


def test_flush_delivers_exposure_with_variant_and_experiment_id(fake):
    adapter = local_adapter(fake)
    try:
        decision = adapter.evaluate("lab-short-0001", TRAITS)
        adapter.flush_events()
    finally:
        adapter.close()

    [event] = exposures(fake)
    assert event["feature_name"] == "shutdown_mode"
    assert event["identifier"] == "lab-short-0001"
    assert event["value"] == decision.variant
    assert event["traits"] == TRAITS
    assert event["metadata"] == {"experiment_id": 9001, "sdk_version": "6.7.0"}


def test_sdk_dedupes_exposures_only_within_one_flush(fake):
    adapter = local_adapter(fake)
    try:
        for _ in range(5):
            adapter.evaluate("lab-short-0007", TRAITS)
        adapter.flush_events()
        adapter.evaluate("lab-short-0007", TRAITS)
        adapter.flush_events()
    finally:
        adapter.close()

    # 5 evaluations in one interval -> 1 event; the next interval sends again, so
    # unique-identity counting must happen server side (C04).
    assert len(exposures(fake)) == 2


def test_missing_document_falls_back_without_remote_identity_call(fake):
    fake.document_status = 503
    adapter = local_adapter(fake)
    try:
        started = time.monotonic()
        decision = adapter.evaluate("lab-short-0001", TRAITS)
        elapsed = time.monotonic() - started
    finally:
        adapter.close()

    assert decision.source == "fallback"
    assert decision.fallback_reason == "local_environment_unavailable"
    assert (decision.mode, decision.sleep_seconds, decision.drain_seconds) == ("prestop_sleep", 12.0, 25.0)
    assert elapsed < 0.5
    assert not [p for p in fake.paths("POST") if "identities" in p]


def test_client_side_key_cannot_do_local_evaluation(fake):
    adapter = PolicyAdapter.local("client-side-key", api_url=fake.api_url)
    decision = adapter.evaluate("lab-short-0001", TRAITS)
    assert decision.fallback_reason == "local_init_error:ValueError"


@pytest.mark.slow
def test_refresh_picks_up_flag_change_within_about_10_seconds(fake):
    adapter = local_adapter(fake)
    try:
        before = adapter.evaluate("lab-short-0001", TRAITS)
        # SDK 6.7.0 fetches once in __init__ and once more as the poller starts; wait for
        # both so the swap below can only be seen by a timed refresh.
        deadline = time.monotonic() + 2
        while fake.paths("GET").count(ENV_DOCUMENT_PATH) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert fake.paths("GET").count(ENV_DOCUMENT_PATH) == 2
        changed = copy.deepcopy(DOCUMENT)
        changed["updated_at"] = "2026-11-26T01:00:00+00:00"
        mode_state = next(s for s in changed["feature_states"] if s["feature"]["name"] == "shutdown_mode")
        mode_state["multivariate_feature_state_values"] = []
        mode_state["feature_state_value"] = "drain_then_exit"
        mode_state.pop("metadata")
        fake.document = changed
        started = time.monotonic()
        while time.monotonic() - started < 14:
            after = adapter.evaluate("lab-short-0001", TRAITS)
            if after.environment_revision != before.environment_revision:
                break
            time.sleep(0.25)
        elapsed = time.monotonic() - started
    finally:
        adapter.close()

    assert after.environment_revision == "2026-11-26T01:00:00+00:00"
    assert after.mode == "drain_then_exit"
    assert after.exposure == "not_in_experiment"
    assert 8.0 <= elapsed <= 11.5, elapsed


def test_from_env_prefers_offline_file_then_key_then_fallback(fake):
    offline = PolicyAdapter.from_env({"FLAGSMITH_OFFLINE_ENVIRONMENT_FILE": str(FIXTURE), "FLAGSMITH_ENVIRONMENT_KEY": TEST_KEY})
    assert offline.evaluate("lab-short-0001", TRAITS).source == "offline"

    local = PolicyAdapter.from_env({"FLAGSMITH_ENVIRONMENT_KEY": TEST_KEY, "FLAGSMITH_API_URL": fake.api_url,
                                    "FLAGSMITH_EVENTS_API_URL": fake.base_url})
    try:
        assert local.evaluate("lab-short-0001", TRAITS).source == "local"
    finally:
        local.close()

    none = PolicyAdapter.from_env({})
    assert none.evaluate("lab-short-0001", TRAITS).fallback_reason == "no_flagsmith_configuration"
