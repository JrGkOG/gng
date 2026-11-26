"""Acceptance tests for all four shutdown modes, keep-alive control, and evidence (A01-A03, A06, A10)."""

from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

import httpx
import pytest

from sample_service.app import SampleServiceController
from sample_service.config import RunContext, ServiceConfig, ShutdownMode
from sample_service.evidence import EvidenceLogger, parse_evidence_jsonl
from sample_service.policy import OfflineFixturePolicyAdapter, PolicyResult


class StaticPolicyAdapter:
    def __init__(self, mode: str, *, sleep_s: float = 0.15, drain_s: float = 1.5) -> None:
        self.mode = mode
        self.sleep_s = sleep_s
        self.drain_s = drain_s
        self.calls: int = 0

    def evaluate_shutdown_policy(self, identity: str, traits: dict[str, str]) -> PolicyResult:
        self.calls += 1
        return PolicyResult(
            mode=self.mode,
            prestop_sleep_seconds=self.sleep_s,
            drain_timeout_seconds=self.drain_s,
            evaluation_source="test_static_adapter",
            cache_revision="rev-test-1",
            exposure_status="recorded_local",
        )


@pytest.mark.asyncio
async def test_startup_never_evaluates_policy_until_prestop() -> None:
    """A03: Policy adapter must have 0 calls at startup and 1 call on preStop."""
    adapter = StaticPolicyAdapter("sleep_then_drain", sleep_s=0.05, drain_s=1.0)
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-a03",
        identity="sim-short_api-a03",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, policy_adapter=adapter, evidence=EvidenceLogger(cfg, stream=io.StringIO()))
    _, port = await ctrl.start()
    try:
        assert adapter.calls == 0
        assert ctrl.decision is None

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            ready = await client.get("/readyz")
            assert ready.status_code == 200
            assert adapter.calls == 0

            prestop = await client.get("/lifecycle/prestop")
            assert prestop.status_code == 200
            assert adapter.calls == 1
            assert ctrl.decision is not None
            assert ctrl.decision.mode == ShutdownMode.SLEEP_THEN_DRAIN

        await ctrl.handle_sigterm()
        assert adapter.calls == 1
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
async def test_none_mode_drops_active_requests_on_sigterm() -> None:
    """A02 & A10: `none` baseline exits immediately on SIGTERM and drops in-flight requests."""
    log_buf = io.StringIO()
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-none",
        run_context=RunContext.DEMO,
        force_mode="none",
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, evidence=EvidenceLogger(cfg, stream=log_buf))
    _, port = await ctrl.start()
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=2.0) as client:
            work_task = asyncio.create_task(
                client.get("/work", params={"duration_ms": 600}, headers={"X-Request-ID": "req-drop-1"})
            )
            await asyncio.sleep(0.06)
            assert ctrl.in_flight_count == 1

            prestop = await client.get("/lifecycle/prestop")
            assert prestop.status_code == 200
            await ctrl.handle_sigterm()

            with pytest.raises(httpx.HTTPError):
                await work_task

        events = parse_evidence_jsonl(log_buf.getvalue())
        names = [e["event"] for e in events]
        assert "request_accepted" in names
        assert "shutdown_mode_applied" in names
        completed = [e for e in events if e["event"] == "request_completed"]
        assert completed and completed[0]["aborted"] is True
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
async def test_prestop_sleep_serves_short_but_drops_long_requests() -> None:
    """A02 & A10: `prestop_sleep` completes short requests inside sleep, kills requests exceeding sleep."""
    adapter = StaticPolicyAdapter("prestop_sleep", sleep_s=0.18, drain_s=1.0)
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-prestop-sleep",
        identity="sim-long_requests-001",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, policy_adapter=adapter, evidence=EvidenceLogger(cfg, stream=io.StringIO()))
    _, port = await ctrl.start()
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=3.0) as client:
            short_task = asyncio.create_task(
                client.get("/work", params={"duration_ms": 60}, headers={"X-Request-ID": "req-short"})
            )
            long_task = asyncio.create_task(
                client.get("/work", params={"duration_ms": 700}, headers={"X-Request-ID": "req-long"})
            )
            await asyncio.sleep(0.03)

            # Kubernetes preStop runs first (blocks ~180ms), then SIGTERM fires immediately after.
            prestop_resp = await client.get("/lifecycle/prestop")
            assert prestop_resp.status_code == 200
            await ctrl.handle_sigterm()

            short_resp = await short_task
            assert short_resp.status_code == 200

            with pytest.raises(httpx.HTTPError):
                await long_task
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("max_keepalive", [4, 0], ids=["pooled_keepalive", "non_pooled"])
async def test_sleep_then_drain_completes_inflight_and_sends_connection_close(max_keepalive: int) -> None:
    """A02, A06, A10: `sleep_then_drain` closes idle keep-alive sockets, sends Connection: close, and drains active work."""
    log_buf = io.StringIO()
    adapter = StaticPolicyAdapter("sleep_then_drain", sleep_s=0.10, drain_s=1.5)
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid=f"pod-std-{max_keepalive}",
        identity="sim-long_requests-002",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, policy_adapter=adapter, evidence=EvidenceLogger(cfg, stream=log_buf))
    _, port = await ctrl.start()
    try:
        limits = httpx.Limits(max_connections=8, max_keepalive_connections=max_keepalive)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", limits=limits, timeout=3.0) as client:
            # Warm an idle keep-alive connection first when pooled.
            warm = await client.get("/work", params={"duration_ms": 10}, headers={"X-Request-ID": "req-warm"})
            assert warm.status_code == 200

            # Start an active long request + a second idle connection when pooled.
            if max_keepalive > 0:
                warm_task_a = client.get("/work", params={"duration_ms": 15}, headers={"X-Request-ID": "req-w1"})
                warm_task_b = client.get("/work", params={"duration_ms": 15}, headers={"X-Request-ID": "req-w2"})
                await asyncio.gather(warm_task_a, warm_task_b)

            inflight_task = asyncio.create_task(
                client.get("/work", params={"duration_ms": 380}, headers={"X-Request-ID": "req-inflight"})
            )
            await asyncio.sleep(0.04)

            prestop_resp = await client.get("/lifecycle/prestop")
            assert prestop_resp.status_code == 200

            # Trigger SIGTERM while `req-inflight` is still running (~240ms left).
            sigterm_task = asyncio.create_task(ctrl.handle_sigterm())
            inflight_resp = await inflight_task
            await sigterm_task

            assert inflight_resp.status_code == 200
            assert inflight_resp.headers.get("connection", "").lower() == "close"
            body = inflight_resp.json()
            assert body["request_id"] == "req-inflight"
            assert body["connection_close_sent"] is True

        events = parse_evidence_jsonl(log_buf.getvalue())
        event_names = [e["event"] for e in events]
        assert event_names.index("prestop_sleep_started") < event_names.index("sigterm_received")
        assert event_names.index("sigterm_received") < event_names.index("drain_started")
        drain_done = [e for e in events if e["event"] == "drain_completed"][0]
        assert drain_done["timed_out"] is False
        assert drain_done["remaining_in_flight"] == 0
        if max_keepalive > 0:
            stop_acc = [e for e in events if e["event"] == "stop_accepting_started"][0]
            assert stop_acc["idle_connections_closed"] >= 1
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
async def test_drain_then_exit_stops_accepting_immediately_and_drains_active() -> None:
    """A02 & A10: `drain_then_exit` skips preStop sleep, refuses new arrivals immediately, and drains active requests."""
    log_buf = io.StringIO()
    adapter = StaticPolicyAdapter("drain_then_exit", sleep_s=12.0, drain_s=1.5)
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-dte",
        identity="sim-short_api-dte",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, policy_adapter=adapter, evidence=EvidenceLogger(cfg, stream=log_buf))
    _, port = await ctrl.start()
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=3.0) as client:
            active_task = asyncio.create_task(
                client.get("/work", params={"duration_ms": 280}, headers={"X-Request-ID": "req-active"})
            )
            await asyncio.sleep(0.04)

            # preStop returns immediately with 0 sleep!
            prestop_resp = await client.get("/lifecycle/prestop")
            assert prestop_resp.status_code == 200
            assert prestop_resp.json()["decision"]["effective_prestop_sleep_seconds"] == 0.0

            sigterm_task = asyncio.create_task(ctrl.handle_sigterm())
            await asyncio.sleep(0.04)

            # New TCP connection arriving while draining is refused immediately!
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=0.5) as late_client:
                with pytest.raises(httpx.HTTPError):
                    await late_client.get("/work", params={"duration_ms": 20})

            active_resp = await active_task
            await sigterm_task
            assert active_resp.status_code == 200
            assert active_resp.headers.get("connection", "").lower() == "close"

        events = parse_evidence_jsonl(log_buf.getvalue())
        assert not [e for e in events if e["event"] == "prestop_sleep_started"]
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
async def test_drain_deadline_enforced_when_request_exceeds_budget() -> None:
    """A04 & A10: Enforce drain deadline and record timed_out=True if active work exceeds drain budget."""
    log_buf = io.StringIO()
    adapter = StaticPolicyAdapter("drain_then_exit", sleep_s=0.0, drain_s=0.12)
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-deadline",
        identity="sim-long_requests-timeout",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, policy_adapter=adapter, evidence=EvidenceLogger(cfg, stream=log_buf))
    _, port = await ctrl.start()
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=2.0) as client:
            stuck_task = asyncio.create_task(
                client.get("/work", params={"duration_ms": 1500}, headers={"X-Request-ID": "req-too-long"})
            )
            await asyncio.sleep(0.04)
            await client.get("/lifecycle/prestop")
            await ctrl.handle_sigterm()

            with pytest.raises(httpx.HTTPError):
                await stuck_task

        events = parse_evidence_jsonl(log_buf.getvalue())
        drain_done = [e for e in events if e["event"] == "drain_completed"][0]
        assert drain_done["timed_out"] is True
        assert drain_done["remaining_in_flight"] >= 1
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
async def test_running_pod_picks_up_flipped_flag_at_shutdown(tmp_path: Path) -> None:
    """A03 & A12: Pod started when flag=prestop_sleep picks up flipped flag=sleep_then_drain at preStop without restart."""
    fixture = tmp_path / "live-flip.json"
    fixture.write_text(
        json.dumps(
            {
                "cache_revision": "before-flip",
                "defaults": {
                    "shutdown_mode": "prestop_sleep",
                    "prestop_sleep_seconds": 0.05,
                    "drain_timeout_seconds": 1.0,
                },
            }
        ),
        encoding="utf-8",
    )

    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-live-flip",
        identity="svc-long_requests",
        workload_profile="long_requests",
        run_context=RunContext.OFFLINE,
        offline_fixture_path=str(fixture),
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(
        cfg,
        policy_adapter=OfflineFixturePolicyAdapter(fixture),
        evidence=EvidenceLogger(cfg, stream=io.StringIO()),
    )
    _, port = await ctrl.start()
    try:
        # Pod is ALREADY running! Now flip the flag BEFORE triggering rollout/preStop:
        fixture.write_text(
            json.dumps(
                {
                    "cache_revision": "after-flip",
                    "defaults": {
                        "shutdown_mode": "sleep_then_drain",
                        "prestop_sleep_seconds": 0.05,
                        "drain_timeout_seconds": 1.0,
                    },
                }
            ),
            encoding="utf-8",
        )

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=2.0) as client:
            req_task = asyncio.create_task(client.get("/work", params={"duration_ms": 220}))
            await asyncio.sleep(0.03)
            prestop = await client.get("/lifecycle/prestop")
            assert prestop.status_code == 200
            decision = prestop.json()["decision"]
            assert decision["mode"] == "sleep_then_drain"
            assert decision["cache_revision"] == "after-flip"

            sig_task = asyncio.create_task(ctrl.handle_sigterm())
            resp = await req_task
            await sig_task
            assert resp.status_code == 200
    finally:
        await ctrl.cleanup()


@pytest.mark.asyncio
async def test_sleep_then_drain_sends_connection_close_during_prestop_sleep_for_pooled_clients() -> None:
    """A06 regression (Issue #7 #6): during sleep_then_drain's prestop_sleep, /work responses carry
    Connection: close so pooled aiohttp & httpx clients shed old-pod sockets cleanly BEFORE SIGTERM
    closes idle connections (preventing ServerDisconnectedError races). Control prestop_sleep must
    leave keep-alive unchanged.
    """
    import aiohttp

    # 1. sleep_then_drain: /work during prestop_sleep sends Connection: close to pooled aiohttp & httpx.
    std_adapter = StaticPolicyAdapter("sleep_then_drain", sleep_s=0.30, drain_s=1.5)
    std_cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-std-prestop-ka",
        identity="sim-short_api-ka",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    std_ctrl = SampleServiceController(
        std_cfg, policy_adapter=std_adapter, evidence=EvidenceLogger(std_cfg, stream=io.StringIO())
    )
    _, port = await std_ctrl.start()
    try:
        connector = aiohttp.TCPConnector(force_close=False, limit=0, keepalive_timeout=60)
        async with aiohttp.ClientSession(connector=connector) as aio_session:
            # Warm 2 pooled connections BEFORE preStop (no Connection: close yet).
            warm_resps = []
            for i in range(2):
                async with aio_session.post(
                    f"http://127.0.0.1:{port}/work",
                    params={"duration_ms": 10},
                    headers={"X-Request-ID": f"warm-{i}"},
                ) as r:
                    await r.read()
                    warm_resps.append(r.headers.get("Connection"))
            assert all(h is None or h.lower() != "close" for h in warm_resps)

            # Start preStop (300 ms sleep) in background.
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",
                limits=httpx.Limits(max_connections=4, max_keepalive_connections=4),
                timeout=3.0,
            ) as hx_client:
                hx_warm = await hx_client.get("/work", params={"duration_ms": 10}, headers={"X-Request-ID": "hx-w"})
                assert hx_warm.status_code == 200
                assert hx_warm.headers.get("connection", "").lower() != "close"

                prestop_task = asyncio.create_task(hx_client.get("/lifecycle/prestop"))
                await asyncio.sleep(0.05)  # inside prestop_sleep, BEFORE SIGTERM!
                assert std_ctrl.closing_keepalive is True
                assert std_ctrl.draining is False
                assert std_ctrl.accepting_work is True

                # Requests served during prestop_sleep must succeed 200 AND send Connection: close!
                async with aio_session.post(
                    f"http://127.0.0.1:{port}/work",
                    params={"duration_ms": 20},
                    headers={"X-Request-ID": "aio-during-sleep"},
                ) as aio_r:
                    body = await aio_r.json()
                    assert aio_r.status == 200
                    assert aio_r.headers.get("Connection", "").lower() == "close"
                    assert body["connection_close_sent"] is True

                hx_during = await hx_client.get(
                    "/work", params={"duration_ms": 20}, headers={"X-Request-ID": "hx-during-sleep"}
                )
                assert hx_during.status_code == 200
                assert hx_during.headers.get("connection", "").lower() == "close"
                assert hx_during.json()["connection_close_sent"] is True

                prestop_resp = await prestop_task
                assert prestop_resp.status_code == 200

            await std_ctrl.handle_sigterm()
    finally:
        await std_ctrl.cleanup()

    # 2. Control prestop_sleep must NOT send Connection: close during prestop_sleep.
    ctrl_adapter = StaticPolicyAdapter("prestop_sleep", sleep_s=0.20, drain_s=1.5)
    ctrl_cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="pod-ctrl-prestop-ka",
        identity="sim-short_api-ctrl",
        run_context=RunContext.LAB,
        exit_process_on_shutdown=False,
    )
    ctrl_srv = SampleServiceController(
        ctrl_cfg, policy_adapter=ctrl_adapter, evidence=EvidenceLogger(ctrl_cfg, stream=io.StringIO())
    )
    _, ctrl_port = await ctrl_srv.start()
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{ctrl_port}", timeout=3.0) as hx_client:
            prestop_task = asyncio.create_task(hx_client.get("/lifecycle/prestop"))
            await asyncio.sleep(0.04)
            assert ctrl_srv.closing_keepalive is False
            resp = await hx_client.get("/work", params={"duration_ms": 20}, headers={"X-Request-ID": "ctrl-sleep"})
            assert resp.status_code == 200
            assert resp.headers.get("connection", "").lower() != "close"
            await prestop_task
            await ctrl_srv.handle_sigterm()
    finally:
        await ctrl_srv.cleanup()
