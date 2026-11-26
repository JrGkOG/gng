"""Traffic profile settings and duration sampling for local rehearsals."""

from dataclasses import dataclass
from enum import StrEnum
from math import log
from random import Random


class TrafficProfile(StrEnum):
    SHORT_API = "short_api"
    LONG_REQUESTS = "long_requests"


@dataclass(frozen=True)
class ClientSettings:
    """Explicit HTTP/1.1 settings recorded with each rehearsal."""

    concurrency: int
    max_connections: int
    max_keepalive_connections: int
    timeout_ms: int

    def __post_init__(self) -> None:
        for name in ("concurrency", "max_connections", "max_keepalive_connections", "timeout_ms"):
            if type(getattr(self, name)) is not int:
                raise ValueError(f"{name} must be an integer")
        if not 1 <= self.concurrency <= self.max_connections:
            raise ValueError("concurrency must be between 1 and max_connections")
        if not 0 <= self.max_keepalive_connections <= self.max_connections:
            raise ValueError("max_keepalive_connections must be between 0 and max_connections")
        if self.timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")


# Candidate distribution for the pilot. Freeze it before scored runs.
LONG_DURATION_LOG_MEAN = log(10_000)
LONG_DURATION_LOG_SIGMA = 0.55


def sample_duration_ms(profile: TrafficProfile, random: Random) -> int:
    """Draw a seeded duration from the selected workload profile."""
    match profile:
        case TrafficProfile.SHORT_API:
            return random.randint(50, 500)
        case TrafficProfile.LONG_REQUESTS:
            while True:
                duration = random.lognormvariate(LONG_DURATION_LOG_MEAN, LONG_DURATION_LOG_SIGMA)
                if 2_000 <= duration <= 30_000:
                    return round(duration)
        case _:
            raise ValueError(f"unknown traffic profile: {profile!r}")
