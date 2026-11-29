"""Drain-budget experiment (#53): 25 s control vs 10 s treatment on long_requests.

A separate campaign from c06. `shutdown_mode` is held at drain_then_exit and only
`shutdown_drain_seconds` varies, 50/50 per identity. Nothing here may change on the basis of
observed results. The reliability-loss limit, floor and stopping rule are recorded in
`BudgetRules` before scoring; without them the analysis refuses to recommend a budget.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import sqrt
from statistics import median
from typing import Any

from runner.profiles import ClientSettings, TrafficProfile
from runner.workload import WorkloadPlan

PROTOCOL_BUDGET = "c07-drain-budget-v1"
MODE = "drain_then_exit"
CONTROL_SECONDS = 25
TREATMENT_SECONDS = 10
BUDGETS = (CONTROL_SECONDS, TREATMENT_SECONDS)
PROFILE = TrafficProfile.LONG_REQUESTS
ENVIRONMENT = "lab-long"
REQUEST_COUNT = 20
INTERVAL_MS = 1_000
CLIENT = ClientSettings(20, 20, 0, 45_000)
# Fresh identities: c06 uses 1001-1300 and 2001-2300, pilots 43-46.
SEEDS = range(3001, 3301)
PILOT_SEEDS = range(3901, 3911)
Z_95 = 1.96


@dataclass(frozen=True)
class BudgetRules:
    """Pre-registered before scoring. Changing any value needs a new protocol ID."""
    max_reliability_loss: float  # e.g. 0.05 = treatment may lose at most 5 points of reliability
    floor_per_arm: int
    stop_at_utc: str  # stop at the floor per arm or at this time, whichever comes first

    def __post_init__(self) -> None:
        if not 0 < self.max_reliability_loss < 1:
            raise ValueError("max_reliability_loss must be between 0 and 1")
        if self.floor_per_arm < 1:
            raise ValueError("floor_per_arm must be at least 1")
        if not self.stop_at_utc:
            raise ValueError("a stop time must be recorded before scoring")


def _states(doc: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {state["feature"]["name"]: state for state in doc.get("feature_states", [])}


def _active_experiment(state: Mapping[str, Any]) -> int | None:
    experiment = (state.get("metadata") or {}).get("experiment") or {}
    experiment_id = experiment.get("id")
    if experiment.get("in_experiment") is True and type(experiment_id) is int and experiment_id > 0:
        return experiment_id
    return None


def check_budget_environment(doc: Mapping[str, Any]) -> tuple[str, ...]:
    """Every mismatch with the frozen budget lab; empty means the environment is usable."""
    problems = []
    if doc.get("name") != ENVIRONMENT:
        problems.append(f"the key belongs to {doc.get('name')!r}, but the budget experiment runs in {ENVIRONMENT!r}")
    states = _states(doc)

    mode = states.get("shutdown_mode")
    if mode is None:
        problems.append("shutdown_mode is missing")
    else:
        if not mode.get("enabled") or mode.get("feature_state_value") != MODE:
            problems.append(f"shutdown_mode must be held at {MODE!r}, found {mode.get('feature_state_value')!r}")
        if mode.get("multivariate_feature_state_values") or _active_experiment(mode) is not None:
            problems.append("shutdown_mode must not vary during the budget experiment")

    drain = states.get("shutdown_drain_seconds")
    if drain is None:
        problems.append("shutdown_drain_seconds is missing")
    else:
        values = drain.get("multivariate_feature_state_values", [])
        variants = [str(v["multivariate_feature_option"]["value"]) for v in values]
        if not drain.get("enabled") or str(drain.get("feature_state_value")) != str(CONTROL_SECONDS) \
                or variants != [str(TREATMENT_SECONDS)]:
            problems.append(
                f"shutdown_drain_seconds must have control {CONTROL_SECONDS} and one variant {TREATMENT_SECONDS}, "
                f"found control {drain.get('feature_state_value')!r} and variants {variants}"
            )
        allocations = [v.get("percentage_allocation") for v in values]
        if len(allocations) != 1 or type(allocations[0]) not in (int, float) or not 49.99 <= allocations[0] <= 50.01:
            problems.append(f"shutdown_drain_seconds must split 50/50, found allocations {allocations}")
        if _active_experiment(drain) is None:
            problems.append("shutdown_drain_seconds needs one active Flagsmith experiment")

    if "rehearsals_enabled" not in states:
        problems.append("rehearsals_enabled is missing")
    return tuple(problems)


def workload_exercises_budgets(plan: WorkloadPlan) -> bool:
    """At least one request must outlive the short budget but fit the long one, or both arms look alike."""
    return any(TREATMENT_SECONDS * 1000 < r.duration_ms <= CONTROL_SECONDS * 1000 for r in plan.requests)


def applied_budgets(log_rows: Iterable[Mapping[str, Any]], old_pod_uids: frozenset[str]) -> dict[str, set]:
    """Drain budget each terminating pod logged on its shutdown_mode_applied line (A07)."""
    applied: dict[str, set] = {uid: set() for uid in old_pod_uids}
    for row in log_rows:
        if row.get("event") == "shutdown_mode_applied" and row.get("pod_uid") in applied:
            if row.get("fallback_reason"):
                applied[row["pod_uid"]].add("fallback")
            else:
                applied[row["pod_uid"]].add((row.get("applied_mode"), row.get("drain_timeout_seconds")))
    return applied


def budget_exclusion(assigned_seconds: int, applied: Mapping[str, set]) -> str | None:
    """Why a run can't be scored for the budget experiment, or None when it can."""
    if assigned_seconds not in BUDGETS:
        return "unknown_budget"
    if not applied:
        return "old_pods_not_observed"
    for seen in applied.values():
        if not seen:
            return "budget_evidence_missing"
        if "fallback" in seen:
            return "applied_policy_fallback"
        if any(mode != MODE for mode, _ in seen):
            return "mode_mismatch"
        if {budget for _, budget in seen} != {assigned_seconds}:
            return "budget_mismatch"
    return None


@dataclass(frozen=True)
class BudgetRun:
    identity: str
    assigned_seconds: int
    exclusion: str | None
    reliable: bool  # zero dropped requests
    handoff_ms: int | None


def _arm(runs: list[BudgetRun]) -> dict:
    valid = [r for r in runs if r.exclusion is None]
    times = [r.handoff_ms for r in valid if r.handoff_ms is not None]
    return {
        "valid": len(valid),
        "reliable": sum(r.reliable for r in valid),
        "reliability": (sum(r.reliable for r in valid) / len(valid)) if valid else None,
        "median_handoff_ms": median(times) if times else None,
    }


def analyse(runs: Iterable[BudgetRun], rules: BudgetRules | None) -> dict:
    """Reliability difference (treatment minus control) with a 95% interval, and handoff times.

    Recommends the 10 s budget only when rules were recorded, both arms reached the floor, and the
    whole interval sits above the allowed loss. Otherwise the result stays inconclusive.
    """
    runs = list(runs)
    arms = {s: _arm([r for r in runs if r.assigned_seconds == s]) for s in BUDGETS}
    exclusions: dict[str, int] = {}
    for r in runs:
        if r.exclusion is not None:
            exclusions[r.exclusion] = exclusions.get(r.exclusion, 0) + 1

    control, treatment = arms[CONTROL_SECONDS], arms[TREATMENT_SECONDS]
    difference = interval = None
    if control["valid"] and treatment["valid"]:
        p_c, p_t = control["reliability"], treatment["reliability"]
        difference = p_t - p_c
        se = sqrt(p_c * (1 - p_c) / control["valid"] + p_t * (1 - p_t) / treatment["valid"])
        interval = (difference - Z_95 * se, difference + Z_95 * se)

    if rules is None:
        verdict, reason = "inconclusive", "rules_not_recorded"
    elif min(control["valid"], treatment["valid"]) < rules.floor_per_arm:
        verdict, reason = "inconclusive", "below_floor"
    elif interval[0] >= -rules.max_reliability_loss:
        verdict, reason = "promote_10s", "loss_within_limit"
    else:
        verdict, reason = "keep_25s", "loss_may_exceed_limit"
    return {
        "protocol": PROTOCOL_BUDGET,
        "arms": {f"{s}s": arm for s, arm in arms.items()},
        "exclusions": dict(sorted(exclusions.items())),
        "reliability_difference": difference,
        "reliability_difference_95": interval,
        "verdict": verdict,
        "reason": reason,
        "native": {"status": "unverified"},
    }
