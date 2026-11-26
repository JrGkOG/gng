"""Bounded delta-style workload reducer for Dr Doom failing rollout recipes (A14, A15)."""

from reducer.candidates import generate_next_candidate
from reducer.engine import (
    DEFAULT_DEADLINE_SECONDS,
    DEFAULT_LANES,
    DEFAULT_MAX_CANDIDATE_REPLAYS,
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_MIN_FAILURES_TO_KEEP,
    DEFAULT_REPLAYS_PER_CANDIDATE,
    BoundedReducer,
    SyntheticReplayCallable,
    verify_repair_against_winner,
)
from reducer.models import (
    CandidateAttempt,
    ReductionLabel,
    ReductionReport,
    ReductionStage,
    ReplayOutcome,
    ReplayVerdict,
    StoppingReason,
)

__all__ = [
    "BoundedReducer",
    "CandidateAttempt",
    "DEFAULT_DEADLINE_SECONDS",
    "DEFAULT_LANES",
    "DEFAULT_MAX_CANDIDATES",
    "DEFAULT_MAX_CANDIDATE_REPLAYS",
    "DEFAULT_MIN_FAILURES_TO_KEEP",
    "DEFAULT_REPLAYS_PER_CANDIDATE",
    "ReductionLabel",
    "ReductionReport",
    "ReductionStage",
    "ReplayOutcome",
    "ReplayVerdict",
    "StoppingReason",
    "SyntheticReplayCallable",
    "generate_next_candidate",
    "verify_repair_against_winner",
]
