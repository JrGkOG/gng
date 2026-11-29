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
ROLLOUT_WINDOW_MS = (1_750, 2_250)
CLIENT = ClientSettings(20, 20, 0, 45_000)
# Fresh identities: c06 uses 1001-1300 and 2001-2300, pilots 43-46.
SEEDS = range(3001, 3301)
PILOT_SEEDS = range(3901, 3911)
Z_95 = 1.96


@dataclass(frozen=True)
class BudgetRules:
    """Pre-registered before scoring. Changing any value needs a new protocol ID."""
    max_reliability_loss: float  # e.g. 0.05 = treatment may lose at most 5 points of reliability
    min_handoff_improvement_ms: int  # 10 s must cut the median handoff by at least this much
    floor_per_arm: int  # valid runs per arm, each with a measured handoff
    stop_at_utc: str  # stop at the floor per arm or at this time, whichever comes first

    def __post_init__(self) -> None:
        if not 0 < self.max_reliability_loss < 1:
            raise ValueError("max_reliability_loss must be between 0 and 1")
        if type(self.min_handoff_improvement_ms) is not int or self.min_handoff_improvement_ms < 1:
            raise ValueError("min_handoff_improvement_ms must be a positive number of milliseconds")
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


def remaining_at_drain_start(plan: WorkloadPlan, drain_start_ms: int | None = None) -> tuple[int, ...]:
    """Milliseconds left for each request already in flight when draining starts.

    Draining can't start before the rollout patch, so the planned rollout offset is the default (an
    earliest bound). The live kind acceptance run must confirm it against the logged SIGTERM time.
    """
    start = plan.rollout_offset_ms if drain_start_ms is None else drain_start_ms
    return tuple(
        r.offered_offset_ms + r.duration_ms - start
        for r in plan.requests
        if r.offered_offset_ms <= start < r.offered_offset_ms + r.duration_ms
    )


def workload_exercises_budgets(plan: WorkloadPlan, drain_start_ms: int | None = None) -> bool:
    """A request in flight at drain start must need more than 10 s and at most 25 s to finish,
    so the 10 s budget can cut it while the 25 s budget lets it complete."""
    return any(
        TREATMENT_SECONDS * 1000 < left <= CONTROL_SECONDS * 1000
        for left in remaining_at_drain_start(plan, drain_start_ms)
    )


def plan(seed: int) -> WorkloadPlan:
    from runner.workload import plan_workload
    return plan_workload(PROFILE, seed=seed, request_count=REQUEST_COUNT, request_interval_ms=INTERVAL_MS,
                         rollout_window_ms=ROLLOUT_WINDOW_MS)


def scored_seeds() -> tuple[int, ...]:
    """Seeds whose plan exercises the budgets, in order. Chosen from the plan alone, before any run,
    so the selection can never depend on results."""
    return tuple(seed for seed in SEEDS if workload_exercises_budgets(plan(seed)))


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


def wilson(successes: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval; stays inside [0, 1] and is not empty at 0 or n successes."""
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe_difference(s1: int, n1: int, s2: int, n2: int) -> tuple[float, tuple[float, float]]:
    """p1 - p2 with Newcombe's hybrid score interval (method 10), built from two Wilson intervals."""
    p1, p2 = s1 / n1, s2 / n2
    l1, u1 = wilson(s1, n1)
    l2, u2 = wilson(s2, n2)
    d = p1 - p2
    return d, (d - sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


def _arm(runs: list[BudgetRun]) -> dict:
    valid = [r for r in runs if r.exclusion is None]
    times = [r.handoff_ms for r in valid if r.handoff_ms is not None]
    return {
        "valid": len(valid),
        "handoff_samples": len(times),
        "reliable": sum(r.reliable for r in valid),
        "reliability": (sum(r.reliable for r in valid) / len(valid)) if valid else None,
        "median_handoff_ms": median(times) if times else None,
    }


def analyse(runs: Iterable[BudgetRun], rules: BudgetRules | None) -> dict:
    """Reliability difference (treatment minus control) with a 95% interval, and handoff times.

    Recommends the 10 s budget only when rules were recorded, both arms reached the floor with a
    measured handoff for every counted run, the whole reliability interval sits above the allowed
    loss, and the median handoff improved by at least the pre-registered amount. Otherwise it keeps
    25 s or stays inconclusive.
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
        difference, interval = newcombe_difference(
            treatment["reliable"], treatment["valid"], control["reliable"], control["valid"])

    improvement = None
    if control["median_handoff_ms"] is not None and treatment["median_handoff_ms"] is not None:
        improvement = control["median_handoff_ms"] - treatment["median_handoff_ms"]

    if rules is None:
        verdict, reason = "inconclusive", "rules_not_recorded"
    elif min(control["valid"], treatment["valid"]) < rules.floor_per_arm:
        verdict, reason = "inconclusive", "below_floor"
    elif any(arm["handoff_samples"] < arm["valid"] for arm in (control, treatment)):
        verdict, reason = "inconclusive", "handoff_missing"
    elif interval[0] < -rules.max_reliability_loss:
        verdict, reason = "keep_25s", "loss_may_exceed_limit"
    elif improvement < rules.min_handoff_improvement_ms:
        verdict, reason = "keep_25s", "handoff_not_improved"
    else:
        verdict, reason = "promote_10s", "faster_within_loss_limit"
    return {
        "protocol": PROTOCOL_BUDGET,
        "arms": {f"{s}s": arm for s, arm in arms.items()},
        "exclusions": dict(sorted(exclusions.items())),
        "reliability_difference": difference,
        "reliability_difference_95": interval,
        "handoff_improvement_ms": improvement,
        "verdict": verdict,
        "reason": reason,
        "native": {"status": "unverified"},
    }
