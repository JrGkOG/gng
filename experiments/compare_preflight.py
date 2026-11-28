"""Refuse a scored comparison unless the Flagsmith lab matches the frozen protocol.

Only names and values are reported, never the key.
"""

from collections.abc import Mapping
from typing import Any, Protocol

import httpx

from experiments.compare_protocol import ARMS, CONTROL, DRAIN_SECONDS, SLEEP_SECONDS, FrozenProfile

DEFAULT_API_URL = "https://edge.api.flagsmith.com/api/v1/"
FETCH_TIMEOUT_SECONDS = 20


class GateReading(Protocol):
    @property
    def enabled(self) -> bool: ...

    @property
    def reason(self) -> str | None: ...


def _states(doc: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {state["feature"]["name"]: state for state in doc.get("feature_states", [])}


def active_experiment(doc: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]:
    # In a targeted rollout the environment default may be outside the experiment.
    # The active allocation lives on the rollout segment's feature state.
    project = doc.get("project") or {}
    candidates = [_states(doc).get("shutdown_mode", {})]
    candidates.extend(_states(segment).get("shutdown_mode", {}) for segment in project.get("segments", []))
    active = []
    for state in candidates:
        metadata = state.get("metadata") or {}
        experiment = metadata.get("experiment") or {}
        experiment_id = experiment.get("id")
        if experiment.get("in_experiment") is True and type(experiment_id) is int and experiment_id > 0:
            active.append((experiment_id, state))
    if len(active) != 1:
        raise ValueError("shutdown_mode needs one unambiguous active Flagsmith experiment allocation")
    return active[0]


def _number_problem(states: Mapping[str, Mapping[str, Any]], name: str, expected: int) -> str | None:
    state = states.get(name)
    if state is None:
        return f"{name} is missing"
    if not state.get("enabled") or str(state.get("feature_state_value")) != str(expected):
        return f"{name} must be enabled with value {expected}, found {state.get('feature_state_value')!r}"
    return None


def mode_problem(state: Mapping[str, Any]) -> str | None:
    control = state.get("feature_state_value")
    values = state.get("multivariate_feature_state_values", [])
    variants = sorted(value["multivariate_feature_option"]["value"] for value in values)
    if not state.get("enabled") or control != CONTROL or variants != sorted(ARMS[1:]):
        return (f"shutdown_mode must be enabled with control {CONTROL!r} and variants {sorted(ARMS[1:])}, "
                f"found control {control!r} and variants {variants}")
    allocations = [value.get("percentage_allocation") for value in values]
    if any(type(p) not in (int, float) or not 33.32 <= p <= 33.34 for p in allocations):
        return f"shutdown_mode treatments must use equal thirds, found allocations {allocations}"
    return None


def check_environment_document(doc: Mapping[str, Any], frozen: FrozenProfile) -> tuple[str, ...]:
    """Return every mismatch with the frozen lab; empty means the environment is usable."""
    problems = []
    if doc.get("name") != frozen.environment:
        problems.append(
            f"the key belongs to environment {doc.get('name')!r}, but {frozen.profile.value} runs need "
            f"{frozen.environment!r}"
        )
    states = _states(doc)
    problems.extend(p for p in (
        None if "shutdown_mode" in states else "shutdown_mode is missing",
        _number_problem(states, "shutdown_sleep_seconds", SLEEP_SECONDS),
        _number_problem(states, "shutdown_drain_seconds", DRAIN_SECONDS),
        None if "rehearsals_enabled" in states else "rehearsals_enabled is missing",
    ) if p is not None)
    return tuple(problems)


def check_gate(gate: GateReading) -> tuple[str, ...]:
    if gate.enabled is True:
        return ()
    return (f"rehearsals_enabled is off ({gate.reason})",)


def fetch_environment_document(
    key: str, *, api_url: str = DEFAULT_API_URL, transport: httpx.BaseTransport | None = None,
) -> dict:
    if not key.startswith("ser."):
        raise ValueError("FLAGSMITH_ENVIRONMENT_KEY must be a server-side key (ser.)")
    with httpx.Client(base_url=api_url, transport=transport, timeout=FETCH_TIMEOUT_SECONDS) as client:
        try:
            response = client.get("environment-document/", headers={"X-Environment-Key": key})
        except httpx.HTTPError as error:
            raise ValueError(f"could not reach Flagsmith: {type(error).__name__}") from None
    if response.status_code != 200:
        raise ValueError(f"Flagsmith refused the environment document request (HTTP {response.status_code})")
    return response.json()
