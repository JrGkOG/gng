"""Eligibility and conversion handoff for one scored rehearsal."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from runner.evidence import RequestOutcome, reconcile_requests
from runner.identity import LabIdentity
from runner.rehearsal import RehearsalEvidence
from runner.workload import WorkloadPlan


SCORED_MODES = frozenset({"prestop_sleep", "sleep_then_drain", "drain_then_exit"})
CONVERSION = "zero_dropped_requests"


@dataclass(frozen=True)
class Score:
    eligible: bool
    converted: bool
    reason: str


def score_rehearsal(
    plan: WorkloadPlan,
    evidence: RehearsalEvidence,
    *,
    assigned_mode: str,
    old_pod_uids: frozenset[str],
    server_completed_ids: frozenset[str],
) -> Score:
    """Compare assigned and applied modes and require reconciled evidence."""
    if assigned_mode not in SCORED_MODES:
        return Score(False, False, "unscored_mode")
    if evidence.rollout is None or evidence.rollout.timing.guardrail_duration_ms is None:
        return Score(False, False, "rollout_not_observed")
    if not old_pod_uids:
        return Score(False, False, "old_pods_not_observed")

    recorded_modes: dict[str, set[str | None]] = {uid: set() for uid in old_pod_uids}
    for event in evidence.rollout.events:
        if event.pod_uid in recorded_modes and event.kind == "shutdown_mode_fallback":
            return Score(False, False, "applied_policy_fallback")
        if event.kind == "shutdown_mode_applied" and event.pod_uid in recorded_modes:
            recorded_modes[event.pod_uid].add(event.applied_mode)
    if any(not modes or None in modes for modes in recorded_modes.values()):
        return Score(False, False, "applied_mode_missing")
    if any(modes != {assigned_mode} for modes in recorded_modes.values()):
        return Score(False, False, "mode_mismatch")
    if any(event.pod_uid in old_pod_uids and event.kind == "shutdown_timing_warning"
           for event in evidence.rollout.events):
        return Score(False, False, "timing_warning")

    expected = tuple(row.request_id for row in plan.requests)
    if not expected:
        return Score(False, False, "no_traffic")
    try:
        outcomes = reconcile_requests(expected, (row.result for row in evidence.requests))
    except ValueError:
        return Score(False, False, "conflicting_request_evidence")
    if any(row.outcome is RequestOutcome.UNOBSERVED for row in outcomes):
        return Score(False, False, "missing_request_observations")
    if any(row.outcome is RequestOutcome.FAILED for row in outcomes):
        return Score(True, False, "request_failed")
    if not set(expected) <= server_completed_ids:
        return Score(False, False, "server_completion_missing")
    return Score(True, True, "all_requests_completed")


class PublisherDisposition(Protocol):
    @property
    def event_id(self) -> str: ...

    @property
    def status(self) -> str: ...

    @property
    def attempts(self) -> int: ...

    @property
    def last_error(self) -> str | None: ...


Publisher = Callable[[LabIdentity, str], Awaitable[PublisherDisposition | None]]


async def deliver_conversion(
    identity: LabIdentity,
    score: Score,
    publish: Publisher,
) -> bool:
    """Return whether the publisher was called. Its receipt determines delivery."""
    if not score.eligible or not score.converted:
        return False
    await publish(identity, CONVERSION)
    return True
