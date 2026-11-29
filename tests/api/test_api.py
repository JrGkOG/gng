import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.dr_doom_api.app import create_app

ROOT = Path(__file__).resolve().parents[2]


def client(tmp_path=None, **kw):
    return TestClient(create_app(**kw))


def test_lists_b_fixture_run():
    body = client().get("/api/v1/runs").json()
    assert body["schema_version"] == 1
    run = body["runs"][0]
    assert run["run_id"] == "example-001" and run["synthetic"] is True
    assert run["requests_completed"] == 1


def test_unknown_run_is_explicit_404():
    r = client().get("/api/v1/runs/nope")
    assert r.status_code == 404 and r.json()["error"] == "run_not_found"


def test_results_fixture_validates_and_stays_synthetic():
    body = client().get("/api/v1/results").json()
    assert body["synthetic"] is True and body["protocol_version"] == "c06-v1"
    empty = body["environments"][1]
    assert empty["arms"] == [] and empty["decision"] == {
        "selected_mode": None, "reason": "insufficient_sample", "unresolved_between_arms": False,
        "label": "synthetic fixture, not a result"}


def _fixture():
    return json.loads((ROOT / "contracts" / "fixtures" / "results.synthetic.json").read_text())


@pytest.mark.parametrize("break_it", [
    lambda d: d["environments"][1]["decision"].update(selected_mode="prestop_sleep"),  # mode without a qualifier
    lambda d: d["environments"][0]["arms"][0].update(conversions=99),                 # more conversions than runs
    lambda d: d["environments"][0]["decision"].update(reason="made_up"),              # unknown reason
    lambda d: d.update(protocol_version="c06-v2"),                                    # unknown protocol
])
def test_results_that_break_section_7_are_an_error_not_a_display(tmp_path, break_it):
    data = _fixture()
    break_it(data)
    f = tmp_path / "results.json"
    f.write_text(json.dumps(data))
    r = TestClient(create_app(results_file=f), raise_server_exceptions=False).get("/api/v1/results")
    assert r.status_code == 500


def test_missing_results_are_not_faked(tmp_path):
    r = client(results_file=tmp_path / "none.json").get("/api/v1/results")
    assert r.status_code == 404 and r.json()["error"] == "results_unavailable"


def test_invalid_evidence_is_an_error(tmp_path):
    (tmp_path / "run-record.bad.json").write_text('{"schema_version": 1}')
    r = TestClient(create_app(runs_dir=tmp_path), raise_server_exceptions=False).get("/api/v1/runs")
    assert r.status_code == 500 and r.json()["error"] == "invalid_evidence"


def test_start_is_not_pretended():
    assert client().post("/api/v1/runs").status_code == 501


def test_unknown_fields_are_dropped_and_logged(tmp_path, caplog):
    import json
    from pathlib import Path
    rec = json.loads((Path(__file__).parents[2] / "runner/fixtures/run-record.example.json").read_text())
    rec["future_field"] = 1
    rec["assignment"]["extra"] = "x"
    (tmp_path / "run-record.x.json").write_text(json.dumps(rec))
    body = TestClient(create_app(runs_dir=tmp_path)).get("/api/v1/runs/example-001").json()
    assert "future_field" not in body and "extra" not in body["assignment"]
    assert "assignment.extra" in caplog.text and "future_field" in caplog.text


def test_health():
    assert client().get("/health").json() == {"status": "ok"}


def test_fallback_protocol_results_are_served(tmp_path):
    data = _fixture()
    data["protocol_version"] = "c06-v1-fallback"
    f = tmp_path / "results.json"
    f.write_text(json.dumps(data))
    r = client(results_file=f).get("/api/v1/results")
    assert r.status_code == 200 and r.json()["protocol_version"] == "c06-v1-fallback"


def test_results_with_a_repeated_environment_are_an_error(tmp_path):
    data = _fixture()
    data["environments"].append(data["environments"][0])
    f = tmp_path / "results.json"
    f.write_text(json.dumps(data))
    r = TestClient(create_app(results_file=f), raise_server_exceptions=False).get("/api/v1/results")
    assert r.status_code == 500
