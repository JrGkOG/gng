"""Shutdown-time policy evaluation, offline fixture support, and bounded fallbacks (A03, A04, A07-A09)."""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Protocol, runtime_checkable

from sample_service.config import (
    DEFAULT_DRAIN_TIMEOUT_SECONDS,
    DEFAULT_PRESTOP_SLEEP_SECONDS,
    RunContext,
    ServiceConfig,
    ShutdownMode,
    clamp_timings,
)
from sample_service.evidence import utc_now_iso


@dataclass(frozen=True)
class PolicyResult:
    """Raw output from C's policy adapter (C -> A contract)."""

    mode: str | None
    prestop_sleep_seconds: Any = DEFAULT_PRESTOP_SLEEP_SECONDS
    drain_timeout_seconds: Any = DEFAULT_DRAIN_TIMEOUT_SECONDS
    evaluation_source: str = "flagsmith_local"
    cache_revision: str | None = None
    exposure_status: str = "recorded_local"
    available: bool = True
    error: str | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "PolicyResult":
        return cls(
            mode=data.get("mode") if "mode" in data else data.get("shutdown_mode"),
            prestop_sleep_seconds=data.get("prestop_sleep_seconds", DEFAULT_PRESTOP_SLEEP_SECONDS),
            drain_timeout_seconds=data.get("drain_timeout_seconds", DEFAULT_DRAIN_TIMEOUT_SECONDS),
            evaluation_source=str(data.get("evaluation_source", data.get("source", "flagsmith_local"))),
            cache_revision=data.get("cache_revision"),
            exposure_status=str(data.get("exposure_status", "unknown")),
            available=bool(data.get("available", True)),
            error=data.get("error"),
        )


@dataclass(frozen=True)
class PolicyDecision:
    """Validated, clamped, auditable shutdown decision captured at preStop (A03, A04, A07, A08)."""

    mode: ShutdownMode
    prestop_sleep_seconds: float
    effective_prestop_sleep_seconds: float
    drain_timeout_seconds: float
    evaluation_source: str
    cache_revision: str | None
    exposure_status: str
    identity: str
    traits: dict[str, str]
    run_context: str
    evaluated_at_utc: str
    evaluation_duration_ms: float
    remote_fallback_used: bool = False
    remote_fallback_duration_ms: float = 0.0
    raw_mode: str | None = None
    clamped: bool = False
    clamp_notes: tuple[str, ...] = field(default_factory=tuple)
    fallback_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["mode"] = self.mode.value
        payload["clamp_notes"] = list(self.clamp_notes)
        return payload


@runtime_checkable
class PolicyAdapter(Protocol):
    """Contract boundary C -> A: evaluates shutdown_mode and timings at preStop."""

    def evaluate_shutdown_policy(
        self,
        identity: str,
        traits: Mapping[str, str],
    ) -> PolicyResult | Mapping[str, Any] | Awaitable[PolicyResult | Mapping[str, Any]]:
        ...


class OfflineFixturePolicyAdapter:
    """Evaluates shutdown policy from an offline JSON fixture (C -> A offline parity, A09).

    Re-reads the JSON file on every evaluation call so that a refreshed offline fixture
    immediately takes effect on the very next rollout (A03).
    """

    def __init__(self, fixture_path: str | Path) -> None:
        self._fixture_path = Path(fixture_path)

    @property
    def fixture_path(self) -> Path:
        return self._fixture_path

    def evaluate_shutdown_policy(
        self,
        identity: str,
        traits: Mapping[str, str],
    ) -> PolicyResult:
        if not self._fixture_path.is_file():
            return PolicyResult(
                mode=None,
                evaluation_source="offline_fixture_missing",
                cache_revision=None,
                exposure_status="unavailable",
                available=False,
                error=f"Offline fixture not found: {self._fixture_path}",
            )

        try:
            raw = json.loads(self._fixture_path.read_text(encoding="utf-8"))
        except Exception as exc:
            return PolicyResult(
                mode=None,
                evaluation_source="offline_fixture_corrupt",
                cache_revision=None,
                exposure_status="unavailable",
                available=False,
                error=f"Failed to parse offline fixture: {exc}",
            )

        revision = str(raw.get("cache_revision") or raw.get("revision") or f"mtime:{self._fixture_path.stat().st_mtime_ns}")

        # 1. Exact identity override
        identities = raw.get("identities") or {}
        selected: Mapping[str, Any] = {}
        if identity in identities and isinstance(identities[identity], Mapping):
            selected = identities[identity]
        else:
            # 2. Segment override matching workload_profile trait
            profile = traits.get("workload_profile")
            segments = raw.get("segments") or {}
            if profile and profile in segments and isinstance(segments[profile], Mapping):
                selected = segments[profile]
            else:
                # 3. Environment defaults
                selected = raw.get("defaults") or raw

        mode = selected.get("shutdown_mode", raw.get("defaults", {}).get("shutdown_mode"))
        sleep_s = selected.get(
            "prestop_sleep_seconds",
            raw.get("defaults", {}).get("prestop_sleep_seconds", DEFAULT_PRESTOP_SLEEP_SECONDS),
        )
        drain_s = selected.get(
            "drain_timeout_seconds",
            raw.get("defaults", {}).get("drain_timeout_seconds", DEFAULT_DRAIN_TIMEOUT_SECONDS),
        )
        synthetic = bool(raw.get("synthetic", False))
        source = "flagsmith_offline_synthetic_fixture" if synthetic else "flagsmith_offline_fixture"

        return PolicyResult(
            mode=mode,
            prestop_sleep_seconds=sleep_s,
            drain_timeout_seconds=drain_s,
            evaluation_source=source,
            cache_revision=revision,
            exposure_status="offline_no_exposure",
            available=True,
        )


def load_policy_adapter(config: ServiceConfig) -> PolicyAdapter | None:
    """Resolve C's policy adapter (explicit module, offline fixture, or auto-discovered C module)."""
    if config.policy_adapter_module:
        module_name, _, attr_name = config.policy_adapter_module.partition(":")
        mod = importlib.import_module(module_name)
        target = getattr(mod, attr_name or "create_policy_adapter")
        if isinstance(target, PolicyAdapter):
            return target
        if callable(target):
            instance = target(config) if len(inspect.signature(target).parameters) >= 1 else target()
            if isinstance(instance, PolicyAdapter):
                return instance
        raise TypeError(f"{config.policy_adapter_module!r} did not resolve to a PolicyAdapter")

    if config.offline_fixture_path:
        return OfflineFixturePolicyAdapter(config.offline_fixture_path)

    # Attempt optional integration with Person C's flagsmith_integration module if implemented.
    try:
        mod = importlib.import_module("flagsmith_integration.policy")
        factory = getattr(mod, "create_policy_adapter", None)
        if callable(factory):
            adapter = factory()
            if isinstance(adapter, PolicyAdapter):
                return adapter
    except ModuleNotFoundError:
        pass

    return None


async def _invoke_adapter(
    fn: Callable[[str, Mapping[str, str]], Any],
    identity: str,
    traits: Mapping[str, str],
) -> PolicyResult:
    result = fn(identity, traits)
    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, PolicyResult):
        return result
    if isinstance(result, Mapping):
        return PolicyResult.from_mapping(result)
    raise TypeError(f"Policy adapter returned unsupported type: {type(result).__name__}")


class BoundedPolicyEvaluator:
    """Evaluates shutdown policy ONLY on shutdown trigger with strict clamping and fallbacks."""

    def __init__(
        self,
        config: ServiceConfig,
        adapter: PolicyAdapter | None = None,
        remote_adapter: PolicyAdapter | None = None,
    ) -> None:
        self._config = config
        self._adapter = adapter
        self._remote_adapter = remote_adapter

    def _safe_fallback(
        self,
        *,
        source: str,
        reason: str,
        evaluated_at_utc: str,
        elapsed_ms: float,
        cache_revision: str | None = None,
        exposure_status: str = "unavailable",
        raw_mode: str | None = None,
        remote_used: bool = False,
        remote_ms: float = 0.0,
    ) -> PolicyDecision:
        # A07/A08: On unavailable data or timeout, fall back to prestop_sleep with default timings.
        sleep_s = DEFAULT_PRESTOP_SLEEP_SECONDS
        effective_sleep = max(0.0, sleep_s - (remote_ms / 1000.0)) if remote_used else sleep_s
        return PolicyDecision(
            mode=ShutdownMode.PRESTOP_SLEEP,
            prestop_sleep_seconds=sleep_s,
            effective_prestop_sleep_seconds=round(effective_sleep, 4),
            drain_timeout_seconds=DEFAULT_DRAIN_TIMEOUT_SECONDS,
            evaluation_source=source,
            cache_revision=cache_revision,
            exposure_status=exposure_status,
            identity=self._config.identity,
            traits=dict(self._config.traits),
            run_context=self._config.run_context.value,
            evaluated_at_utc=evaluated_at_utc,
            evaluation_duration_ms=round(elapsed_ms, 3),
            remote_fallback_used=remote_used,
            remote_fallback_duration_ms=round(remote_ms, 3),
            raw_mode=raw_mode,
            clamped=False,
            clamp_notes=(),
            fallback_reason=reason,
        )

    async def evaluate(self) -> PolicyDecision:
        """Evaluate shutdown policy for the configured pod identity and traits (A03-A09)."""
        start = time.monotonic()
        evaluated_at = utc_now_iso()

        # A09: FORCE_MODE path — strictly restricted to `none` demo baseline or explicit `replay`.
        if self._config.force_mode:
            forced_mode = ShutdownMode.parse(self._config.force_mode)
            if self._config.run_context == RunContext.LAB:
                raise RuntimeError("FORCE_MODE cannot override lab assignment (A09)")
            timings = clamp_timings(
                self._config.force_prestop_sleep_seconds
                if self._config.force_prestop_sleep_seconds is not None
                else DEFAULT_PRESTOP_SLEEP_SECONDS,
                self._config.force_drain_timeout_seconds
                if self._config.force_drain_timeout_seconds is not None
                else DEFAULT_DRAIN_TIMEOUT_SECONDS,
            )
            effective_sleep = (
                timings.prestop_sleep_seconds
                if forced_mode in (ShutdownMode.PRESTOP_SLEEP, ShutdownMode.SLEEP_THEN_DRAIN)
                else 0.0
            )
            source = "forced_replay" if self._config.run_context == RunContext.REPLAY else "forced_none_demo"
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return PolicyDecision(
                mode=forced_mode,
                prestop_sleep_seconds=timings.prestop_sleep_seconds,
                effective_prestop_sleep_seconds=effective_sleep,
                drain_timeout_seconds=timings.drain_timeout_seconds,
                evaluation_source=source,
                cache_revision=None,
                exposure_status="forced_no_exposure",
                identity=self._config.identity,
                traits=dict(self._config.traits),
                run_context=self._config.run_context.value,
                evaluated_at_utc=evaluated_at,
                evaluation_duration_ms=round(elapsed_ms, 3),
                raw_mode=self._config.force_mode,
                clamped=timings.clamped,
                clamp_notes=timings.notes,
                fallback_reason=None,
            )

        # Primary evaluation via C's local or offline adapter.
        if self._adapter is None:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return self._safe_fallback(
                source="fallback_unavailable_data",
                reason="no_policy_adapter_configured",
                evaluated_at_utc=evaluated_at,
                elapsed_ms=elapsed_ms,
            )

        remote_used = False
        remote_ms = 0.0
        try:
            raw_result = await _invoke_adapter(
                self._adapter.evaluate_shutdown_policy,
                self._config.identity,
                self._config.traits,
            )
        except Exception as exc:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return self._safe_fallback(
                source="fallback_adapter_error",
                reason=f"local_adapter_exception:{type(exc).__name__}:{exc}",
                evaluated_at_utc=evaluated_at,
                elapsed_ms=elapsed_ms,
            )

        # A08: Bounded remote fallback when local exposure is unsupported or local data unavailable.
        needs_remote = (
            self._config.allow_remote_fallback
            and self._remote_adapter is not None
            and (
                not raw_result.available
                or raw_result.exposure_status in {"unsupported_local", "not_recorded_local"}
            )
        )
        if needs_remote and self._remote_adapter is not None:
            remote_used = True
            remote_start = time.monotonic()
            try:
                raw_result = await asyncio.wait_for(
                    _invoke_adapter(
                        self._remote_adapter.evaluate_shutdown_policy,
                        self._config.identity,
                        self._config.traits,
                    ),
                    timeout=self._config.remote_fallback_timeout_seconds,
                )
                remote_ms = (time.monotonic() - remote_start) * 1000.0
            except asyncio.TimeoutError:
                remote_ms = (time.monotonic() - remote_start) * 1000.0
                elapsed_ms = (time.monotonic() - start) * 1000.0
                return self._safe_fallback(
                    source="fallback_remote_timeout",
                    reason=f"remote_fallback_timeout_after_{self._config.remote_fallback_timeout_seconds}s",
                    evaluated_at_utc=evaluated_at,
                    elapsed_ms=elapsed_ms,
                    exposure_status="remote_timeout",
                    remote_used=True,
                    remote_ms=remote_ms,
                )
            except Exception as exc:
                remote_ms = (time.monotonic() - remote_start) * 1000.0
                elapsed_ms = (time.monotonic() - start) * 1000.0
                return self._safe_fallback(
                    source="fallback_remote_error",
                    reason=f"remote_adapter_exception:{type(exc).__name__}:{exc}",
                    evaluated_at_utc=evaluated_at,
                    elapsed_ms=elapsed_ms,
                    exposure_status="remote_error",
                    remote_used=True,
                    remote_ms=remote_ms,
                )

        if not raw_result.available:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return self._safe_fallback(
                source="fallback_unavailable_data",
                reason=raw_result.error or "local_environment_data_unavailable",
                evaluated_at_utc=evaluated_at,
                elapsed_ms=elapsed_ms,
                cache_revision=raw_result.cache_revision,
                exposure_status=raw_result.exposure_status,
                raw_mode=raw_result.mode,
                remote_used=remote_used,
                remote_ms=remote_ms,
            )

        # Validate mode; never silently substitute invalid/missing mode without fallback evidence (A07).
        try:
            mode = ShutdownMode.parse(raw_result.mode)
        except ValueError as exc:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return self._safe_fallback(
                source="fallback_invalid_mode",
                reason=str(exc),
                evaluated_at_utc=evaluated_at,
                elapsed_ms=elapsed_ms,
                cache_revision=raw_result.cache_revision,
                exposure_status=raw_result.exposure_status,
                raw_mode=str(raw_result.mode),
                remote_used=remote_used,
                remote_ms=remote_ms,
            )

        # In scored lab runs, `none` must never be applied as an experiment arm (A02).
        if self._config.run_context == RunContext.LAB and mode == ShutdownMode.NONE:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return self._safe_fallback(
                source="fallback_disallowed_none_in_lab",
                reason="mode 'none' is excluded from lab experiments (A02)",
                evaluated_at_utc=evaluated_at,
                elapsed_ms=elapsed_ms,
                cache_revision=raw_result.cache_revision,
                exposure_status=raw_result.exposure_status,
                raw_mode=mode.value,
                remote_used=remote_used,
                remote_ms=remote_ms,
            )

        timings = clamp_timings(
            raw_result.prestop_sleep_seconds,
            raw_result.drain_timeout_seconds,
        )

        # A08: Account for remote fallback time inside sleep where applicable;
        # for drain_then_exit, do NOT hide added latency — keep effective sleep at 0.0 and record evaluation_duration_ms.
        if mode in (ShutdownMode.PRESTOP_SLEEP, ShutdownMode.SLEEP_THEN_DRAIN):
            effective_sleep = max(0.0, timings.prestop_sleep_seconds - (remote_ms / 1000.0)) if remote_used else timings.prestop_sleep_seconds
        else:
            effective_sleep = 0.0

        source = "flagsmith_remote_fallback" if remote_used else raw_result.evaluation_source
        elapsed_ms = (time.monotonic() - start) * 1000.0

        return PolicyDecision(
            mode=mode,
            prestop_sleep_seconds=timings.prestop_sleep_seconds,
            effective_prestop_sleep_seconds=round(effective_sleep, 4),
            drain_timeout_seconds=timings.drain_timeout_seconds,
            evaluation_source=source,
            cache_revision=raw_result.cache_revision,
            exposure_status=raw_result.exposure_status,
            identity=self._config.identity,
            traits=dict(self._config.traits),
            run_context=self._config.run_context.value,
            evaluated_at_utc=evaluated_at,
            evaluation_duration_ms=round(elapsed_ms, 3),
            remote_fallback_used=remote_used,
            remote_fallback_duration_ms=round(remote_ms, 3),
            raw_mode=str(raw_result.mode),
            clamped=timings.clamped,
            clamp_notes=timings.notes,
            fallback_reason=None,
        )
