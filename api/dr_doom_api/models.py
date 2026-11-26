"""Version 1 API payloads. Mirrors runner/fixtures/run-record.example.json (B owns the ledger)."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


class ArmResult(Strict):
    mode: str
    runs: int = Field(ge=0)
    eligible_runs: int = Field(ge=0)
    dropped_requests: int = Field(ge=0)


class Decision(StrEnum):
    WINNER = "winner"
    CONTROL = "control"
    INCONCLUSIVE = "inconclusive"
    UNAVAILABLE = "unavailable"


class ProfileResult(Strict):
    profile: str
    arms: list[ArmResult]
    native_statistics: dict | None  # C's payload, passed through as-is; None = not available
    guardrail_source: str | None
    tie_break: str | None
    decision: Decision
    decision_reason: str
    winner_mode: str | None


class Results(Strict):
    """C's decision payload. Placeholder until C publishes the real one (C->D contract)."""
    schema_version: Literal[1]
    synthetic: bool
    source: RunSource
    profiles: list[ProfileResult]
    exclusions: list[str]


class ApiError(Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    error: str
    detail: str
