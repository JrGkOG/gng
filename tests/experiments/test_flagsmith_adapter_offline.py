"""PolicyAdapter against the real flagsmith==6.7.0 SDK in offline mode (no network)."""

import json
from collections import Counter
from pathlib import Path

import pytest

from flagsmith_integration.adapter import PolicyAdapter, PolicyDecision

FIXTURE = Path(__file__).parents[2] / "flagsmith_integration/fixtures/environment.lab-short.synthetic.json"
TRAITS = {"workload_profile": "short_api"}
VARIANT_TO_MODE = {
    "control": "prestop_sleep",
    "sleep_then_drain": "sleep_then_drain",
    "drain_then_exit": "drain_then_exit",
}


@pytest.fixture
def adapter():
    instance = PolicyAdapter.offline(FIXTURE)
    yield instance
    instance.close()


def assert_control_fallback(decision: PolicyDecision, reason_prefix: str) -> None:
    assert decision.source == "fallback"
    assert decision.mode == "prestop_sleep"
    assert (decision.sleep_seconds, decision.drain_seconds) == (12.0, 25.0)
    assert decision.exposure == "not_evaluated"
    assert decision.fallback_reason.startswith(reason_prefix)


def test_offline_decision_comes_from_fixture_document(adapter):
    decision = adapter.evaluate("lab-short-0001", TRAITS)

    assert decision.source == "offline"
    assert decision.environment_revision == "2026-11-26T00:00:00+00:00"
    assert decision.mode == VARIANT_TO_MODE[decision.variant]
    assert (decision.sleep_seconds, decision.drain_seconds) == (12.0, 25.0)
    assert decision.experiment_id == 9001
    assert decision.exposure == "not_tracked_offline"
    assert decision.fallback_reason is None
    assert decision.warnings == ()


def test_assignment_is_deterministic_per_identity(adapter):
    first = adapter.evaluate("lab-short-0042", TRAITS)
    again = adapter.evaluate("lab-short-0042", TRAITS)
    assert (first.mode, first.variant) == (again.mode, again.variant)


def test_split_is_roughly_equal_thirds_over_300_identities(adapter):
    counts = Counter(adapter.evaluate(f"lab-short-{i:04d}", TRAITS).mode for i in range(300))
    assert set(counts) == set(VARIANT_TO_MODE.values())
    assert all(75 <= count <= 125 for count in counts.values()), counts


def test_decision_serialises_to_json(adapter):
    payload = json.loads(json.dumps(adapter.evaluate("lab-short-0001", TRAITS).to_dict()))
    assert set(payload) == {
        "identity", "mode", "sleep_seconds", "drain_seconds", "source",
        "environment_revision", "variant", "experiment_id", "exposure",
        "fallback_reason", "warnings", "evaluated_at",
    }
    assert payload["warnings"] == []


def test_missing_offline_file_gives_control_fallback(tmp_path):
    broken = PolicyAdapter.offline(tmp_path / "absent.json")
    assert_control_fallback(broken.evaluate("lab-short-0001", TRAITS), "offline_file_unavailable")


@pytest.mark.parametrize("identity", ["", "   ", None, 7])
def test_invalid_identity_gives_control_fallback(adapter, identity):
    assert_control_fallback(adapter.evaluate(identity, TRAITS), "invalid_identity")


@pytest.mark.parametrize("traits", [{"workload_profile": ["a"]}, {3: "x"}, "short_api"])
def test_invalid_traits_give_control_fallback(adapter, traits):
    assert_control_fallback(adapter.evaluate("lab-short-0001", traits), "invalid_traits")


def test_sdk_exception_never_escapes_prestop(adapter, monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(adapter._client, "get_identity_flags", explode)
    assert_control_fallback(adapter.evaluate("lab-short-0001", TRAITS), "evaluation_error")


def test_out_of_range_timings_are_clamped_and_reported(tmp_path):
    document = json.loads(FIXTURE.read_text())
    for state in document["feature_states"]:
        if state["feature"]["name"] == "shutdown_sleep_seconds":
            state["feature_state_value"] = 40
        if state["feature"]["name"] == "shutdown_drain_seconds":
            state["enabled"] = False
    path = tmp_path / "env.json"
    path.write_text(json.dumps(document))

    decision = PolicyAdapter.offline(path).evaluate("lab-short-0001", TRAITS)

    assert decision.source == "offline"
    assert (decision.sleep_seconds, decision.drain_seconds) == (15.0, 25.0)
    assert decision.warnings == ("sleep_clamped", "drain_disabled")


def write_document(tmp_path, mutate) -> Path:
    document = json.loads(FIXTURE.read_text())
    mutate(document)
    path = tmp_path / "env.json"
    path.write_text(json.dumps(document))
    return path


def drop_feature(name):
    def mutate(document):
        document["feature_states"] = [s for s in document["feature_states"] if s["feature"]["name"] != name]
    return mutate


@pytest.mark.parametrize(
    ("feature", "warning"),
    [("shutdown_sleep_seconds", "sleep_missing"), ("shutdown_drain_seconds", "drain_missing")],
)
def test_missing_timing_flag_keeps_the_assigned_mode(tmp_path, feature, warning):
    decision = PolicyAdapter.offline(write_document(tmp_path, drop_feature(feature))).evaluate("lab-short-0001", TRAITS)

    assert decision.source == "offline"
    assert decision.mode == VARIANT_TO_MODE[decision.variant]
    assert (decision.sleep_seconds, decision.drain_seconds) == (12.0, 25.0)
    assert decision.warnings == (warning,)


def test_missing_mode_flag_falls_back_with_reason(tmp_path):
    decision = PolicyAdapter.offline(write_document(tmp_path, drop_feature("shutdown_mode"))).evaluate("lab-short-0001", TRAITS)

    assert decision.source == "fallback"
    assert decision.mode == "prestop_sleep"
    assert decision.fallback_reason == "shutdown_mode_missing"
    assert decision.exposure == "flag_missing"


def test_revision_is_normalised_to_utc_isoformat(tmp_path):
    path = write_document(tmp_path, lambda d: d.update(updated_at="2026-11-26T00:00:00Z"))
    assert PolicyAdapter.offline(path).evaluate("lab-short-0001", TRAITS).environment_revision == "2026-11-26T00:00:00+00:00"


@pytest.mark.parametrize("value", ["Drain_Then_Exit", None, 3])
def test_mode_fallback_sets_both_source_and_reason(tmp_path, value):
    def mutate(document):
        state = next(s for s in document["feature_states"] if s["feature"]["name"] == "shutdown_mode")
        state["multivariate_feature_state_values"] = []
        state["feature_state_value"] = value
    decision = PolicyAdapter.offline(write_document(tmp_path, mutate)).evaluate("lab-short-0001", TRAITS)
    assert decision.source == "fallback"
    assert decision.fallback_reason == "shutdown_mode_unknown_value"
