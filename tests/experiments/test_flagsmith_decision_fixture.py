"""The committed decision fixture A consumes must match what the adapter produces."""

import json
from pathlib import Path

from flagsmith_integration.decision_fixture import ENVIRONMENT_FIXTURE, build_cases

DECISIONS = Path(__file__).parents[2] / "flagsmith_integration/fixtures/policy_decisions.synthetic.json"
VOLATILE = {"evaluated_at"}


def strip(decision: dict) -> dict:
    return {k: v for k, v in decision.items() if k not in VOLATILE}


def test_committed_fixture_matches_adapter_output():
    committed = json.loads(DECISIONS.read_text())
    assert committed["synthetic"] is True
    assert committed["environment_fixture"] == ENVIRONMENT_FIXTURE.name
    fresh = build_cases()
    assert [c["input"] for c in committed["cases"]] == [c["input"] for c in fresh]
    assert [strip(c["decision"]) for c in committed["cases"]] == [strip(c["decision"]) for c in fresh]


def test_fixture_covers_every_arm_and_the_fallbacks():
    cases = json.loads(DECISIONS.read_text())["cases"]
    modes = {c["decision"]["mode"] for c in cases if c["decision"]["source"] == "offline"}
    reasons = {c["decision"]["fallback_reason"] for c in cases if c["decision"]["source"] == "fallback"}
    assert modes == {"prestop_sleep", "sleep_then_drain", "drain_then_exit"}
    assert {"invalid_identity", "invalid_traits"} <= reasons
    assert any(r.startswith("offline_file_unavailable") for r in reasons)
