"""Adapt C's read-only Flagsmith policy methods to B's async runner."""

from collections.abc import Mapping
from typing import Protocol

from runner.identity import LabIdentity


class Decision(Protocol):
    @property
    def mode(self) -> str: ...

    @property
    def source(self) -> str: ...

    @property
    def fallback_reason(self) -> str | None: ...


class Gate(Protocol):
    @property
    def enabled(self) -> bool: ...


class Policy(Protocol):
    def lookup(self, identity: str, traits: Mapping[str, str]) -> Decision: ...
    def rehearsals_enabled(self) -> Gate: ...


class LabPolicy:
    def __init__(self, policy: Policy) -> None:
        self._policy = policy

    async def assign(self, identity: LabIdentity) -> str:
        decision = self._policy.lookup(identity.identifier, identity.traits)
        if decision.source != "local" or decision.fallback_reason is not None:
            raise ValueError("scored assignment requires a live local policy decision")
        return decision.mode

    async def enabled(self) -> bool:
        return self._policy.rehearsals_enabled().enabled is True
