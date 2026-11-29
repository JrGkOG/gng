import json

import pytest
from fastapi.testclient import TestClient

from api.dr_doom_api.app import create_app
from api.dr_doom_api.results_export import build_results, main
from experiments.compare_store import Campaign, open_campaign
from tests.experiments import test_compare_report as report_tests
from tests.experiments.test_compare_report import campaign, completed

DECISION = {"selected_mode": "sleep_then_drain", "reason": "one_arm_qualified",
            "unresolved_between_arms": False, "label": "exploratory"}


def record(experiment_id, environment="lab-short", **extra):
    return {"experiment_id": experiment_id, "environment": environment, "decision": DECISION} | extra


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(report_tests, "CAMPAIGN", Campaign(
        "c06-v1-fallback", "lab-short", "short_api", "dr-doom-sample:local", "sha256:abc", experiment_id=2451))
    return campaign(tmp_path / "lab-short", [
        completed("a1", "sleep_then_drain"),
        completed("a2", "sleep_then_drain"),
        completed("b1", "prestop_sleep", converted=False, reason="request_failed"),
        completed("c1", "drain_then_exit", eligible=False, converted=False, reason="mode_mismatch"),
        completed("c2", "drain_then_exit", eligible=False, converted=False, reason="timing_warning"),
        completed("c3", "drain_then_exit", eligible=False, converted=False, reason="rollout_not_observed"),
        completed("c4", "drain_then_exit"),
    ], receipt_statuses={"c4": "rejected"})


def arms(results):
    return {arm["mode"]: arm for arm in results["environments"][0]["arms"]}


def test_counts_and_exclusions_come_from_the_campaign(root):
    results = build_results([root], [])
    a = arms(results)
    assert results["protocol_version"] == "c06-v1-fallback" and results["synthetic"] is False
    assert (a["sleep_then_drain"]["valid_runs"], a["sleep_then_drain"]["conversions"]) == (2, 2)
    assert (a["prestop_sleep"]["valid_runs"], a["prestop_sleep"]["conversions"], a["prestop_sleep"]["role"]) == (1, 0, "control")
    assert a["drain_then_exit"]["excluded"] == {
        "fallback": 0, "timing_warning": 1, "mode_mismatch": 1, "evidence": 1, "delivery": 1,
    }
    assert a["drain_then_exit"]["valid_runs"] == 0


def test_without_c_decision_nothing_is_selected_and_native_is_not_reported(root):
    env = build_results([root], [])["environments"][0]
    assert env["decision"]["selected_mode"] is None
    assert env["decision"]["reason"] == "insufficient_sample"
    assert all(arm["native"] == {"win_probability_vs_control": None, "lift_interval": None} for arm in env["arms"])


def test_c_decision_and_native_statistics_are_passed_through(root):
    decisions = [record(2451, native={
        "sleep_then_drain": {"win_probability_vs_control": 0.97, "lift_interval": [0.05, 0.31]}})]
    results = build_results([root], decisions)
    assert results["environments"][0]["decision"]["selected_mode"] == "sleep_then_drain"
    assert arms(results)["sleep_then_drain"]["native"]["win_probability_vs_control"] == 0.97


def test_a_decision_that_breaks_section_7_is_refused(root):
    bad = [record(2451) | {"decision": DECISION | {"reason": "insufficient_sample"}}]
    with pytest.raises(ValueError):
        build_results([root], bad)


def test_empty_environment_is_listed_and_the_api_serves_the_file(root, tmp_path):
    out = tmp_path / "results.json"
    assert main([str(root), "--out", str(out), "--empty", "lab-long=long_requests"]) == 0
    served = TestClient(create_app(results_file=out)).get("/api/v1/results")
    assert served.status_code == 200
    body = served.json()
    assert [e["environment"] for e in body["environments"]] == ["lab-short", "lab-long"]
    assert body["environments"][1]["arms"] == []
    assert json.loads(out.read_text())["protocol_version"] == "c06-v1-fallback"


def test_bad_input_exits_2_without_writing(tmp_path, capsys):
    out = tmp_path / "results.json"
    assert main([str(tmp_path / "missing"), "--out", str(out)]) == 2
    assert not out.exists()


@pytest.mark.parametrize("decisions, message", [
    ([{"environment": "lab-short", "decision": DECISION}], "no experiment_id"),
    ([record(9999)], "match no campaign"),
    ([record(2451), record(2451)], "more than one decision"),
    ({"lab-short": {"decision": DECISION}}, "list of records"),
])
def test_decisions_must_name_the_campaigns_experiment(root, decisions, message):
    with pytest.raises(ValueError, match=message):
        build_results([root], decisions)


def test_pilot_and_scored_campaigns_in_one_environment_keep_their_own_decisions(tmp_path, monkeypatch):
    roots = []
    for name, experiment_id in (("pilot", 2447), ("scored", 2451)):
        monkeypatch.setattr(report_tests, "CAMPAIGN", Campaign(
            "c06-v1-fallback", "Development", "short_api", "dr-doom-sample:local", "sha256:abc",
            experiment_id=experiment_id))
        roots.append(campaign(tmp_path / name, [completed(f"{name}-1", "sleep_then_drain")]))

    pilot, scored = roots
    decision = [record(2451, environment="Development")]

    # Exported alone, the scored campaign gets its own decision.
    [env] = build_results([scored], decision)["environments"]
    assert env["decision"]["selected_mode"] == "sleep_then_drain"
    # The scored decision can never land on the pilot, which has a different experiment ID.
    with pytest.raises(ValueError, match="match no campaign"):
        build_results([pilot], decision)
    # Both together would give two "Development" rows the UI can't tell apart.
    with pytest.raises(ValueError, match="export the scored campaign by itself"):
        build_results([pilot, scored], decision)


def test_an_empty_entry_may_not_collide_with_a_campaign(root):
    with pytest.raises(ValueError, match="appears more than once"):
        build_results([root], [], empty={"lab-short": "short_api"})
