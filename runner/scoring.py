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
HANDOFF = "handoff_within_60_seconds"
HANDOFF_LIMIT_MS = 60_000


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
    problem = _rollout_problem(evidence, assigned_mode=assigned_mode, old_pod_uids=old_pod_uids)
    if problem is not None:
        return Score(False, False, problem)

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


def _rollout_problem(
    evidence: RehearsalEvidence, *, assigned_mode: str, old_pod_uids: frozenset[str],
) -> str | None:
    """Return why the rollout evidence can't be scored, or None when it is complete and valid."""
    if assigned_mode not in SCORED_MODES:
        return "unscored_mode"
    if evidence.rollout is None or evidence.rollout.timing.guardrail_duration_ms is None:
        return "rollout_not_observed"
    if not old_pod_uids:
        return "old_pods_not_observed"

    recorded_modes: dict[str, set[str | None]] = {uid: set() for uid in old_pod_uids}
    for event in evidence.rollout.events:
        if event.pod_uid in recorded_modes and event.kind == "shutdown_mode_fallback":
            return "applied_policy_fallback"
        if event.kind == "shutdown_mode_applied" and event.pod_uid in recorded_modes:
            recorded_modes[event.pod_uid].add(event.applied_mode)
    if any(not modes or None in modes for modes in recorded_modes.values()):
        return "applied_mode_missing"
    if any(modes != {assigned_mode} for modes in recorded_modes.values()):
        return "mode_mismatch"
    if any(event.pod_uid in old_pod_uids and event.kind == "shutdown_timing_warning"
           for event in evidence.rollout.events):
        return "timing_warning"

    return None


def score_handoff(
    evidence: RehearsalEvidence, *, assigned_mode: str, old_pod_uids: frozenset[str],
) -> Score:
    """Handoff within 60 s: old pods gone and a replacement Ready within the limit after patch ack.

    Independent of request outcomes, but it needs the same complete rollout evidence: a fallback,
    a mode mismatch, a timing warning or missing evidence can never count as a successful handoff.
    """
    problem = _rollout_problem(evidence, assigned_mode=assigned_mode, old_pod_uids=old_pod_uids)
    if problem is not None:
        return Score(False, False, problem)
    duration = evidence.rollout.timing.guardrail_duration_ms
    if duration <= HANDOFF_LIMIT_MS:
        return Score(True, True, "handoff_within_limit")
    return Score(True, False, "handoff_over_limit")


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


async def deliver_handoff(
    identity: LabIdentity,
    score: Score,
    publish: Publisher,
) -> bool:
    """Publish handoff_within_60_seconds only for an eligible, successful handoff."""
    if not score.eligible or not score.converted:
        return False
    await publish(identity, HANDOFF)
    return True
