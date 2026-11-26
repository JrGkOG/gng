"""preStop policy adapter over the pinned flagsmith==6.7.0 Python SDK.

Build one adapter at pod start (it loads and then refreshes the environment
document in the background); call ``evaluate`` from the preStop hook. ``evaluate``
never raises and never makes a network call: without usable local data it returns
the ``prestop_sleep`` control with defaults and a reason. Every decision is logged.
Call ``close`` (bounded) before the process exits to send queued exposures.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from flagsmith import Flagsmith
from flagsmith.analytics import EventProcessorConfig
from flagsmith.exceptions import FlagsmithClientError, FlagsmithFeatureDoesNotExistError
from flagsmith.mappers import map_environment_document_to_environment_updated_at
from flagsmith.models import Flag, Flags
from flagsmith.offline_handlers import LocalFileHandler

from flagsmith_integration.policy import (
    DEFAULT_DRAIN_SECONDS,
    DEFAULT_SLEEP_SECONDS,
    DRAIN_SECONDS_FLAG,
    FALLBACK_MODE,
    MAX_DRAIN_SECONDS,
    MAX_SLEEP_SECONDS,
    REHEARSALS_FLAG,
    SHUTDOWN_MODE_FLAG,
    SLEEP_SECONDS_FLAG,
    FlagReading,
    resolve_mode,
    resolve_seconds,
)

logger = logging.getLogger(__name__)

ENVIRONMENT_REFRESH_SECONDS = 10
# The live rehearsal gate closes when the last successful document fetch is older than this.
GATE_MAX_DOCUMENT_AGE_SECONDS = 3 * ENVIRONMENT_REFRESH_SECONDS
EVENT_FLUSH_INTERVAL_SECONDS = 10.0
EVENTS_CLOSE_TIMEOUT_SECONDS = 2.0  # plan: remote calls on the shutdown path are bounded to 2 s
TRAIT_TYPES = (str, int, float, bool)
LOG_PREFIX = "policy_decision "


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
    exposure: str  # see README "Decision fields"
    fallback_reason: str | None
    warnings: tuple[str, ...]
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "warnings": list(self.warnings)}


@dataclass(frozen=True)
class RehearsalGate:
    enabled: bool
    source: str  # "local" | "offline" | "fallback"
    environment_revision: str | None
    reason: str | None  # None only when enabled
    checked_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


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


def _get_flag(flags: Flags, name: str) -> Flag | None:
    """SDK 6.7.0 raises for an absent feature when no default_flag_handler is set."""
    try:
        flag = flags.get_flag(name)
    except FlagsmithFeatureDoesNotExistError:
        return None
    return flag if isinstance(flag, Flag) else None


def _reading(flag: Flag | None) -> FlagReading:
    if flag is None:
        return FlagReading(found=False)
    return FlagReading(found=True, enabled=flag.enabled, value=flag.value)


def _exposure_status(flag: Flag | None, *, events_enabled: bool, mode_applied: bool) -> str:
    """SDK 6.7.0 get_experiment_flag's exposure conditions, plus: only the applied arm counts."""
    if flag is None:
        return "flag_missing"
    if not flag.enabled:
        return "flag_disabled"
    if not (flag.experiment and flag.experiment.in_experiment):
        return "not_in_experiment"
    if flag.variant is None:
        return "no_variant"
    if not mode_applied:
        return "skipped_fallback"
    return "queued" if events_enabled else "not_tracked_offline"


def _input_error(identity: object, traits: object) -> str | None:
    if not isinstance(identity, str) or not identity.strip():
        return "invalid_identity"
    if not isinstance(traits, Mapping) or not all(
        isinstance(key, str) and isinstance(value, TRAIT_TYPES) for key, value in traits.items()
    ):
        return "invalid_traits"
    return None


def _document_revision(document: Mapping[str, Any]) -> str | None:
    try:
        return map_environment_document_to_environment_updated_at(dict(document)).isoformat()
    except (KeyError, TypeError, ValueError):
        return None


def _log_decision(decision: PolicyDecision) -> PolicyDecision:
    level = logging.WARNING if decision.source == "fallback" else logging.INFO
    logger.log(level, "%s%s", LOG_PREFIX, json.dumps(decision.to_dict(), sort_keys=True))
    return decision


class _FreshnessTrackingFlagsmith(Flagsmith):
    """Records when the environment document was last fetched successfully.

    SDK 6.7.0's update_environment swallows fetch errors and keeps the previous
    document, so the document's own updated_at cannot reveal an outage. A fresh
    LocalEvaluation object is created only on success, which is what we detect.
    """

    last_successful_fetch: float | None = None  # time.monotonic()

    def update_environment(self) -> None:
        before = getattr(self, "_local_evaluation", None)
        super().update_environment()
        after = getattr(self, "_local_evaluation", None)
        if after is not None and after is not before:
            self.last_successful_fetch = time.monotonic()


class PolicyAdapter:
    def __init__(
        self,
        client: Flagsmith | None,
        *,
        source: str,
        unavailable_reason: str | None = None,
        offline_revision: str | None = None,
        gate_max_document_age_seconds: float = GATE_MAX_DOCUMENT_AGE_SECONDS,
    ) -> None:
        self._client = client
        self._source = source
        self._unavailable_reason = unavailable_reason
        self._offline_revision = offline_revision
        self._events_enabled = source == "local"
        self._gate_max_document_age_seconds = gate_max_document_age_seconds

    @classmethod
    def local(
        cls,
        environment_key: str,
        *,
        api_url: str | None = None,
        events_api_url: str | None = None,
        refresh_seconds: float = ENVIRONMENT_REFRESH_SECONDS,
        gate_max_document_age_seconds: float = GATE_MAX_DOCUMENT_AGE_SECONDS,
    ) -> PolicyAdapter:
        """Local evaluation with events on. Blocks once at startup for the first document fetch."""
        if api_url and not events_api_url:
            logger.warning("api_url is overridden but events_api_url is not: exposure events go to Flagsmith cloud")
        url_option = {"events_api_url": events_api_url} if events_api_url else {}
        try:
            client = _FreshnessTrackingFlagsmith(
                environment_key=environment_key,
                api_url=api_url,
                enable_local_evaluation=True,
                environment_refresh_interval_seconds=refresh_seconds,
                enable_events=True,
                event_processor_config=EventProcessorConfig(
                    flush_interval_seconds=EVENT_FLUSH_INTERVAL_SECONDS, **url_option
                ),
            )
        except Exception as error:  # e.g. ValueError for a non-"ser." key; never log the key
            logger.error("Flagsmith local evaluation init failed: %s", type(error).__name__)
            return cls(None, source="local", unavailable_reason=f"local_init_error:{type(error).__name__}")
        return cls(client, source="local", gate_max_document_age_seconds=gate_max_document_age_seconds)

    @classmethod
    def offline(cls, environment_file: str | os.PathLike[str]) -> PolicyAdapter:
        """Evaluate from an exported environment document; no key, no network, no events."""
        try:
            handler = LocalFileHandler(str(environment_file))
            client = Flagsmith(offline_mode=True, offline_handler=handler)
        except Exception as error:  # missing file, bad JSON or schema
            logger.error("Offline environment file unusable: %s: %s", environment_file, type(error).__name__)
            return cls(None, source="offline", unavailable_reason=f"offline_file_unavailable:{type(error).__name__}")
        revision = _document_revision(handler.get_environment())
        return cls(client, source="offline", offline_revision=revision)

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

    def _revision(self) -> str | None:
        if self._source == "offline":
            return self._offline_revision
        # Private attribute of the pinned SDK (set by update_environment); re-check on upgrade.
        updated_at = getattr(self._client, "_environment_updated_at", None)
        return updated_at.isoformat() if updated_at else None

    def _is_stale(self) -> bool:
        """Live only: offline documents are fixed by design and never go stale."""
        fetched_at = getattr(self._client, "last_successful_fetch", None)
        if self._source != "local" or fetched_at is None:
            return False
        return time.monotonic() - fetched_at > self._gate_max_document_age_seconds

    def _has_local_data(self) -> bool:
        try:
            self._client.get_identity_segments("__policy_adapter_probe__")
        except FlagsmithClientError:
            return False
        return True

    def evaluate(self, identity: str, traits: Mapping[str, Any]) -> PolicyDecision:
        """preStop: decide and queue the exposure for the applied arm."""
        return _log_decision(self._evaluate(identity, traits, record_exposure=True))

    def lookup(self, identity: str, traits: Mapping[str, Any]) -> PolicyDecision:
        """Read-only: the same decision as ``evaluate`` but never queues an exposure."""
        return _log_decision(self._evaluate(identity, traits, record_exposure=False))

    def rehearsals_enabled(self) -> RehearsalGate:
        """Environment-level gate, read now from the locally refreshed document. Fails closed."""
        if self._client is None:
            return self._gate(False, "fallback", None, self._unavailable_reason or "client_unavailable")
        try:
            if not self._has_local_data():
                return self._gate(False, "fallback", None, "local_environment_unavailable")
            revision = self._revision()
            if self._is_stale():
                return self._gate(False, "fallback", revision, "local_environment_stale")
            flag = _get_flag(self._client.get_environment_flags(), REHEARSALS_FLAG)
        except Exception as error:  # the runner must always get an answer
            logger.exception("Rehearsals gate check failed")
            return self._gate(False, "fallback", None, f"evaluation_error:{type(error).__name__}")
        if flag is None:
            return self._gate(False, self._source, revision, "rehearsals_enabled_missing")
        if not flag.enabled:
            return self._gate(False, self._source, revision, "rehearsals_disabled")
        return self._gate(True, self._source, revision, None)

    @staticmethod
    def _gate(enabled: bool, source: str, revision: str | None, reason: str | None) -> RehearsalGate:
        gate = RehearsalGate(enabled, source, revision, reason, _now())
        level = logging.INFO if enabled else logging.WARNING
        logger.log(level, "rehearsal_gate %s", json.dumps(gate.to_dict(), sort_keys=True))
        return gate

    def _evaluate(
        self, identity: str, traits: Mapping[str, Any], *, record_exposure: bool
    ) -> PolicyDecision:
        if error := _input_error(identity, traits):
            return _fallback(identity, error)
        if self._client is None:
            return _fallback(identity, self._unavailable_reason or "client_unavailable")
        try:
            # Without a document the SDK would silently call the remote API (10 s timeout).
            if not self._has_local_data():
                return _fallback(identity, "local_environment_unavailable")
            return self._decide(identity, dict(traits), record_exposure=record_exposure)
        except Exception as error:  # preStop must always get an answer
            logger.exception("Policy evaluation failed for %s", identity)
            return _fallback(identity, f"evaluation_error:{type(error).__name__}")

    def _decide(self, identity: str, traits: dict[str, Any], *, record_exposure: bool) -> PolicyDecision:
        revision = self._revision()
        flags = self._client.get_identity_flags(identity, traits)  # one evaluation for all flags
        mode_flag = _get_flag(flags, SHUTDOWN_MODE_FLAG)
        mode, fallback_reason = resolve_mode(_reading(mode_flag))
        sleep, sleep_warning = resolve_seconds(
            _reading(_get_flag(flags, SLEEP_SECONDS_FLAG)),
            name="sleep", default=DEFAULT_SLEEP_SECONDS, maximum=MAX_SLEEP_SECONDS,
        )
        drain, drain_warning = resolve_seconds(
            _reading(_get_flag(flags, DRAIN_SECONDS_FLAG)),
            name="drain", default=DEFAULT_DRAIN_SECONDS, maximum=MAX_DRAIN_SECONDS,
        )
        exposure = _exposure_status(
            mode_flag, events_enabled=self._events_enabled, mode_applied=fallback_reason is None
        )
        if exposure == "queued" and not record_exposure:
            exposure = "lookup_only"
        if exposure == "queued":
            self._client.track_exposure_event(
                feature_name=SHUTDOWN_MODE_FLAG,
                identifier=identity,
                value=mode_flag.variant,
                traits=traits,
                metadata={"experiment_id": mode_flag.experiment.id},
            )
        return PolicyDecision(
            identity=identity,
            mode=mode,
            sleep_seconds=sleep,
            drain_seconds=drain,
            source="fallback" if fallback_reason else self._source,
            environment_revision=revision,
            variant=mode_flag.variant if mode_flag else None,
            experiment_id=mode_flag.experiment.id if mode_flag and mode_flag.experiment else None,
            exposure=exposure,
            fallback_reason=fallback_reason,
            warnings=tuple(w for w in (sleep_warning, drain_warning) if w),
            evaluated_at=_now(),
        )

    def close(self, timeout_seconds: float = EVENTS_CLOSE_TIMEOUT_SECONDS) -> None:
        """Stop refreshing and send queued exposures, waiting at most ``timeout_seconds``.
        Exposures not sent in time are lost (C05 reconciles). Blocking: call off the event loop."""
        if self._client is not None:
            self._client.close(timeout_seconds)
