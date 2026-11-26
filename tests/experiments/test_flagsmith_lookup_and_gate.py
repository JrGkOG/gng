"""B's entry points: read-only assignment lookup (no exposure) and the rehearsals gate."""

import copy
import json
from pathlib import Path

import pytest
from flagsmith_fake_api import FakeFlagsmith

from flagsmith_integration.adapter import PolicyAdapter

FIXTURE = Path(__file__).parents[2] / "flagsmith_integration/fixtures/environment.lab-short.synthetic.json"
DOCUMENT = json.loads(FIXTURE.read_text())
TRAITS = {"workload_profile": "short_api"}
TEST_KEY = "ser.test-only-not-a-real-key"
IDENTITIES = [f"lab-short-{i:04d}" for i in range(1, 9)]


def with_rehearsals(document: dict, *, enabled: bool | None) -> dict:
    """enabled=None removes the feature entirely."""
    changed = copy.deepcopy(document)
    states = [s for s in changed["feature_states"] if s["feature"]["name"] != "rehearsals_enabled"]
    if enabled is not None:
        gate = next(s for s in document["feature_states"] if s["feature"]["name"] == "rehearsals_enabled")
        states.append({**copy.deepcopy(gate), "enabled": enabled})
    changed["feature_states"] = states
    return changed


@pytest.fixture
def fake():
    server = FakeFlagsmith(document=copy.deepcopy(DOCUMENT)).start()
    yield server
    server.stop()


def local_adapter(fake: FakeFlagsmith) -> PolicyAdapter:
    return PolicyAdapter.local(TEST_KEY, api_url=fake.api_url, events_api_url=fake.base_url)


def offline_adapter(tmp_path, document: dict) -> PolicyAdapter:
    path = tmp_path / "env.json"
    path.write_text(json.dumps(document))
    return PolicyAdapter.offline(path)


# --- lookup -----------------------------------------------------------------


def test_lookup_matches_evaluate_but_sends_no_exposure(fake):
    adapter = local_adapter(fake)
    looked_up = [adapter.lookup(identity, TRAITS) for identity in IDENTITIES]
    adapter.close()
    assert not fake.events()

    reference = local_adapter(fake)
    evaluated = [reference.evaluate(identity, TRAITS) for identity in IDENTITIES]
    reference.close()

    assert [(d.mode, d.variant, d.sleep_seconds, d.drain_seconds) for d in looked_up] == [
        (d.mode, d.variant, d.sleep_seconds, d.drain_seconds) for d in evaluated
    ]
    assert {d.exposure for d in looked_up} == {"lookup_only"}


def test_lookup_uses_the_same_fallbacks(fake):
    adapter = local_adapter(fake)
    try:
        decision = adapter.lookup("", TRAITS)
    finally:
        adapter.close()
    assert (decision.mode, decision.source, decision.fallback_reason) == ("prestop_sleep", "fallback", "invalid_identity")


def test_lookup_keeps_non_queue_statuses(tmp_path):
    decision = offline_adapter(tmp_path, DOCUMENT).lookup("lab-short-0001", TRAITS)
    assert decision.exposure == "not_tracked_offline"


# --- rehearsals gate --------------------------------------------------------


def test_gate_open_when_flag_enabled(tmp_path):
    gate = offline_adapter(tmp_path, with_rehearsals(DOCUMENT, enabled=True)).rehearsals_enabled()
    assert (gate.enabled, gate.source, gate.reason) == (True, "offline", None)
    assert gate.environment_revision == "2026-11-26T00:00:00+00:00"


@pytest.mark.parametrize(
    ("enabled", "reason"), [(False, "rehearsals_disabled"), (None, "rehearsals_enabled_missing")]
)
def test_gate_closed_when_flag_disabled_or_missing(tmp_path, enabled, reason):
    gate = offline_adapter(tmp_path, with_rehearsals(DOCUMENT, enabled=enabled)).rehearsals_enabled()
    assert (gate.enabled, gate.source, gate.reason) == (False, "offline", reason)


def test_gate_fails_closed_without_local_data(fake):
    fake.document_status = 503
    adapter = local_adapter(fake)
    try:
        gate = adapter.rehearsals_enabled()
    finally:
        adapter.close()
    assert (gate.enabled, gate.source, gate.reason) == (False, "fallback", "local_environment_unavailable")
    assert not [p for p in fake.paths("GET") if p.rstrip("/").endswith("/flags")]


def test_gate_fails_closed_without_configuration():
    gate = PolicyAdapter.from_env({}).rehearsals_enabled()
    assert (gate.enabled, gate.reason) == (False, "no_flagsmith_configuration")


def test_gate_fails_closed_on_sdk_error(tmp_path, monkeypatch):
    adapter = offline_adapter(tmp_path, with_rehearsals(DOCUMENT, enabled=True))

    def explode(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(adapter._client, "get_environment_flags", explode)
    gate = adapter.rehearsals_enabled()
    assert (gate.enabled, gate.reason) == (False, "evaluation_error:RuntimeError")


def test_gate_reads_refreshed_value_at_call_time(fake):
    fake.document = with_rehearsals(DOCUMENT, enabled=True)
    adapter = local_adapter(fake)
    try:
        gate = adapter.rehearsals_enabled()
    finally:
        adapter.close()
    assert (gate.enabled, gate.source) == (True, "local")
    assert json.loads(json.dumps(gate.to_dict()))["enabled"] is True


def wait_for(predicate, timeout: float) -> bool:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_live_gate_closes_when_refresh_fails_and_reopens_on_recovery(fake):
    # Karthik's P1 on PR #6: SDK 6.7.0 keeps the last document after a failed refresh.
    fake.document = with_rehearsals(DOCUMENT, enabled=True)
    adapter = PolicyAdapter.local(
        TEST_KEY, api_url=fake.api_url, events_api_url=fake.base_url,
        refresh_seconds=0.2, gate_max_document_age_seconds=0.8,
    )
    try:
        assert adapter.rehearsals_enabled().enabled is True

        fake.document_status = 503  # lose connectivity; the cached document stays enabled
        assert wait_for(lambda: not adapter.rehearsals_enabled().enabled, timeout=3)
        stale = adapter.rehearsals_enabled()
        assert (stale.enabled, stale.source, stale.reason) == (False, "fallback", "local_environment_stale")
        assert stale.environment_revision == "2026-11-26T00:00:00+00:00"

        fake.document_status = 200  # a successful refresh reopens it
        assert wait_for(lambda: adapter.rehearsals_enabled().enabled, timeout=3)
        assert adapter.rehearsals_enabled().reason is None
    finally:
        adapter.close(timeout_seconds=0.1)


def test_default_gate_freshness_limit_is_three_refresh_intervals():
    from flagsmith_integration.adapter import ENVIRONMENT_REFRESH_SECONDS, GATE_MAX_DOCUMENT_AGE_SECONDS

    assert GATE_MAX_DOCUMENT_AGE_SECONDS == 3 * ENVIRONMENT_REFRESH_SECONDS
