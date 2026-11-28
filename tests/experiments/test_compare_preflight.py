import copy
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from experiments.compare_preflight import (
    active_experiment, check_environment_document, check_gate, fetch_environment_document, mode_problem,
)
from experiments.compare_protocol import frozen_profile
from runner.profiles import TrafficProfile

FIXTURE = Path(__file__).parents[2] / "flagsmith_integration/fixtures/environment.lab-short.synthetic.json"
SHORT = frozen_profile("c06-v1", TrafficProfile.SHORT_API)


def lab_short_doc() -> dict:
    doc = json.loads(FIXTURE.read_text())
    doc["name"] = "lab-short"
    return doc


def feature(doc: dict, name: str) -> dict:
    return next(state for state in doc["feature_states"] if state["feature"]["name"] == name)


def test_lab_short_document_passes():
    assert check_environment_document(lab_short_doc(), SHORT) == ()


def test_active_experiment_is_required():
    doc = lab_short_doc()
    assert active_experiment(doc)[0] == 9001
    experiment = feature(doc, "shutdown_mode")["metadata"]["experiment"]
    experiment["in_experiment"] = False
    with pytest.raises(ValueError, match="active Flagsmith experiment"):
        active_experiment(doc)
    feature(doc, "shutdown_mode").pop("metadata")
    with pytest.raises(ValueError, match="active Flagsmith experiment"):
        active_experiment(doc)


def test_active_allocation_can_live_on_experiment_rollout_segment():
    doc = lab_short_doc()
    default = feature(doc, "shutdown_mode")
    rollout = copy.deepcopy(default)
    default["metadata"]["experiment"]["in_experiment"] = False
    default["multivariate_feature_state_values"] = []
    doc["project"]["segments"] = [{"feature_states": [rollout]}]
    assert active_experiment(doc) == (9001, rollout)
    assert mode_problem(rollout) is None


def test_treatment_allocation_must_be_equal_thirds():
    doc = lab_short_doc()
    feature(doc, "shutdown_mode")["multivariate_feature_state_values"][0]["percentage_allocation"] = 20
    assert "equal thirds" in mode_problem(active_experiment(doc)[1])


def test_wrong_environment_named_in_problem():
    doc = lab_short_doc()
    doc["name"] = "Development"

    problems = check_environment_document(doc, SHORT)

    assert any("Development" in p and "lab-short" in p for p in problems)


def test_mode_values_must_be_exactly_three_arms():
    doc = lab_short_doc()
    mode = feature(doc, "shutdown_mode")
    mode["multivariate_feature_state_values"] = [
        v for v in mode["multivariate_feature_state_values"]
        if v["multivariate_feature_option"]["value"] != "drain_then_exit"
    ]

    assert "shutdown_mode" in mode_problem(active_experiment(doc)[1])


def test_drain_must_be_25():
    doc = lab_short_doc()
    feature(doc, "shutdown_drain_seconds")["feature_state_value"] = 30

    assert any("shutdown_drain_seconds" in p for p in check_environment_document(doc, SHORT))


def test_sleep_as_numeric_string_is_accepted():
    doc = lab_short_doc()
    feature(doc, "shutdown_sleep_seconds")["feature_state_value"] = "12"

    assert check_environment_document(doc, SHORT) == ()


def test_missing_flag_is_a_problem():
    doc = lab_short_doc()
    doc["feature_states"] = [s for s in doc["feature_states"] if s["feature"]["name"] != "rehearsals_enabled"]

    assert any("rehearsals_enabled" in p for p in check_environment_document(doc, SHORT))


def test_gate_off_is_a_problem_and_on_is_not():
    assert check_gate(SimpleNamespace(enabled=False, reason="rehearsals_disabled")) == (
        "rehearsals_enabled is off (rehearsals_disabled)",
    )
    assert check_gate(SimpleNamespace(enabled=True, reason=None)) == ()


def test_fetch_sends_key_header_and_returns_document():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers["X-Environment-Key"]
        seen["path"] = request.url.path
        return httpx.Response(200, json={"name": "lab-short"})

    doc = fetch_environment_document("ser.secret-key", transport=httpx.MockTransport(handler))

    assert doc == {"name": "lab-short"}
    assert seen == {"key": "ser.secret-key", "path": "/api/v1/environment-document/"}


def test_fetch_error_never_contains_key():
    transport = httpx.MockTransport(lambda request: httpx.Response(401, text="ser.secret-key invalid"))

    with pytest.raises(ValueError) as error:
        fetch_environment_document("ser.secret-key", transport=transport)

    assert "401" in str(error.value)
    assert "secret-key" not in str(error.value)


def test_fetch_requires_server_key():
    with pytest.raises(ValueError, match="server-side"):
        fetch_environment_document("abc123", transport=httpx.MockTransport(lambda r: httpx.Response(200)))
