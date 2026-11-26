"""preStop policy adapter over the pinned flagsmith==6.7.0 Python SDK.

Build one adapter at pod start (it loads and then refreshes the environment
document in the background); call ``evaluate`` from the preStop hook. It never
raises and never makes a network call on the preStop path: without usable local
data it returns the ``prestop_sleep`` control with defaults and a reason.
"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from flagsmith import Flagsmith
from flagsmith.analytics import EventProcessorConfig
from flagsmith.exceptions import FlagsmithClientError
from flagsmith.models import DefaultFlag, Flag, Flags
from flagsmith.offline_handlers import LocalFileHandler

from flagsmith_integration.policy import (
    DEFAULT_DRAIN_SECONDS,
    DEFAULT_SLEEP_SECONDS,
    DRAIN_SECONDS_FLAG,
    FALLBACK_MODE,
    MAX_DRAIN_SECONDS,
    MAX_SLEEP_SECONDS,
    SHUTDOWN_MODE_FLAG,
    SLEEP_SECONDS_FLAG,
    FlagReading,
    resolve_mode,
    resolve_seconds,
)

logger = logging.getLogger(__name__)

ENVIRONMENT_REFRESH_SECONDS = 10
EVENT_FLUSH_INTERVAL_SECONDS = 10.0
TRAIT_TYPES = (str, int, float, bool)


@dataclass(frozen=True)
class PolicyDecision:
    identity: str
    mode: str
    sleep_seconds: float
    drain_seconds: float
    source: str  # "local" | "offline" | "fallback"
    environment_revision: str | None
    variant: str | None
    experiment_id: int | None
    exposure: str  # see README "Exposure status"
    fallback_reason: str | None
    warnings: tuple[str, ...]
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "warnings": list(self.warnings)}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fallback(identity: object, reason: str) -> PolicyDecision:
    return PolicyDecision(
        identity=identity if isinstance(identity, str) else repr(identity),
        mode=FALLBACK_MODE,
        sleep_seconds=float(DEFAULT_SLEEP_SECONDS),
        drain_seconds=float(DEFAULT_DRAIN_SECONDS),
        source="fallback",
        environment_revision=None,
        variant=None,
        experiment_id=None,
        exposure="not_evaluated",
        fallback_reason=reason,
        warnings=(),
        evaluated_at=_now(),
    )


def _reading(flag: Flag | DefaultFlag) -> FlagReading:
    if not isinstance(flag, Flag):
        return FlagReading(found=False)
    return FlagReading(found=True, enabled=flag.enabled, value=flag.value)


def _exposure_status(flag: Flag | DefaultFlag, events_enabled: bool) -> str:
    """Mirror the conditions under which SDK 6.7.0 get_experiment_flag queues an exposure."""
    if not isinstance(flag, Flag):
        return "flag_missing"
    if not flag.enabled:
        return "flag_disabled"
    if not (flag.experiment and flag.experiment.in_experiment):
        return "not_in_experiment"
    if flag.variant is None:
        return "no_variant"
    return "queued" if events_enabled else "not_tracked_offline"


def _input_error(identity: object, traits: object) -> str | None:
    if not isinstance(identity, str) or not identity.strip():
        return "invalid_identity"
    if not isinstance(traits, Mapping) or not all(
        isinstance(key, str) and isinstance(value, TRAIT_TYPES) for key, value in traits.items()
    ):
        return "invalid_traits"
    return None


class PolicyAdapter:
    def __init__(
        self,
        client: Flagsmith | None,
        *,
        source: str,
        unavailable_reason: str | None = None,
        offline_revision: str | None = None,
    ) -> None:
        self._client = client
        self._source = source
        self._unavailable_reason = unavailable_reason
        self._offline_revision = offline_revision
        self._events_enabled = source == "local"

    @classmethod
    def local(
        cls,
        environment_key: str,
        *,
        api_url: str | None = None,
        events_api_url: str | None = None,
        refresh_seconds: float = ENVIRONMENT_REFRESH_SECONDS,
    ) -> PolicyAdapter:
        """Local evaluation with events on. Blocks once at startup for the first document fetch."""
        config = EventProcessorConfig(flush_interval_seconds=EVENT_FLUSH_INTERVAL_SECONDS)
        if events_api_url:
            config = EventProcessorConfig(
                events_api_url=events_api_url, flush_interval_seconds=EVENT_FLUSH_INTERVAL_SECONDS
            )
        try:
            client = Flagsmith(
                environment_key=environment_key,
                api_url=api_url,
                enable_local_evaluation=True,
                environment_refresh_interval_seconds=refresh_seconds,
                enable_events=True,
                event_processor_config=config,
            )
        except Exception as error:  # e.g. ValueError for a non-"ser." key
            logger.error("Flagsmith local evaluation init failed: %s", type(error).__name__)
            return cls(None, source="local", unavailable_reason=f"local_init_error:{type(error).__name__}")
        return cls(client, source="local")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> PolicyAdapter:
        """FLAGSMITH_OFFLINE_ENVIRONMENT_FILE wins; else FLAGSMITH_ENVIRONMENT_KEY; else fallback-only."""
        if path := environ.get("FLAGSMITH_OFFLINE_ENVIRONMENT_FILE"):
            return cls.offline(Path(path))
        if key := environ.get("FLAGSMITH_ENVIRONMENT_KEY"):
            return cls.local(
                key,
                api_url=environ.get("FLAGSMITH_API_URL"),
                events_api_url=environ.get("FLAGSMITH_EVENTS_API_URL"),
            )
        return cls(None, source="fallback", unavailable_reason="no_flagsmith_configuration")

    @classmethod
    def offline(cls, environment_file: str | os.PathLike[str]) -> PolicyAdapter:
        """Evaluate from an exported environment document; no key, no network, no events."""
        try:
            handler = LocalFileHandler(str(environment_file))
            client = Flagsmith(offline_mode=True, offline_handler=handler)
        except Exception as error:  # missing file, bad JSON or schema
            logger.error("Offline environment file unusable: %s: %s", environment_file, error)
            return cls(None, source="offline", unavailable_reason=f"offline_file_unavailable:{type(error).__name__}")
        revision = handler.get_environment().get("updated_at")
        return cls(client, source="offline", offline_revision=revision)

    def _revision(self) -> str | None:
        if self._source == "offline":
            return self._offline_revision
        # Private attribute of the pinned SDK (set by update_environment); re-check on upgrade.
        updated_at = getattr(self._client, "_environment_updated_at", None)
        return updated_at.isoformat() if updated_at else None

    def _has_local_data(self) -> bool:
        try:
            self._client.get_identity_segments("__policy_adapter_probe__")
        except FlagsmithClientError:
            return False
        return True

    def evaluate(self, identity: str, traits: Mapping[str, Any]) -> PolicyDecision:
        if error := _input_error(identity, traits):
            return _fallback(identity, error)
        if self._client is None:
            return _fallback(identity, self._unavailable_reason or "client_unavailable")
        try:
            # Without a document the SDK would silently call the remote API (10 s timeout).
            if not self._has_local_data():
                return _fallback(identity, "local_environment_unavailable")
            return self._decide(identity, dict(traits))
        except Exception as error:  # preStop must always get an answer
            logger.exception("Policy evaluation failed for %s", identity)
            return _fallback(identity, f"evaluation_error:{type(error).__name__}")

    def _decide(self, identity: str, traits: dict[str, Any]) -> PolicyDecision:
        revision = self._revision()
        flags: Flags = self._client.get_identity_flags(identity, traits)
        mode_flag = flags.get_flag(SHUTDOWN_MODE_FLAG)
        if self._events_enabled:
            # Same identity/traits; queues the $flag_exposure event when enrolled.
            mode_flag = self._client.get_experiment_flag(SHUTDOWN_MODE_FLAG, identity, traits)
        mode, fallback_reason = resolve_mode(_reading(mode_flag))
        sleep, sleep_warning = resolve_seconds(
            _reading(flags.get_flag(SLEEP_SECONDS_FLAG)),
            name="sleep", default=DEFAULT_SLEEP_SECONDS, maximum=MAX_SLEEP_SECONDS,
        )
        drain, drain_warning = resolve_seconds(
            _reading(flags.get_flag(DRAIN_SECONDS_FLAG)),
            name="drain", default=DEFAULT_DRAIN_SECONDS, maximum=MAX_DRAIN_SECONDS,
        )
        is_flag = isinstance(mode_flag, Flag)
        warnings = tuple(w for w in (sleep_warning, drain_warning) if w)
        return PolicyDecision(
            identity=identity,
            mode=mode,
            sleep_seconds=sleep,
            drain_seconds=drain,
            source="fallback" if fallback_reason else self._source,
            environment_revision=revision,
            variant=mode_flag.variant if is_flag else None,
            experiment_id=mode_flag.experiment.id if is_flag and mode_flag.experiment else None,
            exposure=_exposure_status(mode_flag, self._events_enabled),
            fallback_reason=fallback_reason,
            warnings=warnings,
            evaluated_at=_now(),
        )

    def flush_events(self) -> None:
        """Send queued exposures now; blocks until delivered, dropped or kept. Call before exit."""
        if self._client is not None and self._events_enabled:
            self._client.flush_events()

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
