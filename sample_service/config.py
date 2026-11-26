"""Configuration, shutdown modes, and timing bounds for sample_service (A01-A09)."""

from __future__ import annotations

import math
import os
import socket
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Mapping

# Frozen defaults and hard safety bounds (A04, A05, A08).
# max sleep (15 s) + max drain (25 s) + 10 s margin = 50 s terminationGracePeriodSeconds.
DEFAULT_PRESTOP_SLEEP_SECONDS: float = 12.0
DEFAULT_DRAIN_TIMEOUT_SECONDS: float = 25.0
MIN_PRESTOP_SLEEP_SECONDS: float = 0.0
MAX_PRESTOP_SLEEP_SECONDS: float = 15.0
MIN_DRAIN_TIMEOUT_SECONDS: float = 0.0
MAX_DRAIN_TIMEOUT_SECONDS: float = 25.0
TERMINATION_GRACE_PERIOD_SECONDS: int = 50
REMOTE_FALLBACK_TIMEOUT_SECONDS: float = 2.0


class ShutdownMode(StrEnum):
    """Four distinct shutdown modes (A02).

    `none` is strictly for the failure-reproduction baseline demonstration and
    must never be treated as an experiment arm.
    """

    NONE = "none"
    PRESTOP_SLEEP = "prestop_sleep"
    SLEEP_THEN_DRAIN = "sleep_then_drain"
    DRAIN_THEN_EXIT = "drain_then_exit"

    @classmethod
    def experiment_arms(cls) -> tuple["ShutdownMode", ...]:
        return (cls.PRESTOP_SLEEP, cls.SLEEP_THEN_DRAIN, cls.DRAIN_THEN_EXIT)

    @classmethod
    def parse(cls, value: Any) -> "ShutdownMode":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"Unsupported shutdown mode type: {type(value).__name__}")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            valid = ", ".join(m.value for m in cls)
            raise ValueError(f"Invalid shutdown_mode {value!r}; expected one of: {valid}") from exc


class RunContext(StrEnum):
    """Distinguishes lab, demo, offline, and regression replay runs (A09)."""

    LAB = "lab"
    DEMO = "demo"
    OFFLINE = "offline"
    REPLAY = "replay"

    @classmethod
    def parse(cls, value: str | None) -> "RunContext":
        if not value:
            return cls.DEMO
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            valid = ", ".join(c.value for c in cls)
            raise ValueError(f"Invalid RUN_CONTEXT {value!r}; expected one of: {valid}") from exc


@dataclass(frozen=True)
class ClampedTimings:
    """Validated and clamped shutdown timing values (A04)."""

    prestop_sleep_seconds: float
    drain_timeout_seconds: float
    raw_prestop_sleep_seconds: Any
    raw_drain_timeout_seconds: Any
    clamped: bool
    notes: tuple[str, ...] = ()


def _coerce_finite_float(raw: Any, default: float, name: str, notes: list[str]) -> tuple[float, bool]:
    if raw is None or raw == "":
        notes.append(f"{name}:missing->default({default})")
        return default, False
    try:
        parsed = float(raw)
    except (TypeError, ValueError):
        notes.append(f"{name}:invalid({raw!r})->default({default})")
        return default, True
    if not math.isfinite(parsed):
        notes.append(f"{name}:non_finite({raw!r})->default({default})")
        return default, True
    return parsed, False


def clamp_timings(
    prestop_sleep_seconds: Any = DEFAULT_PRESTOP_SLEEP_SECONDS,
    drain_timeout_seconds: Any = DEFAULT_DRAIN_TIMEOUT_SECONDS,
) -> ClampedTimings:
    """Validate and clamp sleep to [0, 15] s and drain to [0, 25] s (A04)."""
    notes: list[str] = []
    sleep_val, sleep_defaulted = _coerce_finite_float(
        prestop_sleep_seconds, DEFAULT_PRESTOP_SLEEP_SECONDS, "prestop_sleep_seconds", notes
    )
    drain_val, drain_defaulted = _coerce_finite_float(
        drain_timeout_seconds, DEFAULT_DRAIN_TIMEOUT_SECONDS, "drain_timeout_seconds", notes
    )

    clamped = sleep_defaulted or drain_defaulted

    if sleep_val < MIN_PRESTOP_SLEEP_SECONDS:
        notes.append(f"prestop_sleep_seconds:clamped({sleep_val}->{MIN_PRESTOP_SLEEP_SECONDS})")
        sleep_val = MIN_PRESTOP_SLEEP_SECONDS
        clamped = True
    elif sleep_val > MAX_PRESTOP_SLEEP_SECONDS:
        notes.append(f"prestop_sleep_seconds:clamped({sleep_val}->{MAX_PRESTOP_SLEEP_SECONDS})")
        sleep_val = MAX_PRESTOP_SLEEP_SECONDS
        clamped = True

    if drain_val < MIN_DRAIN_TIMEOUT_SECONDS:
        notes.append(f"drain_timeout_seconds:clamped({drain_val}->{MIN_DRAIN_TIMEOUT_SECONDS})")
        drain_val = MIN_DRAIN_TIMEOUT_SECONDS
        clamped = True
    elif drain_val > MAX_DRAIN_TIMEOUT_SECONDS:
        notes.append(f"drain_timeout_seconds:clamped({drain_val}->{MAX_DRAIN_TIMEOUT_SECONDS})")
        drain_val = MAX_DRAIN_TIMEOUT_SECONDS
        clamped = True

    return ClampedTimings(
        prestop_sleep_seconds=sleep_val,
        drain_timeout_seconds=drain_val,
        raw_prestop_sleep_seconds=prestop_sleep_seconds,
        raw_drain_timeout_seconds=drain_timeout_seconds,
        clamped=clamped,
        notes=tuple(notes),
    )


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class ServiceConfig:
    """Runtime service settings supplied via environment variables.

    Note: Shutdown mode is NEVER evaluated from Flagsmith at startup (A03).
    """

    host: str = "0.0.0.0"
    port: int = 8080
    pod_uid: str = field(default_factory=lambda: f"local-{uuid.uuid4().hex[:12]}")
    pod_name: str = field(default_factory=socket.gethostname)
    namespace: str = "default"
    run_id: str = "local-run"
    identity: str = "svc-short_api"
    workload_profile: str = "short_api"
    traffic_label: str = "simulated"
    run_context: RunContext = RunContext.DEMO

    # A09: FORCE_MODE is limited to `none` and explicit `replay` runs; never overrides `lab`.
    force_mode: str | None = None
    force_prestop_sleep_seconds: float | None = None
    force_drain_timeout_seconds: float | None = None

    # Policy evaluation settings (A03, A07, A08, A09).
    offline_fixture_path: str | None = None
    policy_adapter_module: str | None = None
    allow_remote_fallback: bool = False
    remote_fallback_timeout_seconds: float = REMOTE_FALLBACK_TIMEOUT_SECONDS

    # HTTP/1.1 keep-alive settings (A06).
    keepalive_timeout_seconds: float = 75.0
    stop_listening_on_drain: bool = True
    exit_process_on_shutdown: bool = True

    def __post_init__(self) -> None:
        if not (0 <= self.port <= 65535):
            raise ValueError(f"port must be in 0..65535, got {self.port}")
        if self.remote_fallback_timeout_seconds <= 0 or self.remote_fallback_timeout_seconds > REMOTE_FALLBACK_TIMEOUT_SECONDS:
            raise ValueError(
                f"remote_fallback_timeout_seconds must be in (0, {REMOTE_FALLBACK_TIMEOUT_SECONDS}], "
                f"got {self.remote_fallback_timeout_seconds}"
            )
        # Validate FORCE_MODE boundaries early (A09).
        if self.force_mode is not None and self.force_mode != "":
            parsed = ShutdownMode.parse(self.force_mode)
            if self.run_context == RunContext.LAB:
                raise ValueError(
                    "FORCE_MODE is forbidden in lab runs (A09): lab experiments must evaluate shutdown_mode via Flagsmith."
                )
            if self.run_context != RunContext.REPLAY and parsed != ShutdownMode.NONE:
                raise ValueError(
                    f"FORCE_MODE={parsed.value!r} is only permitted for 'none' demo baseline or explicit 'replay' context "
                    f"(got run_context={self.run_context.value!r})."
                )

    @property
    def traits(self) -> dict[str, str]:
        return {
            "workload_profile": self.workload_profile,
            "traffic": self.traffic_label,
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "ServiceConfig":
        env = os.environ if environ is None else environ
        raw_force_sleep = env.get("FORCE_PRESTOP_SLEEP_SECONDS")
        raw_force_drain = env.get("FORCE_DRAIN_TIMEOUT_SECONDS")
        raw_remote_timeout = env.get("REMOTE_FALLBACK_TIMEOUT_SECONDS")
        return cls(
            host=env.get("HOST", "0.0.0.0"),
            port=int(env.get("PORT", "8080")),
            pod_uid=env.get("POD_UID") or f"local-{uuid.uuid4().hex[:12]}",
            pod_name=env.get("POD_NAME") or socket.gethostname(),
            namespace=env.get("NAMESPACE", "default"),
            run_id=env.get("RUN_ID", "local-run"),
            identity=env.get("IDENTITY", "svc-short_api"),
            workload_profile=env.get("WORKLOAD_PROFILE", "short_api"),
            traffic_label=env.get("TRAFFIC_LABEL", "simulated"),
            run_context=RunContext.parse(env.get("RUN_CONTEXT", "demo")),
            force_mode=(env.get("FORCE_MODE") or None),
            force_prestop_sleep_seconds=float(raw_force_sleep) if raw_force_sleep else None,
            force_drain_timeout_seconds=float(raw_force_drain) if raw_force_drain else None,
            # DEV/TEST ONLY simple-JSON fixture. Real offline runs set FLAGSMITH_OFFLINE_ENVIRONMENT_FILE,
            # which C's SDK adapter reads directly; it is deliberately NOT mapped here (A09).
            offline_fixture_path=(env.get("OFFLINE_FIXTURE_PATH") or None),
            policy_adapter_module=(env.get("POLICY_ADAPTER_MODULE") or None),
            allow_remote_fallback=_parse_bool(env.get("ALLOW_REMOTE_FALLBACK"), default=False),
            remote_fallback_timeout_seconds=(
                float(raw_remote_timeout) if raw_remote_timeout else REMOTE_FALLBACK_TIMEOUT_SECONDS
            ),
            keepalive_timeout_seconds=float(env.get("KEEPALIVE_TIMEOUT_SECONDS", "75.0")),
            stop_listening_on_drain=_parse_bool(env.get("STOP_LISTENING_ON_DRAIN"), default=True),
            exit_process_on_shutdown=_parse_bool(env.get("EXIT_PROCESS_ON_SHUTDOWN"), default=True),
        )
