"""Data models and invariants for bounded workload reduction (A14, A15)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, is_dataclass
from enum import StrEnum
from typing import Any, Mapping

import yaml


def _jsonable(value: Any) -> Any:
    """Convert B's evidence dataclasses (enums, tuples, nested records) into plain JSON data."""
    if value is None:
        return None
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    return json.loads(json.dumps(value, default=str))


def _replay_result_to_mapping(raw: Any) -> Mapping[str, Any] | None:
    """Accept B's `runner.replay.ReplayResult` (an object, not a dict).

    B's replay call returns a frozen dataclass with `verdict`, `reason`, `baseline` and `rollout`.
    The reducer stores it as plain JSON so reports stay serialisable.
    """
    if not (hasattr(raw, "verdict") and hasattr(raw, "reason")):
        return None
    verdict = getattr(raw, "verdict")
    return {
        "verdict": getattr(verdict, "value", verdict),
        "reason": getattr(raw, "reason"),
        "baseline": _jsonable(getattr(raw, "baseline", None)),
        "rollout": _jsonable(getattr(raw, "rollout", None)),
    }


class ReplayVerdict(StrEnum):
    """Three-valued replay outcome from Person B's replay contract (B09, Page 2)."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"

    @classmethod
    def parse(cls, raw: Any) -> "ReplayVerdict":
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, str):
            raise ValueError(f"Invalid replay verdict type: {type(raw).__name__}")
        return cls(raw.strip().upper())


class ReductionStage(StrEnum):
    """Ordered simplification dimensions mandated by A14."""

    FEWER_REQUESTS = "fewer_requests"
    LOWER_CONCURRENCY = "lower_concurrency"
    NARROWER_ROLLOUT_WINDOW = "narrower_rollout_window"


class StoppingReason(StrEnum):
    """Explicit termination reasons preserved in every reduction report (A15)."""

    CANDIDATE_BUDGET_EXHAUSTED = "candidate_budget_exhausted"
    REPLAY_BUDGET_EXHAUSTED = "replay_budget_exhausted"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    NO_FURTHER_CANDIDATES = "no_further_candidates"
    BASELINE_INCONCLUSIVE = "baseline_inconclusive"
    ORIGINAL_NOT_RECONFIRMED = "original_not_reconfirmed"


class ReductionLabel(StrEnum):
    """Truthful reduction status labels — NEVER claims a global minimum (A15)."""

    REDUCED_WITHIN_BUDGET = "smallest failing case found within budget"
    NOT_REDUCED = "not reduced"


@dataclass(frozen=True)
class ReplayOutcome:
    """Normalized result from one fresh-namespace replay invocation (B -> A contract)."""

    verdict: ReplayVerdict
    reason: str
    namespace: str
    lane: str
    duration_seconds: float
    baseline: dict[str, Any] | None = None
    rollout: dict[str, Any] | None = None
    raw_evidence: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_raw(
        cls,
        raw: ReplayOutcome | Mapping[str, Any],
        *,
        namespace: str,
        lane: str,
        duration_seconds: float,
    ) -> "ReplayOutcome":
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, Mapping):
            converted = _replay_result_to_mapping(raw)
            if converted is None:
                raise TypeError(
                    "Replay callable must return a Mapping, a ReplayOutcome or an object with "
                    f"`verdict` and `reason` (B's ReplayResult), got {type(raw).__name__}"
                )
            raw = converted
        verdict = ReplayVerdict.parse(raw.get("verdict", "INCONCLUSIVE"))
        reason = str(raw.get("reason", "unspecified"))
        baseline = dict(raw["baseline"]) if isinstance(raw.get("baseline"), Mapping) else None
        rollout = dict(raw["rollout"]) if isinstance(raw.get("rollout"), Mapping) else None
        evidence = {
            k: v
            for k, v in raw.items()
            if k not in {"verdict", "reason", "baseline", "rollout"}
        }
        return cls(
            verdict=verdict,
            reason=reason,
            namespace=namespace,
            lane=lane,
            duration_seconds=round(duration_seconds, 4),
            baseline=baseline,
            rollout=rollout,
            raw_evidence=evidence,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["verdict"] = self.verdict.value
        return payload


@dataclass(frozen=True)
class CandidateAttempt:
    """Audit record of one candidate recipe and its fresh-namespace confirmation replays (A14)."""

    candidate_index: int
    stage: ReductionStage
    description: str
    candidate_recipe: dict[str, Any]
    replays: tuple[ReplayOutcome, ...]
    fail_count: int
    pass_count: int
    inconclusive_count: int
    accepted: bool
    truncated_by_budget_or_deadline: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_index": self.candidate_index,
            "stage": self.stage.value,
            "description": self.description,
            "request_count": len(self.candidate_recipe.get("requests", [])),
            "concurrency": self.candidate_recipe.get("client_settings", {}).get("concurrency"),
            "rollout_offset_ms": self.candidate_recipe.get("rollout_offset_ms"),
            "fail_count": self.fail_count,
            "pass_count": self.pass_count,
            "inconclusive_count": self.inconclusive_count,
            "accepted": self.accepted,
            "truncated_by_budget_or_deadline": self.truncated_by_budget_or_deadline,
            "replays": [r.to_dict() for r in self.replays],
            "candidate_recipe": self.candidate_recipe,
        }


@dataclass(frozen=True)
class ReductionReport:
    """Complete bounded search outcome and exported recipe provenance (A14, A15)."""

    schema_version: int
    reduced: bool
    label: ReductionLabel
    is_global_minimum: bool
    stopping_reason: StoppingReason
    elapsed_seconds: float
    deadline_seconds: float
    max_candidates: int
    max_candidate_replays: int
    candidates_evaluated: int
    candidate_replays_used: int
    total_replays_including_confirmation: int
    lanes: tuple[str, ...]
    initial_confirmation: tuple[ReplayOutcome, ...]
    attempts: tuple[CandidateAttempt, ...]
    original_recipe: dict[str, Any]
    exported_recipe: dict[str, Any]

    def __post_init__(self) -> None:
        if self.is_global_minimum:
            raise ValueError("Reducer must NEVER claim a global minimum (A15).")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "reduced": self.reduced,
            "label": self.label.value,
            "is_global_minimum": False,
            "stopping_reason": self.stopping_reason.value,
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "deadline_seconds": self.deadline_seconds,
            "budget": {
                "max_candidates": self.max_candidates,
                "max_candidate_replays": self.max_candidate_replays,
                "candidates_evaluated": self.candidates_evaluated,
                "candidate_replays_used": self.candidate_replays_used,
                "total_replays_including_confirmation": self.total_replays_including_confirmation,
                "lanes": list(self.lanes),
            },
            "metrics_comparison": {
                "original_requests": len(self.original_recipe.get("requests", [])),
                "exported_requests": len(self.exported_recipe.get("requests", [])),
                "original_concurrency": self.original_recipe.get("client_settings", {}).get("concurrency"),
                "exported_concurrency": self.exported_recipe.get("client_settings", {}).get("concurrency"),
                "original_window_ms": recipe_window_span_ms(self.original_recipe),
                "exported_window_ms": recipe_window_span_ms(self.exported_recipe),
            },
            "initial_confirmation": [r.to_dict() for r in self.initial_confirmation],
            "attempts": [a.to_dict() for a in self.attempts],
            "original_recipe": self.original_recipe,
            "exported_recipe": self.exported_recipe,
        }

    def render_recipe_yaml(self) -> str:
        """Render `recipe.yaml` ready for Person C's CI export (C10, A15)."""
        return yaml.safe_dump(self.exported_recipe, sort_keys=False)


def recipe_window_span_ms(recipe: Mapping[str, Any]) -> int:
    requests = recipe.get("requests") or []
    if not requests:
        return 0
    offsets = [int(r.get("offered_offset_ms", 0)) for r in requests]
    rollout = int(recipe.get("rollout_offset_ms", 0))
    low = min([*offsets, rollout])
    high = max([*offsets, rollout])
    return max(0, high - low)
