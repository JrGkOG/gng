"""Shutdown-time policy evaluation, C PR #6 PolicyAdapter bridge, offline fixtures, and bounded fallbacks (A03, A04, A07-A09)."""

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
    """Normalized output from Person C's policy adapter (C -> A contract, aligned with PR #6)."""

    mode: str | None
    prestop_sleep_seconds: Any = DEFAULT_PRESTOP_SLEEP_SECONDS
    drain_timeout_seconds: Any = DEFAULT_DRAIN_TIMEOUT_SECONDS
    evaluation_source: str = "local"
    cache_revision: str | None = None
    exposure_status: str = "queued"
    available: bool = True
    error: str | None = None
    variant: str | None = None
    experiment_id: int | None = None
    warnings: tuple[str, ...] = ()

    @classmethod
    def from_any(cls, raw: Any) -> "PolicyResult":
        if isinstance(raw, cls):
            return raw
        if hasattr(raw, "to_dict") and callable(raw.to_dict):
            return cls.from_mapping(raw.to_dict())
        if isinstance(raw, Mapping):
            return cls.from_mapping(raw)
        raise TypeError(f"Unsupported policy result type: {type(raw).__name__}")

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "PolicyResult":
        # Supports both Deepak's PR #6 field names (`sleep_seconds`, `drain_seconds`, `source`,
        # `environment_revision`, `exposure`, `fallback_reason`) and legacy aliases.
        mode = data.get("mode") if "mode" in data else data.get("shutdown_mode")
        sleep_val = (
            data["sleep_seconds"]
            if "sleep_seconds" in data
            else data.get("prestop_sleep_seconds", DEFAULT_PRESTOP_SLEEP_SECONDS)
        )
        drain_val = (
            data["drain_seconds"]
            if "drain_seconds" in data
            else data.get("drain_timeout_seconds", DEFAULT_DRAIN_TIMEOUT_SECONDS)
        )
        source = str(data.get("source") or data.get("evaluation_source") or "local")
        revision = (
            data["environment_revision"]
            if "environment_revision" in data
            else data.get("cache_revision")
        )
        exposure = str(data.get("exposure") or data.get("exposure_status") or "unknown")
        fallback_reason = data.get("fallback_reason") or data.get("error")

        # If C's adapter already fell back due to unavailable data, preserve its exact fallback_reason.
        available = bool(data.get("available", True))
        reason_str = str(fallback_reason) if fallback_reason else ""
        if source == "fallback" and (
            reason_str
            in {
                "local_environment_unavailable",
                "no_flagsmith_configuration",
                "client_unavailable",
            }
            or reason_str.startswith(("local_init_error:", "offline_file_unavailable:"))
        ):
            available = False

        raw_warnings = data.get("warnings") or ()
        warnings_tuple = tuple(str(w) for w in raw_warnings) if isinstance(raw_warnings, (list, tuple)) else ()

        return cls(
            mode=mode,
            prestop_sleep_seconds=sleep_val,
            drain_timeout_seconds=drain_val,
            evaluation_source=source,
            cache_revision=revision,
            exposure_status=exposure,
            available=available,
            error=str(fallback_reason) if fallback_reason else None,
            variant=data.get("variant"),
            experiment_id=data.get("experiment_id"),
            warnings=warnings_tuple,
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
    variant: str | None = None
    experiment_id: int | None = None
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
    """Contract boundary C -> A: supports either `evaluate_shutdown_policy(identity, traits)` or C's `evaluate(identity, traits)`."""

    def evaluate_shutdown_policy(
        self,
        identity: str,
        traits: Mapping[str, str],
    ) -> Any:
        ...


class CPolicyAdapterBridge:
    """Wraps Person C's `flagsmith_integration.adapter.PolicyAdapter` (`evaluate` + bounded `close`)."""

    def __init__(self, c_adapter: Any) -> None:
        self._c_adapter = c_adapter

    def evaluate_shutdown_policy(
        self,
        identity: str,
        traits: Mapping[str, str],
    ) -> PolicyResult:
        raw = self._c_adapter.evaluate(identity, traits)
        return PolicyResult.from_any(raw)

    def close(self, timeout_seconds: float = 2.0) -> None:
        close_fn = getattr(self._c_adapter, "close", None)
        if callable(close_fn):
            sig = inspect.signature(close_fn)
            if len(sig.parameters) >= 1:
                close_fn(timeout_seconds)
            else:
                close_fn()


DEV_FIXTURE_SOURCE = "dev_fixture_not_sdk"
DEV_FIXTURE_EXPOSURE = "not_tracked_dev_fixture"


class OfflineFixturePolicyAdapter:
    """DEV/TEST ONLY: evaluates shutdown policy from a simple JSON file, without the Flagsmith SDK.

    This is NOT the A09 evaluation path. Real offline runs (`make demo-offline`) go through
    Deepak's SDK adapter (`flagsmith_integration.adapter.PolicyAdapter`, offline mode via
    `FLAGSMITH_OFFLINE_ENVIRONMENT_FILE`). This adapter exists so A's lifecycle tests and
    `tests/service/rehearse_local.py` can run without the SDK installed.

    - Used only when `OFFLINE_FIXTURE_PATH` is set explicitly and C's adapter is not installed.
    - Never used for `lab` runs (see `load_policy_adapter`).
    - Every decision is labelled `evaluation_source="dev_fixture_not_sdk"` so it can never be
      mistaken for an SDK result.

    Re-reads the JSON file on every evaluation call so that an edited fixture takes effect on the
    very next shutdown (A03).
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

        revision = str(
            raw.get("environment_revision")
            or raw.get("cache_revision")
            or raw.get("updated_at")
            or raw.get("revision")
            or f"mtime:{self._fixture_path.stat().st_mtime_ns}"
        )

        identities = raw.get("identities")
        selected: Mapping[str, Any] = {}
        if isinstance(identities, Mapping) and identity in identities and isinstance(identities[identity], Mapping):
            selected = identities[identity]
        else:
            profile = traits.get("workload_profile")
            segments = raw.get("segments")
            if isinstance(segments, Mapping) and profile and profile in segments and isinstance(segments[profile], Mapping):
                selected = segments[profile]
            elif isinstance(raw.get("defaults"), Mapping):
                selected = raw["defaults"]
            else:
                selected = raw

        defaults = raw.get("defaults") if isinstance(raw.get("defaults"), Mapping) else {}
        mode = selected.get("shutdown_mode", selected.get("mode", defaults.get("shutdown_mode")))
        sleep_s = selected.get(
            "shutdown_sleep_seconds",
            selected.get(
                "prestop_sleep_seconds",
                defaults.get("prestop_sleep_seconds", DEFAULT_PRESTOP_SLEEP_SECONDS),
            ),
        )
        drain_s = selected.get(
            "shutdown_drain_seconds",
            selected.get(
                "drain_timeout_seconds",
                defaults.get("drain_timeout_seconds", DEFAULT_DRAIN_TIMEOUT_SECONDS),
            ),
        )
        return PolicyResult(
            mode=mode,
            prestop_sleep_seconds=sleep_s,
            drain_timeout_seconds=drain_s,
            evaluation_source=DEV_FIXTURE_SOURCE,
            cache_revision=revision,
            exposure_status=DEV_FIXTURE_EXPOSURE,
            available=True,
        )


def _wrap_candidate_adapter(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "evaluate_shutdown_policy") and callable(obj.evaluate_shutdown_policy):
        return obj
    if hasattr(obj, "evaluate") and callable(obj.evaluate):
        return CPolicyAdapterBridge(obj)
    raise TypeError(f"Adapter {obj!r} exposes neither evaluate_shutdown_policy() nor evaluate()")


def load_policy_adapter(config: ServiceConfig) -> Any:
    """Resolve C's policy adapter at pod startup (starts 10s poller only; NEVER evaluates flags at startup)."""
    # 0. Forced replay / `none` demo baseline runs never query Flagsmith (A09).
    if config.force_mode:
        return None

    # 1. Explicit adapter module override (`module:callable_or_class`)
    if config.policy_adapter_module:
        module_name, _, attr_name = config.policy_adapter_module.partition(":")
        mod = importlib.import_module(module_name)
        target = getattr(mod, attr_name or "create_policy_adapter")
        if hasattr(target, "from_env") and callable(target.from_env):
            return _wrap_candidate_adapter(target.from_env())
        if callable(target):
            instance = target(config) if len(inspect.signature(target).parameters) >= 1 else target()
            return _wrap_candidate_adapter(instance)
        return _wrap_candidate_adapter(target)

    # 2. Person C's `flagsmith_integration.adapter.PolicyAdapter.from_env()` (PR #6). It reads
    #    FLAGSMITH_OFFLINE_ENVIRONMENT_FILE or FLAGSMITH_ENVIRONMENT_KEY itself.
    load_problem: str | None = None
    try:
        c_mod = importlib.import_module("flagsmith_integration.adapter")
        c_cls = getattr(c_mod, "PolicyAdapter", None)
        if c_cls is not None and hasattr(c_cls, "from_env"):
            return _wrap_candidate_adapter(c_cls.from_env())
        load_problem = "c_adapter_missing_policyadapter_from_env"
    except ModuleNotFoundError as exc:
        if exc.name not in {"flagsmith_integration", "flagsmith_integration.adapter"}:
            # C's module is present but a dependency (e.g. the flagsmith SDK) is not installed.
            load_problem = f"c_adapter_dependency_missing:{exc.name}"

    # 3. DEV/TEST ONLY JSON fixture, opted into with OFFLINE_FIXTURE_PATH. Never for lab runs.
    if config.offline_fixture_path and config.run_context != RunContext.LAB:
        return OfflineFixturePolicyAdapter(config.offline_fixture_path)

    if load_problem:
        return UnavailablePolicyAdapter(load_problem)
    return None


class UnavailablePolicyAdapter:
    """Stands in when C's adapter could not be loaded, so the fallback evidence says why (A07)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def evaluate_shutdown_policy(self, identity: str, traits: Mapping[str, str]) -> PolicyResult:
        return PolicyResult(
            mode=None,
            evaluation_source="adapter_unavailable",
            exposure_status="not_evaluated",
            available=False,
            error=self.reason,
        )


async def _invoke_adapter(adapter: Any, identity: str, traits: Mapping[str, str]) -> PolicyResult:
    wrapped = _wrap_candidate_adapter(adapter)
    result = wrapped.evaluate_shutdown_policy(identity, traits)
    if inspect.isawaitable(result):
        result = await result
    return PolicyResult.from_any(result)


class BoundedPolicyEvaluator:
    """Evaluates shutdown policy ONLY on shutdown trigger with strict clamping and fallbacks."""

    def __init__(
        self,
        config: ServiceConfig,
        adapter: Any = None,
        remote_adapter: Any = None,
    ) -> None:
        self._config = config
        self._adapter = _wrap_candidate_adapter(adapter) if adapter is not None else None
        self._remote_adapter = _wrap_candidate_adapter(remote_adapter) if remote_adapter is not None else None

    async def close(self, timeout_seconds: float = 2.0) -> tuple[float, str | None]:
        """Flush any queued Flagsmith exposure events off the event loop within <= 2s (C02/A08).

        Returns `(duration_ms, error_or_none)` so callers can record bounded flush telemetry in
        `process_exiting` evidence without ever blocking pod termination.
        """
        started = time.monotonic()
        errors: list[str] = []
        for candidate in (self._adapter, self._remote_adapter):
            close_fn = getattr(candidate, "close", None)
            if callable(close_fn):
                try:
                    sig = inspect.signature(close_fn)
                    if len(sig.parameters) >= 1:
                        await asyncio.wait_for(
                            asyncio.to_thread(close_fn, timeout_seconds),
                            timeout=timeout_seconds + 0.5,
                        )
                    else:
                        await asyncio.wait_for(
                            asyncio.to_thread(close_fn),
                            timeout=timeout_seconds + 0.5,
                        )
                except Exception as exc:
                    # Never block pod termination if analytics flush times out.
                    errors.append(f"{type(exc).__name__}:{exc}")
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return elapsed_ms, ("; ".join(errors) if errors else None)

    def _safe_fallback(
        self,
        *,
        source: str,
        reason: str,
        evaluated_at_utc: str,
        elapsed_ms: float,
        cache_revision: str | None = None,
        exposure_status: str = "not_evaluated",
        raw_mode: str | None = None,
        remote_used: bool = False,
        remote_ms: float = 0.0,
    ) -> PolicyDecision:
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
                self._adapter,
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
                        self._remote_adapter,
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

        if mode in (ShutdownMode.PRESTOP_SLEEP, ShutdownMode.SLEEP_THEN_DRAIN):
            effective_sleep = (
                max(0.0, timings.prestop_sleep_seconds - (remote_ms / 1000.0))
                if remote_used
                else timings.prestop_sleep_seconds
            )
        else:
            effective_sleep = 0.0

        source = "flagsmith_remote_fallback" if remote_used else raw_result.evaluation_source
        elapsed_ms = (time.monotonic() - start) * 1000.0
        combined_notes = tuple([*timings.notes, *raw_result.warnings])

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
            variant=raw_result.variant,
            experiment_id=raw_result.experiment_id,
            clamped=timings.clamped or any("clamped" in w for w in raw_result.warnings),
            clamp_notes=combined_notes,
            fallback_reason=raw_result.error,
        )
