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


def test_fixture_has_lookup_cases_that_never_queue():
    lookups = json.loads(DECISIONS.read_text())["lookup_cases"]
    exposures = {c["decision"]["exposure"] for c in lookups}
    assert exposures <= {"lookup_only", "not_tracked_offline", "not_evaluated"}
    assert any(c["decision"]["source"] == "fallback" for c in lookups)


def test_fixture_has_open_and_closed_gate_cases():
    gates = json.loads(DECISIONS.read_text())["gate_cases"]
    by_name = {c["name"]: c["gate"] for c in gates}
    assert by_name["rehearsals_on"]["enabled"] is True and by_name["rehearsals_on"]["reason"] is None
    assert by_name["rehearsals_off"] == {**by_name["rehearsals_off"], "enabled": False, "reason": "rehearsals_disabled"}
    assert by_name["no_document"]["enabled"] is False
    assert by_name["no_document"]["reason"].startswith("offline_file_unavailable")


def test_committed_lookup_and_gate_cases_match_adapter_output():
    from flagsmith_integration.decision_fixture import build_gate_cases, build_lookup_cases

    committed = json.loads(DECISIONS.read_text())
    assert [strip(c["decision"]) for c in committed["lookup_cases"]] == [strip(c["decision"]) for c in build_lookup_cases()]
    assert [{**c, "gate": {k: v for k, v in c["gate"].items() if k != "checked_at"}} for c in committed["gate_cases"]] == [
        {**c, "gate": {k: v for k, v in c["gate"].items() if k != "checked_at"}} for c in build_gate_cases()
    ]


def test_fallback_source_iff_fallback_reason_for_every_case():
    # B's scoring exclusion rule: source == "fallback" exactly when fallback_reason is set.
    committed = json.loads(DECISIONS.read_text())
    for case in committed["cases"] + committed["lookup_cases"]:
        decision = case["decision"]
        assert (decision["source"] == "fallback") == (decision["fallback_reason"] is not None), case
