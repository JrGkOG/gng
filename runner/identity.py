"""Build lab identities without choosing an experiment treatment."""

import re
from dataclasses import dataclass

from runner.profiles import TrafficProfile


@dataclass(frozen=True)
class LabIdentity:
    identifier: str
    profile: TrafficProfile

    @property
    def traits(self) -> dict[str, str]:
        return {"workload_profile": self.profile.value, "traffic": "simulated"}


def lab_identity(profile: TrafficProfile, run_id: str) -> LabIdentity:
    """Return the identity B supplies to C's experiment adapter for one run."""
    if not isinstance(run_id, str) or re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", run_id) is None:
        raise ValueError("run_id must use lowercase letters and digits separated by hyphens")
    profile = TrafficProfile(profile)
    return LabIdentity(f"sim-{profile.value}-{run_id}", profile)
