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

    @property
    def experiment_id(self) -> int | None: ...

    @property
    def exposure(self) -> str: ...


class Gate(Protocol):
    @property
    def enabled(self) -> bool: ...


class Policy(Protocol):
    def lookup(self, identity: str, traits: Mapping[str, str]) -> Decision: ...
    def rehearsals_enabled(self) -> Gate: ...


class LabPolicy:
    def __init__(
        self, policy: Policy, *, experiment_id: int | None = None, allowed_modes: tuple[str, ...] = (),
    ) -> None:
        self._policy = policy
        self._experiment_id = experiment_id
        self._allowed_modes = allowed_modes

    async def assign(self, identity: LabIdentity) -> str:
        decision = self._policy.lookup(identity.identifier, identity.traits)
        if decision.source != "local" or decision.fallback_reason is not None:
            raise ValueError("scored assignment requires a live local policy decision")
        if self._experiment_id is not None and (
            decision.experiment_id != self._experiment_id or decision.exposure != "lookup_only"
        ):
            raise ValueError("scored assignment requires enrollment in the expected experiment")
        if self._allowed_modes and decision.mode not in self._allowed_modes:
            raise ValueError("the assigned shutdown mode is outside the frozen protocol")
        return decision.mode

    async def enabled(self) -> bool:
        return self._policy.rehearsals_enabled().enabled is True
