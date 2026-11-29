"""Plan profile-balanced scored batches and report their observed progress."""

from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import ceil, isfinite
from random import Random

from runner.identity import LabIdentity
from runner.profiles import TrafficProfile
from runner.replay import ReplayResult, ReplayVerdict
from runner.scoring import SCORED_MODES, Score


def interleave_profiles(
    seeds: Mapping[TrafficProfile, Iterable[int]], *, ordering_seed: int,
) -> tuple[tuple[TrafficProfile, int], ...]:
    """Alternate profiles where possible. Flagsmith assigns arms afterwards."""
    random = Random(ordering_seed)
    profiles = sorted(seeds)
    pending = {}
    for profile in profiles:
        values = list(seeds[profile])
        random.shuffle(values)
        pending[profile] = deque(values)
    random.shuffle(profiles)
    schedule = []
    while any(pending.values()):
        for profile in profiles:
            if pending[profile]:
                schedule.append((profile, pending[profile].popleft()))
    return tuple(schedule)


@dataclass(frozen=True)
class ScoredRun:
    identity: LabIdentity
    assigned_mode: str
    score: Score
    handoff: Score | None = None


@dataclass(frozen=True)
class ArmProgress:
    assigned: int
    eligible: int
    conversions: int


@dataclass(frozen=True)
class ExperimentProgress:
    arms: dict[TrafficProfile, dict[str, ArmProgress]]
    exclusions: dict[str, int]


def summarize_progress(rows: Iterable[ScoredRun]) -> ExperimentProgress:
    counts = defaultdict(Counter)
    exclusions: Counter[str] = Counter()
    identities: dict[str, ScoredRun] = {}
    for row in rows:
        recorded = identities.get(row.identity.identifier)
        if recorded is not None:
            if recorded != row:
                raise ValueError(f"conflicting records for identity {row.identity.identifier}")
            continue
        identities[row.identity.identifier] = row
        if row.assigned_mode not in SCORED_MODES:
            exclusions["unscored_mode"] += 1
            continue
        arm = counts[row.identity.profile, row.assigned_mode]
        arm["assigned"] += 1
        if row.score.eligible:
            arm["eligible"] += 1
            arm["conversions"] += int(row.score.converted)
        else:
            exclusions[row.score.reason] += 1

    return ExperimentProgress(
        arms={
            profile: {
                mode: ArmProgress(
                    assigned=counts[profile, mode]["assigned"],
                    eligible=counts[profile, mode]["eligible"],
                    conversions=counts[profile, mode]["conversions"],
                )
                for mode in sorted(SCORED_MODES)
            }
            for profile in TrafficProfile
        },
        exclusions=dict(exclusions),
    )


def estimate_batch_seconds(
    *, completed: int, wall_seconds: float, planned: int, fixed_overhead_seconds: float = 0,
) -> int:
    """Forecast from measured wall-clock throughput, including lane contention."""
    if (completed <= 0 or planned < 0 or wall_seconds <= 0 or fixed_overhead_seconds < 0
            or not isfinite(wall_seconds) or not isfinite(fixed_overhead_seconds)):
        raise ValueError("invalid pilot measurements")
    return ceil(planned * wall_seconds / completed + fixed_overhead_seconds)


def verified_repair(
    losing: Iterable[ReplayResult], winning: Iterable[ReplayResult],
) -> bool:
    """Require two failures in three valid losing attempts and three recent wins."""
    losing_verdicts = tuple(row.verdict for row in losing)
    winning_verdicts = tuple(row.verdict for row in winning)
    return (
        len(losing_verdicts) == 3 and ReplayVerdict.INCONCLUSIVE not in losing_verdicts
        and losing_verdicts.count(ReplayVerdict.FAIL) >= 2
        and winning_verdicts[-3:] == (ReplayVerdict.PASS,) * 3
    )
