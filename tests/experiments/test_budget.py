import pytest

from experiments.budget import (
    BudgetRules, BudgetRun, MODE, PILOT_SEEDS, SEEDS, analyse, applied_budgets, budget_exclusion,
    check_budget_environment, newcombe_difference, remaining_at_drain_start, scored_seeds, wilson,
    workload_exercises_budgets,
)
from runner.workload import PlannedRequest, WorkloadPlan
from experiments.compare_protocol import frozen_profile, PROTOCOL_V1
from runner.profiles import TrafficProfile
from runner.workload import plan_workload


def state(name, value, enabled=True, variants=(), experiment=None):
    s = {"feature": {"name": name}, "enabled": enabled, "feature_state_value": value,
         "multivariate_feature_state_values": [
             {"multivariate_feature_option": {"value": v}, "percentage_allocation": p} for v, p in variants]}
    if experiment:
        s["metadata"] = {"experiment": {"id": experiment, "in_experiment": True}}
    return s


def lab(**over):
    states = {
        "shutdown_mode": state("shutdown_mode", MODE),
        "shutdown_drain_seconds": state("shutdown_drain_seconds", 25, variants=[(10, 50)], experiment=7),
        "rehearsals_enabled": state("rehearsals_enabled", None),
    } | over
    return {"name": "lab-long", "feature_states": [s for s in states.values() if s is not None]}


def test_budget_lab_passes():
    assert check_budget_environment(lab()) == ()


@pytest.mark.parametrize("doc, needle", [
    (lab() | {"name": "lab-short"}, "budget experiment runs in 'lab-long'"),
    (lab(shutdown_mode=state("shutdown_mode", "prestop_sleep")), "held at 'drain_then_exit'"),
    (lab(shutdown_mode=state("shutdown_mode", MODE, experiment=3)), "must not vary"),
    (lab(shutdown_drain_seconds=state("shutdown_drain_seconds", 25, variants=[(10, 70)], experiment=7)), "50/50"),
    (lab(shutdown_drain_seconds=state("shutdown_drain_seconds", 25, variants=[(15, 50)], experiment=7)), "one variant 10"),
    (lab(shutdown_drain_seconds=state("shutdown_drain_seconds", 25, variants=[(10, 50)])), "active Flagsmith experiment"),
    (lab(rehearsals_enabled=None), "rehearsals_enabled is missing"),
])
def test_wrong_budget_lab_is_refused(doc, needle):
    assert any(needle in p for p in check_budget_environment(doc))


def plan_with(*requests, drain_at=10_000):
    rows = tuple(PlannedRequest(f"request-{i:04d}", offered, duration)
                 for i, (offered, duration) in enumerate(requests))
    return WorkloadPlan(TrafficProfile.LONG_REQUESTS, 1, rows, drain_at)


def test_remaining_time_is_measured_from_drain_start():
    # Offered at 2 s, 15 s long: 7 s left at a 10 s drain start, so neither budget cuts it.
    assert remaining_at_drain_start(plan_with((2_000, 15_000))) == (7_000,)
    assert not workload_exercises_budgets(plan_with((2_000, 15_000)))


@pytest.mark.parametrize("offered, duration, exercises", [
    (9_000, 12_000, True),    # 11 s left: cut by 10 s, finishes within 25 s
    (5_000, 30_000, True),    # 25 s left exactly: still fits the 25 s budget
    (5_000, 30_001, False),   # 25.001 s left: both budgets cut it
    (9_000, 11_000, False),   # exactly 10 s left: the 10 s budget doesn't cut it
    (10_500, 20_000, False),  # not yet sent at drain start
    (1_000, 8_000, False),    # already finished
])
def test_only_in_flight_requests_with_more_than_10_and_at_most_25_seconds_left_count(offered, duration, exercises):
    assert workload_exercises_budgets(plan_with((offered, duration))) is exercises


def test_scored_seeds_are_chosen_from_the_plan_and_cover_two_floors():
    seeds = scored_seeds()
    assert seeds == tuple(sorted(seeds)) and set(seeds) <= set(SEEDS)
    assert len(seeds) >= 2 * 50
    assert all(workload_exercises_budgets(plan_workload(
        TrafficProfile.LONG_REQUESTS, seed=s, request_count=20, request_interval_ms=1000,
        rollout_window_ms=(1750, 2250))) for s in seeds[:20])


def test_seeds_never_overlap_c06_or_pilots():
    used = set(frozen_profile(PROTOCOL_V1, TrafficProfile.SHORT_API).seeds) | set(
        frozen_profile(PROTOCOL_V1, TrafficProfile.LONG_REQUESTS).seeds) | set(range(43, 47))
    assert not (set(SEEDS) | set(PILOT_SEEDS)) & used
    assert not set(SEEDS) & set(PILOT_SEEDS)


def row(uid, budget, mode=MODE, fallback=None):
    return {"event": "shutdown_mode_applied", "pod_uid": uid, "applied_mode": mode,
            "drain_timeout_seconds": budget, "fallback_reason": fallback}


@pytest.mark.parametrize("rows, assigned, expected", [
    ([row("old", 10)], 10, None),
    ([row("old", 25)], 25, None),
    ([row("old", 25)], 10, "budget_mismatch"),
    ([row("old", 10, mode="prestop_sleep")], 10, "mode_mismatch"),
    ([row("old", 10, fallback="local_environment_stale")], 10, "applied_policy_fallback"),
    ([], 10, "budget_evidence_missing"),
    ([row("other", 10)], 10, "budget_evidence_missing"),
    ([row("old", 10)], 15, "unknown_budget"),
])
def test_assigned_budget_must_match_the_budget_each_pod_applied(rows, assigned, expected):
    assert budget_exclusion(assigned, applied_budgets(rows, frozenset({"old"}))) == expected


def runs(budget, reliable, unreliable, excluded=0, handoff=None):
    handoff = handoff if handoff is not None else (20_000 if budget == 25 else 12_000)
    return ([BudgetRun(f"{budget}-r{i}", budget, None, True, handoff) for i in range(reliable)]
            + [BudgetRun(f"{budget}-u{i}", budget, None, False, handoff) for i in range(unreliable)]
            + [BudgetRun(f"{budget}-x{i}", budget, "budget_mismatch", True, handoff) for i in range(excluded)])


RULES = BudgetRules(max_reliability_loss=0.05, min_handoff_improvement_ms=5_000, floor_per_arm=50,
                    stop_at_utc="2026-11-30T09:00Z")


def test_without_recorded_rules_nothing_is_promoted():
    result = analyse(runs(25, 60, 0) + runs(10, 60, 0), None)
    assert (result["verdict"], result["reason"]) == ("inconclusive", "rules_not_recorded")


def test_below_floor_is_inconclusive_and_exclusions_do_not_count():
    result = analyse(runs(25, 60, 0) + runs(10, 40, 0, excluded=20), RULES)
    assert result["arms"]["10s"]["valid"] == 40
    assert result["exclusions"] == {"budget_mismatch": 20}
    assert (result["verdict"], result["reason"]) == ("inconclusive", "below_floor")


def test_handoff_times_are_reported_per_arm():
    result = analyse(runs(25, 60, 0) + runs(10, 60, 0, handoff=9_000), RULES)
    assert result["arms"]["10s"]["median_handoff_ms"] == 9_000
    assert result["arms"]["25s"]["median_handoff_ms"] == 20_000
    assert result["handoff_improvement_ms"] == 11_000


def test_a_slower_treatment_is_never_promoted():
    # Karthik's case: 120/120 reliable per arm, but 10 s hands off slower (20 s vs 12 s).
    result = analyse(runs(25, 120, 0, handoff=12_000) + runs(10, 120, 0, handoff=20_000), RULES)
    assert result["handoff_improvement_ms"] == -8_000
    assert (result["verdict"], result["reason"]) == ("keep_25s", "handoff_not_improved")


def test_an_improvement_below_the_registered_amount_keeps_25_seconds():
    result = analyse(runs(25, 120, 0, handoff=20_000) + runs(10, 120, 0, handoff=16_000), RULES)
    assert (result["verdict"], result["reason"]) == ("keep_25s", "handoff_not_improved")


def test_missing_handoff_data_is_inconclusive():
    missing = [BudgetRun(f"10-m{i}", 10, None, True, None) for i in range(5)]
    result = analyse(runs(25, 120, 0) + runs(10, 120, 0) + missing, RULES)
    assert result["arms"]["10s"]["handoff_samples"] == 120 and result["arms"]["10s"]["valid"] == 125
    assert (result["verdict"], result["reason"]) == ("inconclusive", "handoff_missing")


def test_a_loss_that_may_exceed_the_limit_keeps_25_seconds():
    result = analyse(runs(25, 60, 0) + runs(10, 50, 10), RULES)
    low, high = result["reliability_difference_95"]
    assert low < -0.05 < high or high < -0.05
    assert result["verdict"] == "keep_25s"


@pytest.mark.parametrize("successes", [0, 50])
def test_interval_is_not_empty_when_every_run_succeeds_or_fails(successes):
    low, high = wilson(successes, 50)
    assert 0 <= low < high <= 1
    d, (lo, hi) = newcombe_difference(successes, 50, successes, 50)
    assert d == 0 and lo < 0 < hi


def test_fifty_all_successful_runs_per_arm_cannot_rule_out_a_5_point_loss():
    result = analyse(runs(25, 50, 0) + runs(10, 50, 0), RULES)
    low, _ = result["reliability_difference_95"]
    assert low < -0.05
    assert result["verdict"] == "keep_25s"


def test_enough_all_successful_runs_can_rule_it_out():
    result = analyse(runs(25, 120, 0) + runs(10, 120, 0), RULES)
    assert result["reliability_difference_95"][0] >= -0.05
    assert (result["verdict"], result["reason"]) == ("promote_10s", "faster_within_loss_limit")


def test_native_results_stay_unverified():
    assert analyse([], None)["native"] == {"status": "unverified"}


@pytest.mark.parametrize("kwargs", [
    dict(max_reliability_loss=0, min_handoff_improvement_ms=5_000, floor_per_arm=50, stop_at_utc="x"),
    dict(max_reliability_loss=0.05, min_handoff_improvement_ms=0, floor_per_arm=50, stop_at_utc="x"),
    dict(max_reliability_loss=0.05, min_handoff_improvement_ms=5_000, floor_per_arm=0, stop_at_utc="x"),
    dict(max_reliability_loss=0.05, min_handoff_improvement_ms=5_000, floor_per_arm=50, stop_at_utc=""),
])
def test_rules_must_be_complete(kwargs):
    with pytest.raises(ValueError):
        BudgetRules(**kwargs)
