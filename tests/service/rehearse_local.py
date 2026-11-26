"""Gate 1 & Gate 1b local service rehearsal harness (Tasks A06, A10, A12).

Executes real HTTP/1.1 traffic against live `sample_service` instances to prove:
1. `none` baseline reproducibly drops active requests on SIGTERM.
2. `prestop_sleep` control drops long requests exceeding the sleep window.
3. Live flag-flip (`prestop_sleep` -> `sleep_then_drain`) changes the VERY NEXT rollout
   without restarting the pod or rebuilding the image (A03, A12).
4. HTTP/1.1 keep-alive pooled (`max_keepalive_connections=4`) vs non-pooled (`0`)
   both send `Connection: close` during drain and close idle sockets cleanly (A06).
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sample_service.app import SampleServiceController
from sample_service.config import RunContext, ServiceConfig
from sample_service.evidence import EvidenceLogger, parse_evidence_jsonl
from sample_service.policy import OfflineFixturePolicyAdapter


async def _run_none_baseline() -> dict[str, Any]:
    started = time.monotonic()
    buf = io.StringIO()
    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid="gate1-pod-none",
        identity="svc-long_requests",
        workload_profile="long_requests",
        run_context=RunContext.DEMO,
        force_mode="none",
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, evidence=EvidenceLogger(cfg, stream=buf))
    _, port = await ctrl.start()
    dropped = 0
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=2.0) as client:
            req_task = asyncio.create_task(client.get("/work", params={"duration_ms": 400}))
            await asyncio.sleep(0.04)
            await client.get("/lifecycle/prestop")
            await ctrl.handle_sigterm()
            try:
                resp = await req_task
                if resp.status_code != 200:
                    dropped += 1
            except httpx.HTTPError:
                dropped += 1
    finally:
        await ctrl.cleanup()

    return {
        "scenario": "none_baseline_drop",
        "dropped_requests": dropped,
        "reproducible_failure": dropped == 1,
        "duration_ms": round((time.monotonic() - started) * 1000.0, 2),
        "event_count": len(parse_evidence_jsonl(buf.getvalue())),
    }


async def _run_flag_flip_rehearsal(tmp_dir: Path) -> dict[str, Any]:
    fixture = tmp_dir / "gate1-flagsmith-offline.json"
    fixture.write_text(
        json.dumps(
            {
                "cache_revision": "gate1-rev-1",
                "segments": {
                    "long_requests": {
                        "shutdown_mode": "prestop_sleep",
                        "prestop_sleep_seconds": 0.08,
                        "drain_timeout_seconds": 1.5,
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    results: list[dict[str, Any]] = []

    for rollout_idx, flip_before_prestop in ((1, False), (2, True)):
        started = time.monotonic()
        buf = io.StringIO()
        cfg = ServiceConfig(
            host="127.0.0.1",
            port=0,
            pod_uid=f"gate1-rollout-{rollout_idx}",
            identity=f"sim-long_requests-gate1-{rollout_idx}",
            workload_profile="long_requests",
            run_context=RunContext.OFFLINE,
            offline_fixture_path=str(fixture),
            exit_process_on_shutdown=False,
        )
        ctrl = SampleServiceController(
            cfg,
            policy_adapter=OfflineFixturePolicyAdapter(fixture),
            evidence=EvidenceLogger(cfg, stream=buf),
        )
        _, port = await ctrl.start()
        try:
            # On Rollout 2, pod ALREADY started while fixture was `prestop_sleep`.
            # Flip flag to `sleep_then_drain` while pod is running to prove zero-redeploy pickup!
            if flip_before_prestop:
                fixture.write_text(
                    json.dumps(
                        {
                            "cache_revision": "gate1-rev-2-flipped",
                            "segments": {
                                "long_requests": {
                                    "shutdown_mode": "sleep_then_drain",
                                    "prestop_sleep_seconds": 0.08,
                                    "drain_timeout_seconds": 1.5,
                                }
                            },
                        }
                    ),
                    encoding="utf-8",
                )

            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=3.0) as client:
                req_task = asyncio.create_task(client.get("/work", params={"duration_ms": 260}))
                await asyncio.sleep(0.03)
                prestop = await client.get("/lifecycle/prestop")
                decision = prestop.json()["decision"]

                sig_task = asyncio.create_task(ctrl.handle_sigterm())
                completed = False
                conn_close = False
                try:
                    resp = await req_task
                    completed = resp.status_code == 200
                    conn_close = resp.headers.get("connection", "").lower() == "close"
                except httpx.HTTPError:
                    completed = False
                await sig_task

                results.append(
                    {
                        "rollout": rollout_idx,
                        "applied_mode": decision["mode"],
                        "cache_revision": decision["cache_revision"],
                        "request_completed": completed,
                        "connection_close_header": conn_close,
                        "duration_ms": round((time.monotonic() - started) * 1000.0, 2),
                    }
                )
        finally:
            await ctrl.cleanup()

    return {
        "scenario": "flag_flip_next_rollout_proof",
        "rollout_1_before_flip": results[0],
        "rollout_2_after_flip_no_redeploy": results[1],
        "flag_flip_verified": (
            results[0]["applied_mode"] == "prestop_sleep"
            and results[0]["request_completed"] is False
            and results[1]["applied_mode"] == "sleep_then_drain"
            and results[1]["request_completed"] is True
        ),
    }


async def _run_keepalive_comparison(tmp_dir: Path) -> dict[str, Any]:
    fixture = tmp_dir / "gate1b-keepalive.json"
    fixture.write_text(
        json.dumps(
            {
                "cache_revision": "gate1b-ka",
                "defaults": {
                    "shutdown_mode": "sleep_then_drain",
                    "prestop_sleep_seconds": 0.05,
                    "drain_timeout_seconds": 1.5,
                },
            }
        ),
        encoding="utf-8",
    )

    cases: dict[str, Any] = {}
    for label, keepalive_limit in (("pooled", 4), ("non_pooled", 0)):
        buf = io.StringIO()
        cfg = ServiceConfig(
            host="127.0.0.1",
            port=0,
            pod_uid=f"gate1b-{label}",
            identity=f"sim-short_api-{label}",
            run_context=RunContext.OFFLINE,
            offline_fixture_path=str(fixture),
            exit_process_on_shutdown=False,
        )
        ctrl = SampleServiceController(
            cfg,
            policy_adapter=OfflineFixturePolicyAdapter(fixture),
            evidence=EvidenceLogger(cfg, stream=buf),
        )
        _, port = await ctrl.start()
        try:
            limits = httpx.Limits(max_connections=8, max_keepalive_connections=keepalive_limit)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", limits=limits, timeout=3.0) as client:
                await client.get("/work", params={"duration_ms": 10})
                active = asyncio.create_task(client.get("/work", params={"duration_ms": 200}))
                await asyncio.sleep(0.03)
                await client.get("/lifecycle/prestop")
                sig = asyncio.create_task(ctrl.handle_sigterm())
                resp = await active
                await sig

            events = parse_evidence_jsonl(buf.getvalue())
            stop_ev = [e for e in events if e["event"] == "stop_accepting_started"][0]
            cases[label] = {
                "max_keepalive_connections": keepalive_limit,
                "http_status": resp.status_code,
                "connection_header": resp.headers.get("connection"),
                "idle_connections_closed": stop_ev["idle_connections_closed"],
            }
        finally:
            await ctrl.cleanup()

    return {
        "scenario": "gate1b_keepalive_pooled_vs_non_pooled",
        "cases": cases,
        "keepalive_contract_verified": (
            cases["pooled"]["http_status"] == 200
            and cases["pooled"]["connection_header"] == "close"
            and cases["pooled"]["idle_connections_closed"] >= 1
            and cases["non_pooled"]["http_status"] == 200
            and cases["non_pooled"]["connection_header"] == "close"
        ),
    }


async def run_all_checks() -> dict[str, Any]:
    overall_start = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        none_res = await _run_none_baseline()
        flip_res = await _run_flag_flip_rehearsal(tmp_dir)
        ka_res = await _run_keepalive_comparison(tmp_dir)

    all_passed = (
        none_res["reproducible_failure"]
        and flip_res["flag_flip_verified"]
        and ka_res["keepalive_contract_verified"]
    )
    return {
        "schema_version": 1,
        "scope": "local_service_half_rehearsal_evidence",
        "all_checks_passed": all_passed,
        "total_duration_ms": round((time.monotonic() - overall_start) * 1000.0, 2),
        "none_baseline": none_res,
        "flag_flip_rehearsal": flip_res,
        "keepalive_check": ka_res,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Person A local Gate 1 / Gate 1b service checks.")
    parser.add_argument("--output", help="Optional path to write JSON evidence report")
    args = parser.parse_args()

    summary = asyncio.run(run_all_checks())
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))
    if not summary["all_checks_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
