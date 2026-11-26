"""Dr Doom sample service with shutdown-time Flagsmith policy evaluation."""

from sample_service.config import (
    DEFAULT_DRAIN_TIMEOUT_SECONDS,
    DEFAULT_PRESTOP_SLEEP_SECONDS,
    MAX_DRAIN_TIMEOUT_SECONDS,
    MAX_PRESTOP_SLEEP_SECONDS,
    REMOTE_FALLBACK_TIMEOUT_SECONDS,
    TERMINATION_GRACE_PERIOD_SECONDS,
    RunContext,
    ServiceConfig,
    ShutdownMode,
    clamp_timings,
)

__all__ = [
    "DEFAULT_DRAIN_TIMEOUT_SECONDS",
    "DEFAULT_PRESTOP_SLEEP_SECONDS",
    "MAX_DRAIN_TIMEOUT_SECONDS",
    "MAX_PRESTOP_SLEEP_SECONDS",
    "REMOTE_FALLBACK_TIMEOUT_SECONDS",
    "TERMINATION_GRACE_PERIOD_SECONDS",
    "RunContext",
    "ServiceConfig",
    "ShutdownMode",
    "clamp_timings",
]
