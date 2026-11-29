"""Local development control bridge for `simple_web_testing` (Issue #46).

Provides an interactive manual feature-flag switcher and a real local HTTP/1.1
sandbox rollout runner powered by Area A's `SampleServiceController` and Area B's
`runner.traffic` / `runner.sample_service`.

Scope & security invariants:
- Strictly for local development & testing (`simple_web_testing/` only).
- Uses ZERO Flagsmith credentials (never reads `.env`, never calls Flagsmith cloud,
  never touches Kubernetes clusters).
- Stores manual switch state and sandbox runs under git-ignored `artifacts/dev_sandbox/`.
- Every run is explicitly tagged as a time-scaled local dev sandbox run so it can
  never be mistaken for a scored Flagsmith `kind` experiment result.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import time
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
import httpx
from pydantic import BaseModel, ConfigDict, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_DIR = ROOT_DIR / "artifacts" / "dev_sandbox"

ShutdownModeName = Literal["none", "prestop_sleep", "drain_then_exit", "sleep_then_drain"]
ProfileName = Literal["short_api", "long_requests"]

ALL_MODES: tuple[ShutdownModeName, ...] = (
    "none",
    "prestop_sleep",
    "drain_then_exit",
    "sleep_then_drain",
)

# Compresses multi-second sleeps so a 20 s long_requests rollout finishes in ~1.2 s locally
# while executing real aiohttp HTTP/1.1 sockets, preStop hooks, and SIGTERM handlers.
DEFAULT_TIME_SCALE = 0.05


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class ManualFlagState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rehearsals_enabled: bool = True
    shutdown_mode: ShutdownModeName = "sleep_then_drain"
    prestop_sleep_seconds: float = Field(default=12.0, ge=0.0, le=15.0)
    drain_timeout_seconds: float = Field(default=25.0, ge=0.0, le=25.0)
    profile: ProfileName = "long_requests"
    revision: int = Field(default=1, ge=1)
    updated_at: str = Field(default_factory=_utc_now)


class ManualFlagUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rehearsals_enabled: bool | None = None
    shutdown_mode: ShutdownModeName | None = None
    prestop_sleep_seconds: float | None = Field(default=None, ge=0.0, le=15.0)
    drain_timeout_seconds: float | None = Field(default=None, ge=0.0, le=25.0)
    profile: ProfileName | None = None


class SandboxRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=108, ge=1, le=999999)
    override_mode: ShutdownModeName | None = None


def _planned_requests_for_profile(profile: ProfileName) -> tuple[list[dict[str, int | str]], int, int]:
    """Return `(requests, rollout_offset_ms, timeout_ms)` matching Dr Doom's two profiles."""
    if profile == "short_api":
        # 12 short API calls (150-450 ms) straddling rollout at 800 ms.
        durations = [180, 240, 320, 420, 260, 380, 200, 340, 450, 220, 300, 280]
        requests = [
            {
                "request_id": f"req-{idx + 1:04d}",
                "offered_offset_ms": idx * 250,
                "duration_ms": dur,
            }
            for idx, dur in enumerate(durations)
        ]
        return requests, 800, 10000

    # long_requests: short + 18 s / 20 s requests straddling rollout at 1000 ms, plus late arrivals.
    requests = [
        {"request_id": "req-0001", "offered_offset_ms": 0, "duration_ms": 3000},
        {"request_id": "req-0002", "offered_offset_ms": 200, "duration_ms": 4000},
        {"request_id": "req-0003", "offered_offset_ms": 500, "duration_ms": 18000},
        {"request_id": "req-0004", "offered_offset_ms": 800, "duration_ms": 20000},
        {"request_id": "req-0005", "offered_offset_ms": 1400, "duration_ms": 3500},
        {"request_id": "req-0006", "offered_offset_ms": 2000, "duration_ms": 2500},
        {"request_id": "req-0007", "offered_offset_ms": 2600, "duration_ms": 3000},
        {"request_id": "req-0008", "offered_offset_ms": 3200, "duration_ms": 2800},
    ]
    return requests, 1000, 35000


async def execute_local_sandbox_rollout(
    flags: ManualFlagState,
    *,
    mode_override: ShutdownModeName | None = None,
    seed: int = 108,
    time_scale: float = DEFAULT_TIME_SCALE,
) -> dict:
    """Execute one real localhost HTTP/1.1 rollout through SampleServiceController + runner.traffic."""
    from runner.evidence import RequestOutcome
    from runner.profiles import ClientSettings
    from runner.sample_service import build_work_request, collect_service_evidence
    from runner.traffic import open_client, send_workload
    from runner.workload import PlannedRequest
    from sample_service.app import SampleServiceController
    from sample_service.config import RunContext, ServiceConfig
    from sample_service.evidence import EvidenceLogger

    active_mode: ShutdownModeName = mode_override or flags.shutdown_mode
    raw_requests, rollout_offset_ms, timeout_ms = _planned_requests_for_profile(flags.profile)

    token = uuid4().hex[:8]
    run_id = f"sandbox-{active_mode.replace('_', '-')}-{token}"
    pod_uid = f"local-pod-{token}"
    identity = f"sandbox-{flags.profile}-{run_id}"
    log_buf = io.StringIO()

    scaled_sleep = round(flags.prestop_sleep_seconds * time_scale, 4)
    scaled_drain = round(flags.drain_timeout_seconds * time_scale, 4)
    scaled_rollout_ms = max(1, round(rollout_offset_ms * time_scale))

    cfg = ServiceConfig(
        host="127.0.0.1",
        port=0,
        pod_uid=pod_uid,
        pod_name=f"sample-{run_id}",
        namespace="dev-sandbox",
        run_id=run_id,
        identity=identity,
        workload_profile=flags.profile,
        run_context=RunContext.REPLAY,
        force_mode=active_mode,
        force_prestop_sleep_seconds=scaled_sleep,
        force_drain_timeout_seconds=scaled_drain,
        exit_process_on_shutdown=False,
    )
    ctrl = SampleServiceController(cfg, evidence=EvidenceLogger(cfg, stream=log_buf))
    _, port = await ctrl.start()
    base_url = f"http://127.0.0.1:{port}"

    client_settings = ClientSettings(
        concurrency=len(raw_requests),
        max_connections=len(raw_requests),
        max_keepalive_connections=0,
        timeout_ms=timeout_ms,
    )
    scaled_requests = tuple(
        PlannedRequest(
            request_id=str(row["request_id"]),
            offered_offset_ms=max(0, round(int(row["offered_offset_ms"]) * time_scale)),
            duration_ms=max(1, round(int(row["duration_ms"]) * time_scale)),
        )
        for row in raw_requests
    )
    planned_by_id = {req.request_id: req for req in scaled_requests}

    pod_events: list[dict] = [
        {"pod_uid": pod_uid, "kind": "endpoint_ready", "offset_ms": 0, "applied_mode": None}
    ]
    patch_ack_ms = scaled_rollout_ms
    deploy_complete_ms = scaled_rollout_ms
    guardrail_complete_ms = scaled_rollout_ms

    try:
        async with open_client(client_settings) as client:
            started_at = time.monotonic()

            async def _trigger_rollout() -> None:
                nonlocal patch_ack_ms, deploy_complete_ms, guardrail_complete_ms
                await asyncio.sleep(scaled_rollout_ms / 1000.0)
                patch_ack_ms = max(0, round((time.monotonic() - started_at) * 1000))
                pod_events.append(
                    {
                        "pod_uid": pod_uid,
                        "kind": "endpoint_terminating",
                        "offset_ms": patch_ack_ms,
                        "applied_mode": None,
                    }
                )
                async with httpx.AsyncClient(
                    base_url=base_url, timeout=max(5.0, scaled_sleep + 5.0)
                ) as hook_client:
                    await hook_client.get("/lifecycle/prestop")
                deploy_complete_ms = max(patch_ack_ms, round((time.monotonic() - started_at) * 1000))
                await ctrl.handle_sigterm()
                guardrail_complete_ms = max(
                    deploy_complete_ms, round((time.monotonic() - started_at) * 1000)
                )
                pod_events.append(
                    {
                        "pod_uid": pod_uid,
                        "kind": "endpoint_removed",
                        "offset_ms": guardrail_complete_ms,
                        "applied_mode": None,
                    }
                )
                pod_events.append(
                    {
                        "pod_uid": pod_uid,
                        "kind": "deleted",
                        "offset_ms": guardrail_complete_ms,
                        "applied_mode": None,
                    }
                )

            observations, _ = await asyncio.gather(
                send_workload(
                    client,
                    scaled_requests,
                    concurrency=client_settings.concurrency,
                    started_at=started_at,
                    build_request=lambda c, r: build_work_request(c, base_url, r),
                ),
                _trigger_rollout(),
            )
    finally:
        await ctrl.cleanup()

    observed_ms = max(0, round((time.monotonic() - started_at) * 1000))
    service_ev = collect_service_evidence(
        [(observed_ms, log_buf.getvalue())],
        run_id=run_id,
        original_pod_uids=frozenset({pod_uid}),
    )
    for ev in service_ev.shutdown_events:
        pod_events.append(
            {
                "pod_uid": ev.pod_uid,
                "kind": ev.kind,
                "offset_ms": patch_ack_ms,
                "applied_mode": ev.applied_mode,
            }
        )
    pod_events.sort(key=lambda item: item["offset_ms"])

    request_rows = []
    for obs in observations:
        planned = planned_by_id[obs.result.request_id]
        request_rows.append(
            {
                "request_id": obs.result.request_id,
                "offered_offset_ms": planned.offered_offset_ms,
                "planned_duration_ms": planned.duration_ms,
                "sent_offset_ms": obs.result.sent_offset_ms,
                "accepted_offset_ms": obs.result.sent_offset_ms
                if obs.result.outcome is RequestOutcome.COMPLETED
                else None,
                "finished_offset_ms": obs.result.finished_offset_ms,
                "outcome": obs.result.outcome.value,
                "http_status": obs.result.http_status,
                "error_kind": obs.result.error_kind,
                "pod_uid": obs.pod_uid or (pod_uid if obs.result.outcome is RequestOutcome.COMPLETED else None),
            }
        )

    return {
        "schema_version": 1,
        "synthetic": True,
        "run_id": run_id,
        "state": "completed",
        "profile": flags.profile,
        "seed": seed,
        "client_settings": {
            "http_version": "1.1",
            "concurrency": client_settings.concurrency,
            "max_connections": client_settings.max_connections,
            "max_keepalive_connections": client_settings.max_keepalive_connections,
            "timeout_ms": client_settings.timeout_ms,
        },
        "assignment": {
            "identity": identity,
            "assigned_mode": active_mode,
        },
        "requests": request_rows,
        "pod_events": pod_events,
        "rollout": {
            "old_pod_uids": [pod_uid],
            "planned_offset_ms": scaled_rollout_ms,
            "patch_ack_offset_ms": patch_ack_ms,
            "deployment_complete_offset_ms": deploy_complete_ms,
            "guardrail_complete_offset_ms": guardrail_complete_ms,
        },
        "errors": [],
        "exclusions": [
            "dev_sandbox_manual_switch",
            f"dev_sandbox_time_scale_{time_scale}",
            f"manual_flag_revision_{flags.revision}",
        ],
        "artifacts": ["artifacts/dev_sandbox/manual_flags.json"],
    }


def _summarize_run(record: dict) -> dict:
    reqs = record["requests"]
    return {
        "run_id": record["run_id"],
        "state": record["state"],
        "profile": record["profile"],
        "synthetic": record["synthetic"],
        "assigned_mode": record["assignment"]["assigned_mode"],
        "requests_total": len(reqs),
        "requests_completed": sum(1 for r in reqs if r["outcome"] == "completed"),
        "requests_failed": sum(1 for r in reqs if r["outcome"] == "failed"),
        "requests_unobserved": sum(1 for r in reqs if r["outcome"] == "unobserved"),
    }


def create_dev_app(
    state_dir: Path | None = None,
    *,
    time_scale: float = DEFAULT_TIME_SCALE,
) -> FastAPI:
    sandbox_dir = state_dir or Path(os.environ.get("DR_DOOM_DEV_SANDBOX_DIR", DEFAULT_STATE_DIR))
    flags_file = sandbox_dir / "manual_flags.json"
    runs_dir = sandbox_dir / "runs"

    app = FastAPI(title="Dr Doom Dev Control Sandbox", version="1")
    run_lock = asyncio.Lock()

    def _load_flags() -> ManualFlagState:
        if flags_file.is_file():
            try:
                return ManualFlagState.model_validate_json(flags_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return ManualFlagState()

    def _save_flags(state: ManualFlagState) -> ManualFlagState:
        sandbox_dir.mkdir(parents=True, exist_ok=True)
        flags_file.write_text(state.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return state

    def _save_run(record: dict) -> None:
        runs_dir.mkdir(parents=True, exist_ok=True)
        path = runs_dir / f"run-record-{record['run_id']}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    def _load_runs() -> list[dict]:
        if not runs_dir.is_dir():
            return []
        files = sorted(runs_dir.glob("run-record-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        out: list[dict] = []
        for path in files[:30]:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                # Sandbox records saved by earlier versions were mislabeled.
                record["synthetic"] = True
                out.append(record)
            except Exception:
                continue
        return out

    @app.get("/dev-api/health")
    def dev_health() -> dict:
        return {
            "status": "ok",
            "sandbox_mode": "local_http_time_scaled",
            "time_scale": time_scale,
            "flagsmith_keys_used": False,
        }

    @app.get("/dev-api/flags")
    def get_flags() -> ManualFlagState:
        return _load_flags()

    @app.post("/dev-api/flags")
    def update_flags(patch: ManualFlagUpdate) -> ManualFlagState:
        current = _load_flags()
        updates = patch.model_dump(exclude_none=True)
        next_state = current.model_copy(
            update={
                **updates,
                "revision": current.revision + 1,
                "updated_at": _utc_now(),
            }
        )
        return _save_flags(next_state)

    @app.get("/dev-api/runs")
    def list_sandbox_runs() -> dict:
        records = _load_runs()
        return {
            "schema_version": 1,
            "runs": [_summarize_run(r) for r in records],
            "records": {r["run_id"]: r for r in records},
        }

    @app.post("/dev-api/run")
    async def trigger_sandbox_run(payload: SandboxRunRequest | None = None) -> JSONResponse:
        req = payload or SandboxRunRequest()
        async with run_lock:
            flags = _load_flags()
            if not flags.rehearsals_enabled:
                return JSONResponse(
                    status_code=409,
                    content={
                        "error": "gate_disabled",
                        "detail": "rehearsals_enabled is OFF — new rollouts are blocked until you switch it back ON.",
                        "flags": flags.model_dump(),
                    },
                )
            record = await execute_local_sandbox_rollout(
                flags,
                mode_override=req.override_mode,
                seed=req.seed,
                time_scale=time_scale,
            )
            _save_run(record)
            return JSONResponse(
                status_code=200,
                content={
                    "flags": flags.model_dump(),
                    "summary": _summarize_run(record),
                    "record": record,
                    "time_scale": time_scale,
                },
            )

    @app.post("/dev-api/compare-all")
    async def compare_all_modes(payload: SandboxRunRequest | None = None) -> JSONResponse:
        req = payload or SandboxRunRequest()
        async with run_lock:
            flags = _load_flags()
            if not flags.rehearsals_enabled:
                return JSONResponse(
                    status_code=409,
                    content={
                        "error": "gate_disabled",
                        "detail": "rehearsals_enabled is OFF — turn the kill switch ON to run a 4-mode comparison.",
                        "flags": flags.model_dump(),
                    },
                )
            results: list[dict] = []
            for mode in ALL_MODES:
                record = await execute_local_sandbox_rollout(
                    flags,
                    mode_override=mode,
                    seed=req.seed,
                    time_scale=time_scale,
                )
                _save_run(record)
                results.append(
                    {
                        "mode": mode,
                        "summary": _summarize_run(record),
                        "record": record,
                    }
                )
            return JSONResponse(
                status_code=200,
                content={
                    "flags": flags.model_dump(),
                    "time_scale": time_scale,
                    "comparisons": results,
                },
            )

    @app.get("/dev-api/runs/{run_id}")
    def get_sandbox_run(run_id: str) -> dict:
        for record in _load_runs():
            if record["run_id"] == run_id:
                return record
        raise HTTPException(status_code=404, detail="sandbox_run_not_found")

    return app


app = create_dev_app()
