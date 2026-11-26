from fastapi.testclient import TestClient

from api.dr_doom_api.app import create_app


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
    assert body["synthetic"] is True and body["profiles"][0]["decision"] == "inconclusive"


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
