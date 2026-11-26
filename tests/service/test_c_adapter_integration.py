"""End-to-end A <-> C <-> B integration tests using merged flagsmith_integration and runner (A03, A07-A10, C02)."""

from __future__ import annotations

import asyncio
import copy
import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from flagsmith_integration.adapter import PolicyAdapter as CPolicyAdapter
from runner.sample_service import collect_service_evidence
from sample_service.app import SampleServiceController
from sample_service.config import RunContext, ServiceConfig, ShutdownMode
from sample_service.evidence import EvidenceLogger, parse_evidence_jsonl
from sample_service.policy import BoundedPolicyEvaluator, CPolicyAdapterBridge, load_policy_adapter

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FIXTURE_PATH = ROOT_DIR / "flagsmith_integration" / "fixtures" / "environment.lab-short.synthetic.json"
DECISIONS_FIXTURE_PATH = ROOT_DIR / "flagsmith_integration" / "fixtures" / "policy_decisions.synthetic.json"


def _load_env_doc() -> dict[str, Any]:
    return json.loads(ENV_FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_all_c_synthetic_decision_cases_match_through_a_bridge() -> None:
    """All 15 cases in C's policy_decisions.synthetic.json match through A's CPolicyAdapterBridge & evaluator."""
    fixture = json.loads(DECISIONS_FIXTURE_PATH.read_text(encoding="utf-8"))
    valid_adapter = CPolicyAdapter.offline(ENV_FIXTURE_PATH)
    missing_adapter = CPolicyAdapter.offline(ROOT_DIR / "does-not-exist.json")

    bridge_checked = 0
    evaluator_checked = 0
    for case in fixture["cases"]:
        inp = case["input"]
        expected = case["decision"]
        env_file = inp.get("environment_file")
        adapter = valid_adapter if env_file == "environment.lab-short.synthetic.json" else missing_adapter
        identity = inp["identity"]
        traits = inp.get("traits") or {}

        # 1. Direct bridge check covers ALL 15 cases (including invalid identity, invalid list trait, missing file).
        bridged = CPolicyAdapterBridge(adapter).evaluate_shutdown_policy(identity, traits)
        assert bridged.mode == expected["mode"]
        assert bridged.prestop_sleep_seconds == expected["sleep_seconds"]
        assert bridged.drain_timeout_seconds == expected["drain_seconds"]
        assert bridged.evaluation_source == expected["source"]
        assert bridged.cache_revision == expected["environment_revision"]
        assert bridged.variant == expected["variant"]
        assert bridged.experiment_id == expected["experiment_id"]
        assert bridged.exposure_status == expected["exposure"]
        assert bridged.error == expected["fallback_reason"]
        bridge_checked += 1

        # 2. Full BoundedPolicyEvaluator check for valid pod identity + string traits.
        if (
            env_file == "environment.lab-short.synthetic.json"
            and isinstance(identity, str)
            and identity.strip()
            and isinstance(traits.get("workload_profile"), str)
        ):
            cfg = ServiceConfig(
                identity=identity,
                workload_profile=traits["workload_profile"],
                run_context=RunContext.OFFLINE,
            )
            decision = await BoundedPolicyEvaluator(cfg, adapter=adapter).evaluate()
            assert decision.mode.value == expected["mode"]
            assert decision.prestop_sleep_seconds == expected["sleep_seconds"]
            assert decision.drain_timeout_seconds == expected["drain_seconds"]
            assert decision.evaluation_source == expected["source"]
            assert decision.cache_revision == expected["environment_revision"]
            assert decision.variant == expected["variant"]
            assert decision.experiment_id == expected["experiment_id"]
            assert decision.exposure_status == expected["exposure"]
            assert decision.fallback_reason == expected["fallback_reason"]
            evaluator_checked += 1

    assert bridge_checked == len(fixture["cases"]) == 15
    assert evaluator_checked >= 12


@pytest.mark.asyncio
async def test_live_flagsmith_sdk_flag_flip_and_exposure_flush_end_to_end() -> None:
    """A03/A12/C02: Running service picks up live Flagsmith flag flip after refresh and flushes $flag_exposure."""
    from tests.experiments.flagsmith_fake_api import FakeFlagsmith

    initial_doc = _load_env_doc()
    # Force deterministic initial mode = prestop_sleep (no multivariate splits) with fast test timings.
    for fs in initial_doc["feature_states"]:
        name = fs["feature"]["name"]
        if name == "shutdown_mode":
            fs["feature_state_value"] = "prestop_sleep"
            fs["multivariate_feature_state_values"] = []
        elif name == "shutdown_sleep_seconds":
            fs["feature_state_value"] = 0.08
        elif name == "shutdown_drain_seconds":
            fs["feature_state_value"] = 1.5
    initial_doc["updated_at"] = "2026-11-26T10:00:00+00:00"

    fake_api = FakeFlagsmith(document=copy.deepcopy(initial_doc)).start()
    c_adapter = CPolicyAdapter.local(
        "ser.synthetic_local_test_key",
        api_url=fake_api.api_url,
        events_api_url=fake_api.base_url,
        refresh_seconds=0.1,
    )
    log_buf = io.StringIO()
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-live-sdk-flip",
        run_id="run-live-flip-1",
        identity="sim-long_requests-flip-001",
        workload_profile="long_requests",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(
        cfg,
        policy_adapter=c_adapter,
        evidence=EvidenceLogger(cfg, stream=log_buf),
    )
    _, port = await ctrl.start()
    try:
        # Startup MUST NOT evaluate flags or send exposure events.
        assert ctrl.decision is None
        assert fake_api.events() == []

        # Flip the live Flagsmith environment document WHILE the pod is already running (zero restart!).
        flipped_doc = copy.deepcopy(initial_doc)
        flipped_doc["updated_at"] = "2026-11-26T10:05:00+00:00"
        for fs in flipped_doc["feature_states"]:
            if fs["feature"]["name"] == "shutdown_mode":
                fs["feature_state_value"] = "sleep_then_drain"
                fs["multivariate_feature_state_values"] = [
                    {
                        "id": 101,
                        "mv_fs_value_uuid": "00000000-0000-4000-8000-000000000101",
                        "percentage_allocation": 100.0,
                        "multivariate_feature_option": {
                            "value": "sleep_then_drain",
                            "key": "sleep_then_drain",
                        },
                    }
                ]
        fake_api.document = flipped_doc

        # Wait until C's local refresh poller picks up the new revision.
        deadline = asyncio.get_running_loop().time() + 3.0
        while asyncio.get_running_loop().time() < deadline:
            if c_adapter._revision() == "2026-11-26T10:05:00+00:00":
                break
            await asyncio.sleep(0.05)
        assert c_adapter._revision() == "2026-11-26T10:05:00+00:00"

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=3.0) as client:
            inflight = asyncio.create_task(
                client.get("/work", params={"duration_ms": 260}, headers={"X-Request-ID": "req-flip-1"})
            )
            await asyncio.sleep(0.03)
            prestop = await client.get("/lifecycle/prestop")
            assert prestop.status_code == 200
            dec = prestop.json()["decision"]
            assert dec["mode"] == "sleep_then_drain"
            assert dec["evaluation_source"] == "local"
            assert dec["cache_revision"] == "2026-11-26T10:05:00+00:00"
            assert dec["exposure_status"] == "queued"
            assert dec["variant"] == "sleep_then_drain"
            assert dec["experiment_id"] == 9001

            sig_task = asyncio.create_task(ctrl.handle_sigterm())
            resp = await inflight
            await sig_task

            assert resp.status_code == 200
            assert resp.headers.get("connection", "").lower() == "close"

        # Exposure event must have been flushed by evaluator.close() before process_exiting!
        events = fake_api.events()
        assert len(events) == 1
        assert events[0]["event"] == "$flag_exposure"
        assert events[0]["feature_name"] == "shutdown_mode"
        assert events[0]["identifier"] == "sim-long_requests-flip-001"
        assert events[0]["value"] == "sleep_then_drain"
        assert events[0]["metadata"]["experiment_id"] == 9001

        # B's real runner.sample_service.collect_service_evidence must parse A's stdout cleanly!
        service_ev = collect_service_evidence(
            [(1000, log_buf.getvalue())],
            run_id="run-live-flip-1",
            original_pod_uids=frozenset({"pod-live-sdk-flip"}),
        )
        assert len(service_ev.shutdown_events) == 1
        assert service_ev.shutdown_events[0].kind == "shutdown_mode_applied"
        assert service_ev.shutdown_events[0].applied_mode == "sleep_then_drain"
        assert "req-flip-1" in service_ev.completed_request_ids

        # Process exiting event records bounded policy flush duration.
        parsed = parse_evidence_jsonl(log_buf.getvalue())
        exit_ev = [e for e in parsed if e["event"] == "process_exiting"][0]
        assert exit_ev["policy_flush_duration_ms"] >= 0.0
        assert exit_ev["policy_flush_error"] is None
    finally:
        await ctrl.cleanup()
        fake_api.stop()


@pytest.mark.asyncio
async def test_fallback_from_c_init_error_reconciles_with_b_as_shutdown_mode_fallback() -> None:
    """A07 + B01: Non-'ser.' key in C's PolicyAdapter falls back cleanly and B flags shutdown_mode_fallback."""
    bad_c_adapter = CPolicyAdapter.local("not-a-server-key")
    log_buf = io.StringIO()
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-bad-key",
        run_id="run-bad-key-1",
        identity="sim-short_api-bad-key",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(
        cfg,
        policy_adapter=bad_c_adapter,
        evidence=EvidenceLogger(cfg, stream=log_buf),
    )
    _, port = await ctrl.start()
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=3.0) as client:
            # Evaluate directly (bypassing 12s prestop sleep in test by checking evaluator directly
            # and invoking SIGTERM fallback path with zero sleep).
            decision = await ctrl.evaluator.evaluate()
            assert decision.mode == ShutdownMode.PRESTOP_SLEEP
            assert decision.evaluation_source == "fallback_unavailable_data"
            assert decision.fallback_reason == "local_init_error:ValueError"
            ctrl.decision = decision
            ctrl._emit_decision(decision)
            await ctrl.handle_sigterm()

        service_ev = collect_service_evidence(
            [(500, log_buf.getvalue())],
            run_id="run-bad-key-1",
            original_pod_uids=frozenset({"pod-bad-key"}),
        )
        assert len(service_ev.shutdown_events) == 1
        assert service_ev.shutdown_events[0].kind == "shutdown_mode_fallback"
        assert service_ev.shutdown_events[0].applied_mode == "prestop_sleep"
    finally:
        await ctrl.cleanup()


def test_load_policy_adapter_skips_flagsmith_when_force_mode_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """A09: Forced `none` demo and `replay` runs skip Flagsmith SDK initialization completely."""
    called = False

    def fail_from_env(*args: Any, **kwargs: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("from_env must not be called when force_mode is set")

    monkeypatch.setattr(CPolicyAdapter, "from_env", classmethod(fail_from_env))
    cfg_none = ServiceConfig(run_context=RunContext.DEMO, force_mode="none")
    cfg_replay = ServiceConfig(run_context=RunContext.REPLAY, force_mode="sleep_then_drain")

    assert load_policy_adapter(cfg_none) is None
    assert load_policy_adapter(cfg_replay) is None
    assert called is False
    # Also confirm CPolicyAdapterBridge exposes close() cleanly.
    bridge = CPolicyAdapterBridge(CPolicyAdapter.offline(ENV_FIXTURE_PATH))
    bridge.close(1.0)
