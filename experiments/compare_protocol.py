"""Frozen C06 values for `doom compare` (experiments/PROTOCOL.md sections 2-3).

Nothing here may change on the basis of observed arm results. A change needs a new protocol ID.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from runner.profiles import ClientSettings, TrafficProfile
from runner.workload import WorkloadPlan, plan_workload

PROTOCOL_V1 = "c06-v1"
PROTOCOL_FALLBACK = "c06-v1-fallback"  # C13: short_api only, three arms, floor per arm
DEMO_ENVIRONMENT = "Development"
PROTOCOLS = frozenset({PROTOCOL_V1, PROTOCOL_FALLBACK})

CONTROL = "prestop_sleep"
ARMS = (CONTROL, "sleep_then_drain", "drain_then_exit")
FLOOR = 50
SLEEP_SECONDS = 12
DRAIN_SECONDS = 25
ROLLOUT_WINDOW_MS = (1_750, 2_250)
MAX_LANES = 4


@dataclass(frozen=True)
class FrozenProfile:
    profile: TrafficProfile
    environment: str
    request_count: int
    interval_ms: int
    client: ClientSettings
    seeds: range


_PROFILES = {
    TrafficProfile.SHORT_API: FrozenProfile(
        TrafficProfile.SHORT_API, "lab-short", 80, 250,
        ClientSettings(80, 80, 0, 45_000), range(1001, 1301),
    ),
    TrafficProfile.LONG_REQUESTS: FrozenProfile(
        TrafficProfile.LONG_REQUESTS, "lab-long", 20, 1_000,
        ClientSettings(20, 20, 0, 45_000), range(2001, 2301),
    ),
}


def frozen_profile(
    protocol: str, profile: TrafficProfile, *, environment: str | None = None,
) -> FrozenProfile:
    if protocol not in PROTOCOLS:
        raise ValueError(f"unknown protocol {protocol!r}; expected one of {sorted(PROTOCOLS)}")
    profile = TrafficProfile(profile)
    if protocol == PROTOCOL_FALLBACK and profile is not TrafficProfile.SHORT_API:
        raise ValueError("the c06-v1-fallback protocol runs short_api only")
    frozen = _PROFILES[profile]
    if protocol == PROTOCOL_FALLBACK and environment == DEMO_ENVIRONMENT:
        return replace(frozen, environment=DEMO_ENVIRONMENT)
    return frozen


def allocate_seeds(frozen: FrozenProfile, used: Iterable[int], count: int) -> tuple[int, ...]:
    """Take the next unused seeds in order. Seeds are never reused, even for excluded runs."""
    if count < 1:
        raise ValueError("count must be at least 1")
    taken = set(used)
    free = [seed for seed in frozen.seeds if seed not in taken]
    if len(free) < count:
        raise ValueError(
            f"only {len(free)} unused seeds remain in {frozen.seeds.start}-{frozen.seeds.stop - 1}; "
            f"{count} requested"
        )
    return tuple(free[:count])


def plan_runs(
    frozen: FrozenProfile, seeds: Sequence[int],
) -> tuple[tuple[WorkloadPlan, ClientSettings], ...]:
    return tuple(
        (
            plan_workload(
                frozen.profile, seed=seed, request_count=frozen.request_count,
                request_interval_ms=frozen.interval_ms, rollout_window_ms=ROLLOUT_WINDOW_MS,
            ),
            frozen.client,
        )
        for seed in seeds
    )
