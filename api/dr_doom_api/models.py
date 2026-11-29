"""Version 1 API payloads. Mirrors runner/fixtures/run-record.example.json (B owns the ledger)."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = 1


class Strict(BaseModel):
    # Unknown fields from newer producers are dropped (never sent to clients) and logged on load.
    model_config = ConfigDict(extra="ignore", frozen=True)


class RunState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELED = "canceled"
    ERROR = "error"


class RunSource(StrEnum):
    """Where the evidence came from. Always shown in the UI."""
    LAB = "lab"
    OFFLINE = "offline"
    DEMO = "demo"
    REPLAY = "replay"
    SYNTHETIC = "synthetic"


class ClientSettings(Strict):
    http_version: Literal["1.1"]
    concurrency: int = Field(ge=1)
    max_connections: int = Field(ge=1)
    max_keepalive_connections: int = Field(ge=0)
    timeout_ms: int = Field(ge=1)


class Assignment(Strict):
    identity: str
    assigned_mode: str


class RequestEvent(Strict):
    request_id: str
    offered_offset_ms: int = Field(ge=0)
    planned_duration_ms: int = Field(ge=0)
    sent_offset_ms: int | None = Field(default=None, ge=0)
    accepted_offset_ms: int | None = Field(default=None, ge=0)
    finished_offset_ms: int | None = Field(default=None, ge=0)
    outcome: Literal["completed", "failed", "unobserved"]
    http_status: int | None = Field(default=None, ge=100, le=599)
    error_kind: str | None = None
    pod_uid: str | None = None


class PodEvent(Strict):
    pod_uid: str
    kind: str
    offset_ms: int = Field(ge=0)
    applied_mode: str | None = None


class Rollout(Strict):
    old_pod_uids: list[str]
    planned_offset_ms: int | None = None
    patch_ack_offset_ms: int | None = None
    deployment_complete_offset_ms: int | None = None
    guardrail_complete_offset_ms: int | None = None


class RunRecord(Strict):
    schema_version: Literal[1]
    synthetic: bool
    run_id: str
    state: RunState
    profile: str
    seed: int
    client_settings: ClientSettings
    assignment: Assignment
    requests: list[RequestEvent]
    pod_events: list[PodEvent]
    rollout: Rollout | None
    errors: list[str]
    exclusions: list[str]
    artifacts: list[str]


class RunSummary(Strict):
    run_id: str
    state: RunState
    profile: str
    synthetic: bool
    assigned_mode: str
    requests_total: int
    requests_completed: int
    requests_failed: int
    requests_unobserved: int

    @classmethod
    def of(cls, run: RunRecord) -> "RunSummary":
        count = lambda o: sum(r.outcome == o for r in run.requests)  # noqa: E731
        return cls(
            run_id=run.run_id, state=run.state, profile=run.profile, synthetic=run.synthetic,
            assigned_mode=run.assignment.assigned_mode, requests_total=len(run.requests),
            requests_completed=count("completed"), requests_failed=count("failed"),
            requests_unobserved=count("unobserved"),
        )


class RunList(Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    runs: list[RunSummary]


class ExcludedRuns(Strict):
    fallback: int = Field(ge=0)
    timing_warning: int = Field(ge=0)
    mode_mismatch: int = Field(ge=0)
    evidence: int = Field(ge=0)
    delivery: int = Field(ge=0)


class NativeStatistics(Strict):
    """Flagsmith's own experiment statistics, passed through. None = Flagsmith has not reported it."""
    win_probability_vs_control: float | None = Field(default=None, ge=0, le=1)
    lift_interval: tuple[float, float] | None = None


class ArmResult(Strict):
    mode: str
    role: str  # "control" for prestop_sleep; others as C names them
    valid_runs: int = Field(ge=0)
    conversions: int = Field(ge=0)  # valid runs with zero dropped requests
    excluded: ExcludedRuns
    native: NativeStatistics
    guardrail_over_60s_rate: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _conversions_fit(self) -> "ArmResult":
        if self.conversions > self.valid_runs:
            raise ValueError("conversions cannot exceed valid_runs")
        return self


class Pairwise(Strict):
    computed: bool
    p_a_beats_b: float | None = Field(default=None, ge=0, le=1)
    label: str


class DecisionReason(StrEnum):
    NO_ARM_QUALIFIED = "no_arm_qualified"
    ONE_ARM_QUALIFIED = "one_arm_qualified"
    BOTH_QUALIFIED_PAIRWISE_WINNER = "both_qualified_pairwise_winner"
    BOTH_QUALIFIED_DEFAULT_UNRESOLVED = "both_qualified_default_unresolved"
    INSUFFICIENT_SAMPLE = "insufficient_sample"
    SRM_WARNING = "srm_warning"


NO_SELECTION = {DecisionReason.NO_ARM_QUALIFIED, DecisionReason.INSUFFICIENT_SAMPLE, DecisionReason.SRM_WARNING}


class Decision(Strict):
    selected_mode: str | None
    reason: DecisionReason
    unresolved_between_arms: bool
    label: str  # e.g. "exploratory"; shown as given

    @model_validator(mode="after")
    def _no_mode_without_qualifier(self) -> "Decision":
        if self.reason in NO_SELECTION and self.selected_mode is not None:
            raise ValueError(f"selected_mode must be null when reason is {self.reason}")
        return self


class Provenance(Strict):
    native: str
    guardrail: str


class EnvironmentResult(Strict):
    environment: str
    profile: str
    arms: list[ArmResult]  # empty until runs are scored
    srm_warning: bool
    pairwise: Pairwise
    decision: Decision
    provenance: Provenance


class Results(Strict):
    """C06 results payload, PROTOCOL.md section 7 (C/D interface v1)."""
    protocol_version: Literal["c06-v1", "c06-v1-fallback"]
    synthetic: bool
    generated_at: datetime
    environments: list[EnvironmentResult]

    @model_validator(mode="after")
    def _one_row_per_environment(self) -> "Results":
        names = [e.environment for e in self.environments]
        if len(names) != len(set(names)):
            raise ValueError("each environment may appear only once")
        return self


class ApiError(Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    error: str
    detail: str
