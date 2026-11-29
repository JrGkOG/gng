import json

import pytest
from fastapi.testclient import TestClient

from api.dr_doom_api.app import create_app
from api.dr_doom_api.results_export import build_results, main
from tests.experiments.test_compare_report import campaign, completed


@pytest.fixture
def root(tmp_path):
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
    results = build_results([root], {})
    a = arms(results)
    assert results["protocol_version"] == "c06-v1-fallback" and results["synthetic"] is False
    assert (a["sleep_then_drain"]["valid_runs"], a["sleep_then_drain"]["conversions"]) == (2, 2)
    assert (a["prestop_sleep"]["valid_runs"], a["prestop_sleep"]["conversions"], a["prestop_sleep"]["role"]) == (1, 0, "control")
    assert a["drain_then_exit"]["excluded"] == {
        "fallback": 0, "timing_warning": 1, "mode_mismatch": 1, "evidence": 1, "delivery": 1,
    }
    assert a["drain_then_exit"]["valid_runs"] == 0


def test_without_c_decision_nothing_is_selected_and_native_is_not_reported(root):
    env = build_results([root], {})["environments"][0]
    assert env["decision"]["selected_mode"] is None
    assert env["decision"]["reason"] == "insufficient_sample"
    assert all(arm["native"] == {"win_probability_vs_control": None, "lift_interval": None} for arm in env["arms"])


def test_c_decision_and_native_statistics_are_passed_through(root):
    decisions = {"lab-short": {
        "decision": {"selected_mode": "sleep_then_drain", "reason": "one_arm_qualified",
                     "unresolved_between_arms": False, "label": "exploratory"},
        "native": {"sleep_then_drain": {"win_probability_vs_control": 0.97, "lift_interval": [0.05, 0.31]}},
    }}
    results = build_results([root], decisions)
    assert results["environments"][0]["decision"]["selected_mode"] == "sleep_then_drain"
    assert arms(results)["sleep_then_drain"]["native"]["win_probability_vs_control"] == 0.97


def test_a_decision_that_breaks_section_7_is_refused(root):
    bad = {"lab-short": {"decision": {"selected_mode": "sleep_then_drain", "reason": "insufficient_sample",
                                      "unresolved_between_arms": False, "label": "exploratory"}}}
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
