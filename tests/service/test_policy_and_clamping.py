"""Unit tests for shutdown-time policy evaluation, clamping, and bounded fallbacks (A03, A04, A07-A09)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from sample_service.config import (
    DEFAULT_DRAIN_TIMEOUT_SECONDS,
    DEFAULT_PRESTOP_SLEEP_SECONDS,
    MAX_DRAIN_TIMEOUT_SECONDS,
    MAX_PRESTOP_SLEEP_SECONDS,
    RunContext,
    ServiceConfig,
    ShutdownMode,
    clamp_timings,
)
from sample_service.policy import (
    BoundedPolicyEvaluator,
    OfflineFixturePolicyAdapter,
    PolicyResult,
)


def test_clamp_timings_defaults_and_bounds() -> None:
    """A04: Default sleep 12s and drain 25s; clamp sleep to [0, 15] and drain to [0, 25]."""
    defaults = clamp_timings()
    assert defaults.prestop_sleep_seconds == DEFAULT_PRESTOP_SLEEP_SECONDS == 12.0
    assert defaults.drain_timeout_seconds == DEFAULT_DRAIN_TIMEOUT_SECONDS == 25.0
    assert defaults.clamped is False

    high = clamp_timings(99.0, 120.0)
    assert high.prestop_sleep_seconds == MAX_PRESTOP_SLEEP_SECONDS == 15.0
    assert high.drain_timeout_seconds == MAX_DRAIN_TIMEOUT_SECONDS == 25.0
    assert high.clamped is True

    low = clamp_timings(-4.5, -1.0)
    assert low.prestop_sleep_seconds == 0.0
    assert low.drain_timeout_seconds == 0.0
    assert low.clamped is True

    invalid = clamp_timings("not-a-number", float("inf"))
    assert invalid.prestop_sleep_seconds == 12.0
    assert invalid.drain_timeout_seconds == 25.0
    assert invalid.clamped is True


def test_force_mode_forbidden_in_lab_context() -> None:
    """A09: FORCE_MODE is limited to `none` and explicit `replay`; never overrides `lab`."""
    with pytest.raises(ValueError, match="forbidden in lab runs"):
        ServiceConfig(run_context=RunContext.LAB, force_mode="sleep_then_drain")

    with pytest.raises(ValueError, match="forbidden in lab runs"):
        ServiceConfig(run_context=RunContext.LAB, force_mode="none")

    with pytest.raises(ValueError, match="only permitted"):
        ServiceConfig(run_context=RunContext.DEMO, force_mode="drain_then_exit")

    # Permitted cases: `none` demo baseline and explicit `replay`.
    demo_none = ServiceConfig(run_context=RunContext.DEMO, force_mode="none")
    assert demo_none.force_mode == "none"

    replay_cfg = ServiceConfig(run_context=RunContext.REPLAY, force_mode="sleep_then_drain")
    assert replay_cfg.force_mode == "sleep_then_drain"


@pytest.mark.asyncio
async def test_unavailable_data_falls_back_to_prestop_sleep_with_evidence() -> None:
    """A07: Missing/unavailable local data uses prestop_sleep/default timings with explicit reason."""
    cfg = ServiceConfig(identity="sim-short_api-001", run_context=RunContext.LAB)
    evaluator = BoundedPolicyEvaluator(cfg, adapter=None)
    decision = await evaluator.evaluate()

    assert decision.mode == ShutdownMode.PRESTOP_SLEEP
    assert decision.prestop_sleep_seconds == 12.0
    assert decision.drain_timeout_seconds == 25.0
    assert decision.evaluation_source == "fallback_unavailable_data"
    assert decision.fallback_reason == "no_policy_adapter_configured"


@pytest.mark.asyncio
async def test_none_mode_from_adapter_rejected_in_lab() -> None:
    """A02/A07: `none` is never an experiment arm in `lab` context."""

    class BadLabAdapter:
        def evaluate_shutdown_policy(self, identity: str, traits: dict[str, str]) -> PolicyResult:
            return PolicyResult(mode="none", prestop_sleep_seconds=12, drain_timeout_seconds=25)

    cfg = ServiceConfig(identity="sim-short_api-002", run_context=RunContext.LAB)
    decision = await BoundedPolicyEvaluator(cfg, adapter=BadLabAdapter()).evaluate()
    assert decision.mode == ShutdownMode.PRESTOP_SLEEP
    assert decision.evaluation_source == "fallback_disallowed_none_in_lab"
    assert decision.fallback_reason is not None


@pytest.mark.asyncio
async def test_remote_fallback_timeout_and_sleep_accounting() -> None:
    """A08: Enforce <=2s remote timeout; subtract remote time from sleep; don't hide drain_then_exit latency."""

    class LocalUnsupportedAdapter:
        def evaluate_shutdown_policy(self, identity: str, traits: dict[str, str]) -> PolicyResult:
            return PolicyResult(
                mode="sleep_then_drain",
                exposure_status="unsupported_local",
                available=True,
            )

    class SlowRemoteAdapter:
        async def evaluate_shutdown_policy(self, identity: str, traits: dict[str, str]) -> PolicyResult:
            await asyncio.sleep(0.3)
            return PolicyResult(mode="drain_then_exit", exposure_status="recorded_remote")

    # 1. Timeout case -> safe fallback to prestop_sleep
    timeout_cfg = ServiceConfig(
        identity="sim-long_requests-001",
        run_context=RunContext.LAB,
        allow_remote_fallback=True,
        remote_fallback_timeout_seconds=0.05,
    )
    timed_out = await BoundedPolicyEvaluator(
        timeout_cfg,
        adapter=LocalUnsupportedAdapter(),
        remote_adapter=SlowRemoteAdapter(),
    ).evaluate()
    assert timed_out.mode == ShutdownMode.PRESTOP_SLEEP
    assert timed_out.evaluation_source == "fallback_remote_timeout"
    assert timed_out.remote_fallback_used is True

    # 2. Fast remote returning sleep_then_drain -> subtracts remote elapsed from effective sleep
    class FastRemoteSleepAdapter:
        async def evaluate_shutdown_policy(self, identity: str, traits: dict[str, str]) -> PolicyResult:
            await asyncio.sleep(0.06)
            return PolicyResult(
                mode="sleep_then_drain",
                prestop_sleep_seconds=1.0,
                drain_timeout_seconds=10.0,
                exposure_status="recorded_remote",
            )

    ok_cfg = ServiceConfig(
        identity="sim-long_requests-002",
        run_context=RunContext.LAB,
        allow_remote_fallback=True,
        remote_fallback_timeout_seconds=1.0,
    )
    sleep_decision = await BoundedPolicyEvaluator(
        ok_cfg,
        adapter=LocalUnsupportedAdapter(),
        remote_adapter=FastRemoteSleepAdapter(),
    ).evaluate()
    assert sleep_decision.mode == ShutdownMode.SLEEP_THEN_DRAIN
    assert sleep_decision.remote_fallback_used is True
    assert sleep_decision.effective_prestop_sleep_seconds < 1.0

    # 3. Fast remote returning drain_then_exit -> effective sleep stays 0.0 and evaluation_duration_ms recorded
    class FastRemoteDrainAdapter:
        async def evaluate_shutdown_policy(self, identity: str, traits: dict[str, str]) -> PolicyResult:
            await asyncio.sleep(0.04)
            return PolicyResult(
                mode="drain_then_exit",
                prestop_sleep_seconds=12.0,
                drain_timeout_seconds=15.0,
                exposure_status="recorded_remote",
            )

    drain_decision = await BoundedPolicyEvaluator(
        ok_cfg,
        adapter=LocalUnsupportedAdapter(),
        remote_adapter=FastRemoteDrainAdapter(),
    ).evaluate()
    assert drain_decision.mode == ShutdownMode.DRAIN_THEN_EXIT
    assert drain_decision.effective_prestop_sleep_seconds == 0.0
    assert drain_decision.evaluation_duration_ms >= 35.0


@pytest.mark.asyncio
async def test_offline_fixture_refresh_affects_next_rollout(tmp_path: Path) -> None:
    """A03 & A09: Flag update in offline fixture takes effect on the very next preStop evaluation."""
    fixture_file = tmp_path / "offline-env.json"
    fixture_file.write_text(
        json.dumps(
            {
                "cache_revision": "rev-1",
                "segments": {
                    "long_requests": {
                        "shutdown_mode": "prestop_sleep",
                        "prestop_sleep_seconds": 12,
                        "drain_timeout_seconds": 25,
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    cfg = ServiceConfig(
        identity="svc-long_requests",
        workload_profile="long_requests",
        run_context=RunContext.OFFLINE,
        offline_fixture_path=str(fixture_file),
    )
    adapter = OfflineFixturePolicyAdapter(fixture_file)
    evaluator = BoundedPolicyEvaluator(cfg, adapter=adapter)

    first = await evaluator.evaluate()
    assert first.mode == ShutdownMode.PRESTOP_SLEEP
    assert first.cache_revision == "rev-1"
    assert first.run_context == "offline"

    # Flip the flag in the offline environment file — next evaluation picks up rev-2 immediately!
    fixture_file.write_text(
        json.dumps(
            {
                "cache_revision": "rev-2",
                "segments": {
                    "long_requests": {
                        "shutdown_mode": "sleep_then_drain",
                        "prestop_sleep_seconds": 12,
                        "drain_timeout_seconds": 25,
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    second = await evaluator.evaluate()
    assert second.mode == ShutdownMode.SLEEP_THEN_DRAIN
    assert second.cache_revision == "rev-2"


@pytest.mark.asyncio
async def test_deepak_pr6_policy_adapter_bridge_and_bounded_close() -> None:
    """C02 / PR #6 integration: wraps `PolicyAdapter.evaluate(identity, traits)` and calls `close()` off event loop."""

    class MockDeepakPR6Decision:
        def to_dict(self) -> dict[str, object]:
            return {
                "identity": "sim-short_api-pr6",
                "mode": "sleep_then_drain",
                "sleep_seconds": 12.0,
                "drain_seconds": 25.0,
                "source": "local",
                "environment_revision": "2026-11-26T06:50:00+00:00",
                "variant": "sleep_then_drain",
                "experiment_id": 42,
                "exposure": "queued",
                "fallback_reason": None,
                "warnings": ["sleep_clamped"],
                "evaluated_at": "2026-11-26T06:52:00+00:00",
            }

    class MockDeepakPR6Adapter:
        def __init__(self) -> None:
            self.evaluated_with: list[tuple[str, dict[str, str]]] = []
            self.closed_timeouts: list[float] = []

        def evaluate(self, identity: str, traits: dict[str, str]) -> MockDeepakPR6Decision:
            self.evaluated_with.append((identity, dict(traits)))
            return MockDeepakPR6Decision()

        def close(self, timeout_seconds: float = 2.0) -> None:
            self.closed_timeouts.append(timeout_seconds)

    c_adapter = MockDeepakPR6Adapter()
    cfg = ServiceConfig(
        identity="sim-short_api-pr6",
        workload_profile="short_api",
        run_context=RunContext.LAB,
    )
    evaluator = BoundedPolicyEvaluator(cfg, adapter=c_adapter)
    decision = await evaluator.evaluate()

    assert decision.mode == ShutdownMode.SLEEP_THEN_DRAIN
    assert decision.prestop_sleep_seconds == 12.0
    assert decision.drain_timeout_seconds == 25.0
    assert decision.evaluation_source == "local"
    assert decision.cache_revision == "2026-11-26T06:50:00+00:00"
    assert decision.exposure_status == "queued"
    assert decision.variant == "sleep_then_drain"
    assert decision.experiment_id == 42
    assert decision.clamped is True
    assert c_adapter.evaluated_with == [
        ("sim-short_api-pr6", {"workload_profile": "short_api", "traffic": "simulated"})
    ]

    await evaluator.close(timeout_seconds=2.0)
    assert c_adapter.closed_timeouts == [2.0]



# --- Adapter loading: one real evaluation path (A09) and honest fallback reasons (A07) ---

import sys  # noqa: E402
import types  # noqa: E402

from sample_service.policy import DEV_FIXTURE_SOURCE, load_policy_adapter  # noqa: E402


def _write_dev_fixture(tmp_path: Path) -> Path:
    path = tmp_path / "dev.json"
    path.write_text(json.dumps({"defaults": {"shutdown_mode": "sleep_then_drain"}}), encoding="utf-8")
    return path


@pytest.fixture
def no_c_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate an environment where C's flagsmith_integration.adapter is not installed."""
    monkeypatch.setitem(sys.modules, "flagsmith_integration.adapter", None)


@pytest.mark.asyncio
async def test_dev_fixture_is_labelled_and_never_passes_as_sdk(tmp_path: Path, no_c_adapter: None) -> None:
    cfg = ServiceConfig(run_context=RunContext.OFFLINE, offline_fixture_path=str(_write_dev_fixture(tmp_path)))
    decision = await BoundedPolicyEvaluator(cfg, adapter=load_policy_adapter(cfg)).evaluate()
    assert decision.mode == ShutdownMode.SLEEP_THEN_DRAIN
    assert decision.evaluation_source == DEV_FIXTURE_SOURCE
    assert decision.exposure_status == "not_tracked_dev_fixture"


@pytest.mark.asyncio
async def test_dev_fixture_is_never_used_for_lab_runs(tmp_path: Path, no_c_adapter: None) -> None:
    cfg = ServiceConfig(run_context=RunContext.LAB, offline_fixture_path=str(_write_dev_fixture(tmp_path)))
    assert load_policy_adapter(cfg) is None
    decision = await BoundedPolicyEvaluator(cfg, adapter=None).evaluate()
    assert decision.mode == ShutdownMode.PRESTOP_SLEEP
    assert decision.fallback_reason == "no_policy_adapter_configured"


def test_flagsmith_offline_file_is_not_read_by_the_dev_adapter() -> None:
    """FLAGSMITH_OFFLINE_ENVIRONMENT_FILE is C's SDK input; A's dev adapter must not parse it."""
    cfg = ServiceConfig.from_env({"FLAGSMITH_OFFLINE_ENVIRONMENT_FILE": "/etc/dr-doom/offline-policy.json"})
    assert cfg.offline_fixture_path is None


@pytest.mark.asyncio
async def test_missing_sdk_dependency_is_named_in_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """C's module present but the flagsmith SDK missing must not look like 'nothing configured'."""
    fake_pkg = types.ModuleType("flagsmith_integration")
    fake_pkg.__path__ = []  # mark as a package
    monkeypatch.setitem(sys.modules, "flagsmith_integration", fake_pkg)
    monkeypatch.delitem(sys.modules, "flagsmith_integration.adapter", raising=False)

    real_import = __import__("importlib").import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "flagsmith_integration.adapter":
            raise ModuleNotFoundError("No module named 'flagsmith'", name="flagsmith")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("sample_service.policy.importlib.import_module", fake_import)
    cfg = ServiceConfig(run_context=RunContext.LAB)
    decision = await BoundedPolicyEvaluator(cfg, adapter=load_policy_adapter(cfg)).evaluate()
    assert decision.mode == ShutdownMode.PRESTOP_SLEEP
    assert decision.evaluation_source == "fallback_unavailable_data"
    assert decision.fallback_reason == "c_adapter_dependency_missing:flagsmith"
