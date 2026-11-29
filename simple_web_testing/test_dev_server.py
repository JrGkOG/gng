"""Tests for the standalone `simple_web_testing/dev_server.py` manual feature-flag sandbox."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from api.dr_doom_api.models import RunRecord
from simple_web_testing.dev_server import create_dev_app


def _client(tmp_path: Path, time_scale: float = 0.025) -> TestClient:
    app = create_dev_app(state_dir=tmp_path / "sandbox", time_scale=time_scale)
    return TestClient(app)


def test_dev_health_and_manual_flag_switching(tmp_path: Path) -> None:
    client = _client(tmp_path)

    health = client.get("/dev-api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["flagsmith_keys_used"] is False

    initial = client.get("/dev-api/flags")
    assert initial.status_code == 200
    assert initial.json()["rehearsals_enabled"] is True
    assert initial.json()["shutdown_mode"] == "sleep_then_drain"
    assert initial.json()["revision"] == 1

    updated = client.post(
        "/dev-api/flags",
        json={
            "shutdown_mode": "prestop_sleep",
            "prestop_sleep_seconds": 10.0,
            "drain_timeout_seconds": 20.0,
            "profile": "short_api",
        },
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["shutdown_mode"] == "prestop_sleep"
    assert body["prestop_sleep_seconds"] == 10.0
    assert body["drain_timeout_seconds"] == 20.0
    assert body["profile"] == "short_api"
    assert body["revision"] == 2

    # Invalid sleep > 15s or synthetic_users > 100 are rejected by Pydantic bounds.
    bad = client.post("/dev-api/flags", json={"prestop_sleep_seconds": 99})
    assert bad.status_code == 422
    bad_users = client.post("/dev-api/flags", json={"synthetic_users": 500})
    assert bad_users.status_code == 422
    bad_conc = client.post("/dev-api/flags", json={"concurrency": 0})
    assert bad_conc.status_code == 422

    # Valid synthetic user load update persists and bumps revision.
    load_update = client.post(
        "/dev-api/flags",
        json={"synthetic_users": 48, "concurrency": 32, "slow_request_pct": 20},
    )
    assert load_update.status_code == 200
    assert load_update.json()["synthetic_users"] == 48
    assert load_update.json()["concurrency"] == 32
    assert load_update.json()["slow_request_pct"] == 20
    assert load_update.json()["revision"] == 3


def test_kill_switch_blocks_run_and_compare_with_409(tmp_path: Path) -> None:
    client = _client(tmp_path)
    off = client.post("/dev-api/flags", json={"rehearsals_enabled": False})
    assert off.status_code == 200
    assert off.json()["rehearsals_enabled"] is False

    blocked_run = client.post("/dev-api/run", json={"seed": 108})
    assert blocked_run.status_code == 409
    assert blocked_run.json()["error"] == "gate_disabled"

    blocked_cmp = client.post("/dev-api/compare-all", json={"seed": 108})
    assert blocked_cmp.status_code == 409
    assert blocked_cmp.json()["error"] == "gate_disabled"

    blocked_batch = client.post("/dev-api/simulate-batch", json={"identity_count": 3})
    assert blocked_batch.status_code == 409
    assert blocked_batch.json()["error"] == "gate_disabled"


def test_live_local_sandbox_run_none_drops_and_sleep_then_drain_saves_all(tmp_path: Path) -> None:
    client = _client(tmp_path, time_scale=0.025)

    # 1) Switch to `none` on long_requests: immediate SIGTERM must drop requests.
    client.post("/dev-api/flags", json={"shutdown_mode": "none", "profile": "long_requests"})
    none_res = client.post("/dev-api/run", json={"seed": 108})
    assert none_res.status_code == 200
    none_body = none_res.json()
    assert none_body["summary"]["requests_failed"] > 0
    # Produced record must pass the shared FastAPI v1 RunRecord validator!
    validated_none = RunRecord.model_validate(none_body["record"])
    assert validated_none.assignment.assigned_mode == "none"
    assert validated_none.synthetic is True
    assert none_body["summary"]["synthetic"] is True
    run_file = tmp_path / "sandbox" / "runs" / f"run-record-{validated_none.run_id}.json"
    saved = json.loads(run_file.read_text(encoding="utf-8"))
    assert saved["synthetic"] is True
    saved["synthetic"] = False
    run_file.write_text(json.dumps(saved), encoding="utf-8")
    assert client.get(f"/dev-api/runs/{validated_none.run_id}").json()["synthetic"] is True

    # 2) Switch to `sleep_then_drain`: all 8 requests must succeed with 0 drops.
    client.post(
        "/dev-api/flags",
        json={
            "shutdown_mode": "sleep_then_drain",
            "prestop_sleep_seconds": 12.0,
            "drain_timeout_seconds": 25.0,
            "profile": "long_requests",
        },
    )
    safe_res = client.post("/dev-api/run", json={"seed": 108})
    assert safe_res.status_code == 200
    safe_body = safe_res.json()
    assert safe_body["summary"]["requests_failed"] == 0
    assert safe_body["summary"]["requests_completed"] == safe_body["summary"]["requests_total"]
    validated_safe = RunRecord.model_validate(safe_body["record"])
    assert validated_safe.assignment.assigned_mode == "sleep_then_drain"

    # 3) Runs endpoint returns both sandbox runs cleanly.
    listed = client.get("/dev-api/runs")
    assert listed.status_code == 200
    assert len(listed.json()["runs"]) == 2
    assert all(row["synthetic"] is True for row in listed.json()["runs"])


def test_compare_all_runs_all_four_modes_on_same_workload(tmp_path: Path) -> None:
    client = _client(tmp_path, time_scale=0.025)
    res = client.post("/dev-api/compare-all", json={"seed": 108})
    assert res.status_code == 200
    body = res.json()
    assert all(row["record"]["synthetic"] is True for row in body["comparisons"])
    by_mode = {row["mode"]: row["summary"] for row in body["comparisons"]}
    assert set(by_mode.keys()) == {"none", "prestop_sleep", "drain_then_exit", "sleep_then_drain"}
    assert by_mode["none"]["requests_failed"] > 0
    assert by_mode["prestop_sleep"]["requests_failed"] > 0
    assert by_mode["sleep_then_drain"]["requests_failed"] == 0
    assert by_mode["sleep_then_drain"]["requests_completed"] == by_mode["sleep_then_drain"]["requests_total"]


def test_adjustable_synthetic_users_and_multi_identity_batch(tmp_path: Path) -> None:
    client = _client(tmp_path, time_scale=0.025)

    # Scale synthetic users up to 36 with concurrency 24 and verify RunRecord reflects exact settings.
    upd = client.post(
        "/dev-api/flags",
        json={
            "shutdown_mode": "sleep_then_drain",
            "profile": "long_requests",
            "synthetic_users": 36,
            "concurrency": 24,
            "slow_request_pct": 25,
        },
    )
    assert upd.status_code == 200

    scaled_run = client.post("/dev-api/run", json={"seed": 202})
    assert scaled_run.status_code == 200
    rec = RunRecord.model_validate(scaled_run.json()["record"])
    assert rec.synthetic is True
    assert len(rec.requests) == 36
    assert rec.client_settings.concurrency == 24
    assert "dev_sandbox_synthetic_users_36" in rec.exclusions
    assert scaled_run.json()["summary"]["requests_failed"] == 0
    assert scaled_run.json()["summary"]["requests_completed"] == 36

    # Simulate a 6-identity batch across the 3 experiment arms (2 per arm).
    client.post("/dev-api/flags", json={"synthetic_users": 12, "concurrency": 12, "slow_request_pct": 25})
    batch = client.post("/dev-api/simulate-batch", json={"identity_count": 6, "seed_start": 900001})
    assert batch.status_code == 200
    body = batch.json()
    assert body["synthetic"] is True
    assert body["identity_count"] == 6
    assert len(body["runs"]) == 6
    identities = {row["identity"] for row in body["runs"]}
    assert len(identities) == 6
    assert all(row["record"]["synthetic"] is True for row in body["runs"])
    assert set(body["arms"].keys()) == {"prestop_sleep", "sleep_then_drain", "drain_then_exit"}
    assert all(arm["identities"] == 2 for arm in body["arms"].values())
    assert body["arms"]["sleep_then_drain"]["requests_failed"] == 0
    assert body["arms"]["sleep_then_drain"]["zero_drop_runs"] == 2
    assert body["arms"]["prestop_sleep"]["requests_failed"] > 0

    # Batch supports explicit profile override (e.g. short_api) without mutating saved flags.
    short_batch = client.post(
        "/dev-api/simulate-batch",
        json={"identity_count": 3, "seed_start": 910001, "profile": "short_api"},
    )
    assert short_batch.status_code == 200
    short_body = short_batch.json()
    assert short_body["synthetic"] is True
    assert all(row["record"]["profile"] == "short_api" for row in short_body["runs"])
    assert client.get("/dev-api/flags").json()["profile"] == "long_requests"
