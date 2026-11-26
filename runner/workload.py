"""Build request schedules without a cluster or experiment assignment."""

from dataclasses import dataclass
from random import Random

from runner.profiles import TrafficProfile, sample_duration_ms


@dataclass(frozen=True)
class PlannedRequest:
    request_id: str
    offered_offset_ms: int
    duration_ms: int


@dataclass(frozen=True)
class WorkloadPlan:
    profile: TrafficProfile
    seed: int
    requests: tuple[PlannedRequest, ...]
    rollout_offset_ms: int


def plan_workload(
    profile: TrafficProfile,
    *,
    seed: int,
    request_count: int,
    request_interval_ms: int,
    rollout_window_ms: tuple[int, int],
) -> WorkloadPlan:
    """Create the same offered schedule for every arm given the same inputs."""
    earliest, latest = rollout_window_ms
    for name, value in (
        ("seed", seed),
        ("request_count", request_count),
        ("request_interval_ms", request_interval_ms),
        ("rollout start", earliest),
        ("rollout end", latest),
    ):
        if type(value) is not int:
            raise ValueError(f"{name} must be an integer")
    if not 1 <= request_count <= 10_000:
        raise ValueError("request_count must be between 1 and 10,000")
    if request_interval_ms < 0:
        raise ValueError("request_interval_ms cannot be negative")
    if not 0 < earliest <= latest:
        raise ValueError("rollout window must be ordered and start after traffic is offered")

    profile = TrafficProfile(profile)
    durations = Random(f"durations:{seed}")
    rollout_offset = Random(f"rollout:{seed}").randint(earliest, latest)
    requests = tuple(
        PlannedRequest(
            request_id=f"request-{index + 1:04d}",
            offered_offset_ms=index * request_interval_ms,
            duration_ms=sample_duration_ms(profile, durations),
        )
        for index in range(request_count)
    )
    return WorkloadPlan(profile, seed, requests, rollout_offset)
