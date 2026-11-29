"""Local development control bridge for `simple_web_testing` (Issue #46).

Provides an interactive manual feature-flag switcher and a real local HTTP/1.1
sandbox rollout runner powered by Area A's `SampleServiceController` and Area B's
`runner.traffic` / `runner.sample_service`.

Scope & security invariants:
- Strictly for local development & testing (`simple_web_testing/` only).
- Uses ZERO Flagsmith credentials (never reads `.env`, never calls Flagsmith cloud).
- Stores manual switch state and time-scaled sandbox runs (`synthetic: true`) under
  git-ignored `artifacts/dev_sandbox/` — sandbox runs NEVER enter `artifacts/demo/runs/`.
- Optional `POST /dev-api/kind-rehearse` automates the real `doom rehearse` CLI against
  the local `kind-dr-doom` cluster and publishes ONLY validated measured (`synthetic: false`)
  `run-record-*.json` artifacts into `artifacts/demo/runs/` for `make api` + `make web`.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import random
import shutil
import sys
import time
from typing import Awaitable, Callable, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
import httpx
from pydantic import BaseModel, ConfigDict, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_DIR = ROOT_DIR / "artifacts" / "dev_sandbox"
DEFAULT_DEMO_DIR = ROOT_DIR / "artifacts" / "demo"
DEFAULT_KIND_CONTEXT = "kind-dr-doom"
DEFAULT_KIND_IMAGE = "dr-doom-sample:local"
KIND_REHEARSE_TIMEOUT_SECONDS = 180.0

ShutdownModeName = Literal["none", "prestop_sleep", "drain_then_exit", "sleep_then_drain"]
ProfileName = Literal["short_api", "long_requests"]

ALL_MODES: tuple[ShutdownModeName, ...] = (
    "none",
    "prestop_sleep",
    "drain_then_exit",
    "sleep_then_drain",
)

EXPERIMENT_ARMS: tuple[ShutdownModeName, ...] = (
    "prestop_sleep",
    "sleep_then_drain",
    "drain_then_exit",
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
    synthetic_users: int = Field(default=24, ge=4, le=100)
    concurrency: int = Field(default=24, ge=1, le=64)
    slow_request_pct: int = Field(default=25, ge=0, le=80)
    revision: int = Field(default=1, ge=1)
    updated_at: str = Field(default_factory=_utc_now)


class ManualFlagUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rehearsals_enabled: bool | None = None
    shutdown_mode: ShutdownModeName | None = None
    prestop_sleep_seconds: float | None = Field(default=None, ge=0.0, le=15.0)
    drain_timeout_seconds: float | None = Field(default=None, ge=0.0, le=25.0)
    profile: ProfileName | None = None
    synthetic_users: int | None = Field(default=None, ge=4, le=100)
    concurrency: int | None = Field(default=None, ge=1, le=64)
    slow_request_pct: int | None = Field(default=None, ge=0, le=80)


class SandboxRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=108, ge=1, le=999999)
    override_mode: ShutdownModeName | None = None


class SandboxBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identity_count: int = Field(default=6, ge=3, le=15)
    seed_start: int = Field(default=900001, ge=1, le=950000)
    profile: ProfileName | None = None


class KindRehearseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ShutdownModeName | None = None
    profile: ProfileName | None = None
    seed: int = Field(default=1, ge=1, le=999999)


KindRehearseExecutor = Callable[
    [ShutdownModeName, ProfileName, int, Path, str, str],
    Awaitable[tuple[int, str, str]],
]


async def _run_doom_rehearse_subprocess(
    mode: ShutdownModeName,
    profile: ProfileName,
    seed: int,
    out_dir: Path,
    context: str,
    image: str,
) -> tuple[int, str, str]:
    """Execute the real `python -m doom rehearse` CLI against the local kind cluster."""
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "doom",
        "rehearse",
        "--context",
        context,
        "--profile",
        profile,
        "--mode",
        mode,
        "--seed",
        str(seed),
        "--image",
        image,
        "--out",
        str(out_dir),
        cwd=str(ROOT_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(),
            timeout=KIND_REHEARSE_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return 124, "", f"doom rehearse timed out after {int(KIND_REHEARSE_TIMEOUT_SECONDS)}s"
    return (
        int(proc.returncode or 0),
        stdout_b.decode("utf-8", errors="replace").strip(),
        stderr_b.decode("utf-8", errors="replace").strip(),
    )


def _planned_requests_for_flags(
    flags: ManualFlagState,
    *,
    seed: int = 108,
) -> tuple[list[dict[str, int | str]], int, int]:
    """Deterministically generate `flags.synthetic_users` virtual HTTP/1.1 requests."""
    rng = random.Random(seed)
    count = flags.synthetic_users

    if flags.profile == "short_api":
        rollout_offset_ms = 800
        slow_count = round(count * (flags.slow_request_pct / 100.0)) if flags.slow_request_pct > 0 else 0
        # Keep slow tail bounded so default short_api remains fast while honoring user mix.
        requests: list[dict[str, int | str]] = []
        span_ms = 2800
        for idx in range(count):
            offset_ms = round((idx / max(1, count - 1)) * span_ms)
            if idx < slow_count:
                dur = rng.randint(1800, 3600)
            else:
                dur = rng.randint(150, 450)
            requests.append(
                {
                    "request_id": f"req-{idx + 1:04d}",
                    "offered_offset_ms": offset_ms,
                    "duration_ms": dur,
                }
            )
        return requests, rollout_offset_ms, 15000

    # long_requests: place slow (14-20 s) virtual users early so they straddle preStop/SIGTERM,
    # and spread remaining fast/medium users across [0, 3400] ms.
    rollout_offset_ms = 1000
    slow_count = max(1 if flags.slow_request_pct > 0 else 0, round(count * (flags.slow_request_pct / 100.0)))
    slow_count = min(slow_count, count)
    requests = []
    for idx in range(count):
        if idx < slow_count:
            offset_ms = round((idx / max(1, slow_count)) * 900)
            dur = rng.randint(14500, 20000)
        else:
            fast_idx = idx - slow_count
            fast_total = max(1, count - slow_count)
            offset_ms = round((fast_idx / max(1, fast_total - 1)) * 3400) if fast_total > 1 else 1400
            dur = rng.randint(400, 3200)
        requests.append(
            {
                "request_id": f"req-{idx + 1:04d}",
                "offered_offset_ms": offset_ms,
                "duration_ms": dur,
            }
        )
    requests.sort(key=lambda r: (int(r["offered_offset_ms"]), str(r["request_id"])))
    for new_idx, row in enumerate(requests):
        row["request_id"] = f"req-{new_idx + 1:04d}"
    return requests, rollout_offset_ms, 35000


async def execute_local_sandbox_rollout(
    flags: ManualFlagState,
    *,
    mode_override: ShutdownModeName | None = None,
    seed: int = 108,
    identity_override: str | None = None,
    extra_exclusions: tuple[str, ...] = (),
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
    raw_requests, rollout_offset_ms, timeout_ms = _planned_requests_for_flags(flags, seed=seed)

    token = uuid4().hex[:8]
    run_id = f"sandbox-{active_mode.replace('_', '-')}-{token}"
    pod_uid = f"local-pod-{token}"
    identity = identity_override or f"sandbox-{flags.profile}-{run_id}"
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

    effective_concurrency = min(flags.concurrency, len(raw_requests))
    client_settings = ClientSettings(
        concurrency=effective_concurrency,
        max_connections=effective_concurrency,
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
            f"dev_sandbox_synthetic_users_{flags.synthetic_users}",
            f"manual_flag_revision_{flags.revision}",
            *extra_exclusions,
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
    demo_dir: Path | None = None,
    kind_context: str = DEFAULT_KIND_CONTEXT,
    kind_image: str = DEFAULT_KIND_IMAGE,
    kind_runner: KindRehearseExecutor | None = None,
) -> FastAPI:
    sandbox_dir = state_dir or Path(os.environ.get("DR_DOOM_DEV_SANDBOX_DIR", DEFAULT_STATE_DIR))
    flags_file = sandbox_dir / "manual_flags.json"
    runs_dir = sandbox_dir / "runs"
    resolved_demo_dir = demo_dir or Path(os.environ.get("DR_DOOM_DEMO_DIR", DEFAULT_DEMO_DIR))
    demo_runs_dir = resolved_demo_dir / "runs"
    execute_kind = kind_runner or _run_doom_rehearse_subprocess

    app = FastAPI(title="Dr Doom Dev Control Sandbox", version="1")
    run_lock = asyncio.Lock()
    kind_lock = asyncio.Lock()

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
        for path in files[:120]:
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

    @app.post("/dev-api/simulate-batch")
    async def simulate_multi_user_batch(payload: SandboxBatchRequest | None = None) -> JSONResponse:
        req = payload or SandboxBatchRequest()
        async with run_lock:
            flags = _load_flags()
            if not flags.rehearsals_enabled:
                return JSONResponse(
                    status_code=409,
                    content={
                        "error": "gate_disabled",
                        "detail": "rehearsals_enabled is OFF — turn the kill switch ON to simulate a multi-user batch.",
                        "flags": flags.model_dump(),
                    },
                )

            batch_id = uuid4().hex[:8]
            effective_flags = (
                flags.model_copy(update={"profile": req.profile}) if req.profile else flags
            )
            sem = asyncio.Semaphore(3)

            async def _run_identity(idx: int) -> dict:
                arm = EXPERIMENT_ARMS[idx % len(EXPERIMENT_ARMS)]
                identity = f"sandbox-user-{idx + 1:03d}-{batch_id}"
                async with sem:
                    record = await execute_local_sandbox_rollout(
                        effective_flags,
                        mode_override=arm,
                        seed=req.seed_start + idx,
                        identity_override=identity,
                        extra_exclusions=(f"dev_sandbox_batch_{batch_id}",),
                        time_scale=time_scale,
                    )
                _save_run(record)
                return {
                    "identity": identity,
                    "mode": arm,
                    "seed": req.seed_start + idx,
                    "summary": _summarize_run(record),
                    "record": record,
                }

            runs_out = list(
                await asyncio.gather(*(_run_identity(i) for i in range(req.identity_count)))
            )

            arm_summary: dict[str, dict[str, int | float | None]] = {}
            for arm in EXPERIMENT_ARMS:
                arm_rows = [row for row in runs_out if row["mode"] == arm]
                total_reqs = sum(int(r["summary"]["requests_total"]) for r in arm_rows)
                total_ok = sum(int(r["summary"]["requests_completed"]) for r in arm_rows)
                total_fail = sum(int(r["summary"]["requests_failed"]) for r in arm_rows)
                total_unobs = sum(int(r["summary"]["requests_unobserved"]) for r in arm_rows)
                zero_drop = sum(
                    1
                    for r in arm_rows
                    if r["summary"]["requests_total"] > 0
                    and r["summary"]["requests_failed"] == 0
                    and r["summary"]["requests_unobserved"] == 0
                )
                arm_summary[arm] = {
                    "identities": len(arm_rows),
                    "zero_drop_runs": zero_drop,
                    "requests_total": total_reqs,
                    "requests_completed": total_ok,
                    "requests_failed": total_fail,
                    "requests_unobserved": total_unobs,
                    "survival_rate": (total_ok / total_reqs) if total_reqs > 0 else None,
                }

            return JSONResponse(
                status_code=200,
                content={
                    "batch_id": batch_id,
                    "synthetic": True,
                    "flags": flags.model_dump(),
                    "time_scale": time_scale,
                    "identity_count": req.identity_count,
                    "arms": arm_summary,
                    "runs": runs_out,
                },
            )

    @app.post("/dev-api/kind-rehearse")
    async def trigger_kind_rehearse(payload: KindRehearseRequest | None = None) -> JSONResponse:
        """Run a real `doom rehearse` on local kind and publish its measured RunRecord to artifacts/demo/runs/."""
        from api.dr_doom_api.models import RunRecord

        req = payload or KindRehearseRequest()
        flags = _load_flags()
        if not flags.rehearsals_enabled:
            return JSONResponse(
                status_code=409,
                content={
                    "error": "gate_disabled",
                    "detail": "rehearsals_enabled is OFF — turn the kill switch ON before running a kind rollout.",
                    "flags": flags.model_dump(),
                },
            )
        if kind_lock.locked():
            return JSONResponse(
                status_code=409,
                content={
                    "error": "kind_busy",
                    "detail": "A real Kubernetes kind rollout is already in progress. Wait for it to finish before starting another.",
                },
            )

        mode: ShutdownModeName = req.mode or flags.shutdown_mode
        profile: ProfileName = req.profile or flags.profile
        token = uuid4().hex[:8]
        out_dir = resolved_demo_dir / f"rehearse-{mode.replace('_', '-')}-{token}"
        resolved_demo_dir.mkdir(parents=True, exist_ok=True)

        async with kind_lock:
            rc, stdout_text, stderr_text = await execute_kind(
                mode,
                profile,
                req.seed,
                out_dir,
                kind_context,
                kind_image,
            )

            record_files = sorted(out_dir.glob("run-record-*.json")) if out_dir.is_dir() else []
            if not record_files:
                detail = (
                    stderr_text
                    or stdout_text
                    or f"doom rehearse exited with code {rc} without writing a run-record. Ensure Docker is running and run `make demo-offline` once."
                )
                return JSONResponse(
                    status_code=502,
                    content={
                        "error": "kind_rehearse_failed",
                        "detail": detail,
                        "exit_code": rc,
                        "stdout": stdout_text,
                        "stderr": stderr_text,
                    },
                )

            source_record = record_files[0]
            try:
                raw = json.loads(source_record.read_text(encoding="utf-8"))
                validated = RunRecord.model_validate(raw)
            except Exception as exc:
                return JSONResponse(
                    status_code=502,
                    content={
                        "error": "invalid_kind_record",
                        "detail": f"Produced run-record failed RunRecord v1 validation: {exc}",
                    },
                )

            if validated.synthetic:
                return JSONResponse(
                    status_code=502,
                    content={
                        "error": "synthetic_refused",
                        "detail": "Refused to publish a synthetic record into artifacts/demo/runs/; only measured kind rollouts are published.",
                    },
                )

            demo_runs_dir.mkdir(parents=True, exist_ok=True)
            published_path = demo_runs_dir / source_record.name
            tmp_path = demo_runs_dir / f".{source_record.name}.{token}.tmp"
            shutil.copy2(source_record, tmp_path)
            os.replace(tmp_path, published_path)

            record_dict = validated.model_dump(mode="json")
            verdict = {0: "pass", 1: "fail", 2: "inconclusive"}.get(rc, "inconclusive")
            return JSONResponse(
                status_code=200,
                content={
                    "verdict": verdict,
                    "exit_code": rc,
                    "mode": mode,
                    "profile": profile,
                    "seed": req.seed,
                    "out_dir": str(out_dir),
                    "published_path": str(published_path),
                    "summary": _summarize_run(record_dict),
                    "record": record_dict,
                    "stdout": stdout_text,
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
