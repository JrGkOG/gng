"""Tests for Person A's bounded reducer (Tasks A14, A15 — Revision 2)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from reducer.engine import (
    BoundedReducer,
    SyntheticReplayCallable,
    verify_repair_against_winner,
)
from reducer.models import (
    ReductionLabel,
    ReductionStage,
    StoppingReason,
)


def _sample_failing_recipe() -> dict[str, Any]:
    fixture_path = Path(__file__).resolve().parents[2] / "reducer" / "fixtures" / "failing-recipe.example.json"
    return json.loads(fixture_path.read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_reducer_shrinks_in_mandated_stage_order_across_fresh_namespaces() -> None:
    """A14: Try fewer requests -> lower concurrency -> narrower rollout window; unique fresh namespace per replay."""
    recipe = _sample_failing_recipe()
    replay_fn = SyntheticReplayCallable()
    reducer = BoundedReducer(replay_fn, run_nonce="test01")

    report = await reducer.reduce(recipe)

    assert report.reduced is True
    assert report.label == ReductionLabel.REDUCED_WITHIN_BUDGET
    assert report.is_global_minimum is False
    assert report.candidates_evaluated <= 5
    assert report.candidate_replays_used <= 15

    stages = [attempt.stage for attempt in report.attempts]
    # Stage order must be monotonic: FEWER_REQUESTS (0) <= LOWER_CONCURRENCY (1) <= NARROWER_ROLLOUT_WINDOW (2)
    order_map = {
        ReductionStage.FEWER_REQUESTS: 0,
        ReductionStage.LOWER_CONCURRENCY: 1,
        ReductionStage.NARROWER_ROLLOUT_WINDOW: 2,
    }
    stage_ranks = [order_map[s] for s in stages]
    assert stage_ranks == sorted(stage_ranks)
    assert ReductionStage.FEWER_REQUESTS in stages

    # Every replay must run in a brand-new unique namespace across the 3 lanes!
    assert len(reducer.seen_namespaces) == len(set(reducer.seen_namespaces))
    assert len(report.exported_recipe["requests"]) < len(recipe["requests"])


@pytest.mark.asyncio
async def test_two_of_three_reconfirmation_rule() -> None:
    """A14: Candidate is kept ONLY if it fails in >= 2 of 3 fresh-namespace replays."""
    recipe = _sample_failing_recipe()

    # Candidate 1 gets 1 FAIL + 2 PASS (rejected); Candidate 2 gets 2 FAIL + 1 PASS (accepted!).
    scripted_verdicts = [
        "FAIL",  # initial confirmation
        "FAIL", "PASS", "PASS",  # candidate 1 -> 1/3 FAIL -> reject!
        "FAIL", "FAIL", "PASS",  # candidate 2 -> 2/3 FAIL -> accept!
        "PASS", "PASS", "PASS",  # candidate 3 -> 0/3 FAIL -> reject
        "PASS", "PASS", "PASS",  # candidate 4 -> 0/3 FAIL -> reject
        "PASS", "PASS", "PASS",  # candidate 5 -> 0/3 FAIL -> reject
    ]
    call_idx = 0

    def scripted_replay(cand: dict[str, Any], namespace: str) -> dict[str, Any]:
        nonlocal call_idx
        verdict = scripted_verdicts[min(call_idx, len(scripted_verdicts) - 1)]
        call_idx += 1
        n = len(cand["requests"])
        return {
            "verdict": verdict,
            "reason": "scripted",
            "baseline": {"expected": n, "completed": n, "failed": 0, "unobserved": 0},
            "rollout": {"expected": n, "completed": n - (1 if verdict == "FAIL" else 0), "failed": 1 if verdict == "FAIL" else 0, "unobserved": 0},
        }

    reducer = BoundedReducer(scripted_replay)
    report = await reducer.reduce(recipe)

    assert report.attempts[0].fail_count == 1
    assert report.attempts[0].accepted is False
    assert report.attempts[1].fail_count == 2
    assert report.attempts[1].accepted is True
    assert report.reduced is True
    assert report.candidates_evaluated == 5
    assert report.candidate_replays_used == 15


@pytest.mark.asyncio
async def test_fallback_exports_original_as_not_reduced_when_nothing_reconfirms() -> None:
    """A15: If no smaller candidate reconfirms, export original as 'not reduced'; never call it global minimum."""
    recipe = _sample_failing_recipe()
    calls = 0

    def only_original_fails(cand: dict[str, Any], namespace: str) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        is_original = len(cand["requests"]) == len(recipe["requests"]) and (
            cand["client_settings"]["concurrency"] == recipe["client_settings"]["concurrency"]
        ) and (cand["rollout_offset_ms"] == recipe["rollout_offset_ms"])
        verdict = "FAIL" if is_original else "PASS"
        return {"verdict": verdict, "reason": "check"}

    report = await BoundedReducer(only_original_fails).reduce(recipe)
    assert report.reduced is False
    assert report.label == ReductionLabel.NOT_REDUCED
    assert report.is_global_minimum is False
    assert report.exported_recipe["requests"] == recipe["requests"]
    assert report.exported_recipe["reduction"]["label"] == "not reduced"


@pytest.mark.asyncio
async def test_twenty_minute_whole_search_deadline_enforced() -> None:
    """A15: Enforce 20-minute (1200s) deadline across the ENTIRE search including baseline & confirmation."""
    recipe = _sample_failing_recipe()
    virtual_now = 0.0

    def fake_clock() -> float:
        return virtual_now

    def slow_replay(cand: dict[str, Any], namespace: str) -> dict[str, Any]:
        nonlocal virtual_now
        # Each replay advances virtual clock by 260s -> after initial (260s) + 1st batch of 3 (3*260=780s -> 1040s),
        # 2nd candidate crosses 1200s deadline!
        virtual_now += 260.0
        return {"verdict": "FAIL", "reason": "simulated_slow_cluster"}

    reducer = BoundedReducer(slow_replay, deadline_seconds=1200.0, clock=fake_clock)
    report = await reducer.reduce(recipe)

    assert report.stopping_reason == StoppingReason.DEADLINE_EXCEEDED
    assert report.candidates_evaluated == 2
    # Candidate 1 completed inside 1200s (1040s) so it was accepted; Candidate 2 crossed 1200s and was rejected!
    assert report.attempts[0].accepted is True
    assert report.attempts[1].accepted is False
    assert report.attempts[1].truncated_by_budget_or_deadline is True


@pytest.mark.asyncio
async def test_baseline_inconclusive_stops_immediately() -> None:
    """B09 & A15: Baseline failure without rollout yields INCONCLUSIVE and halts reduction cleanly."""
    recipe = _sample_failing_recipe()

    def dirty_baseline_replay(cand: dict[str, Any], namespace: str) -> dict[str, Any]:
        return {
            "verdict": "INCONCLUSIVE",
            "reason": "baseline_failed",
            "baseline": {"expected": 8, "completed": 6, "failed": 2, "unobserved": 0},
            "rollout": None,
        }

    report = await BoundedReducer(dirty_baseline_replay).reduce(recipe)
    assert report.reduced is False
    assert report.label == ReductionLabel.NOT_REDUCED
    assert report.stopping_reason == StoppingReason.BASELINE_INCONCLUSIVE
    assert report.candidates_evaluated == 0


@pytest.mark.asyncio
async def test_verify_repair_against_winner_red_to_green() -> None:
    """Supports B12 & C11: Reduced recipe FAILs on prestop_sleep and PASSes 3x on sleep_then_drain."""
    recipe = _sample_failing_recipe()
    replay_fn = SyntheticReplayCallable()
    report = await BoundedReducer(replay_fn).reduce(recipe)

    clean_exported = copy.deepcopy(report.exported_recipe)
    clean_exported.pop("reduction", None)

    verification = await verify_repair_against_winner(
        clean_exported,
        replay_fn,
        losing_mode="prestop_sleep",
        winning_mode="sleep_then_drain",
    )
    assert verification["verified_repair"] is True
    assert verification["loser_fail_count"] >= 2
    assert verification["winner_pass_count"] == 3


# --- Compatibility with B's real replay call (runner/replay.py on gk/4-runner-evidence) ---

from dataclasses import dataclass  # noqa: E402
from enum import StrEnum  # noqa: E402

from reducer.candidates import generate_next_candidate, runner_replay_problem  # noqa: E402
from reducer.models import ReplayVerdict  # noqa: E402


class _RunnerVerdict(StrEnum):
    """Same shape as B's `runner.replay.ReplayVerdict`."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class _RunnerEvidence:
    request_ids: tuple[str, ...]
    outcome: _RunnerVerdict


@dataclass(frozen=True)
class _RunnerReplayResult:
    """Same shape as B's `runner.replay.ReplayResult`: an object, not a dict."""

    verdict: _RunnerVerdict
    reason: str
    baseline: _RunnerEvidence | None
    rollout: _RunnerEvidence | None


@pytest.mark.asyncio
async def test_reducer_accepts_runner_replay_result_objects() -> None:
    """B's replay returns a dataclass; the reducer must read its verdict instead of marking it INCONCLUSIVE."""
    synthetic = SyntheticReplayCallable()

    def runner_shaped_replay(recipe: dict[str, Any], namespace: str) -> _RunnerReplayResult:
        raw = synthetic(recipe, namespace)
        evidence = _RunnerEvidence(tuple(r["request_id"] for r in recipe["requests"]), _RunnerVerdict(raw["verdict"]))
        return _RunnerReplayResult(_RunnerVerdict(raw["verdict"]), raw["reason"], evidence, evidence)

    report = await BoundedReducer(runner_shaped_replay, run_nonce="objres").reduce(_sample_failing_recipe())

    first = report.initial_confirmation[0]
    assert first.verdict == ReplayVerdict.FAIL
    assert not first.reason.startswith("replay_exception")
    assert first.rollout is not None and first.rollout["outcome"] == "FAIL"
    assert report.reduced is True
    json.dumps(report.to_dict())  # the report must stay JSON-serialisable


def test_candidates_never_break_runner_recipe_rules() -> None:
    """A candidate whose requests all start after the rollout would be rejected by B's load_recipe; skip it."""
    recipe = _sample_failing_recipe()
    # "early" finishes at 2000 ms, before the rollout at 3000 ms, so it ranks below the late
    # requests that start right after the rollout.
    recipe["rollout_offset_ms"] = 3000
    recipe["requests"] = [
        {"request_id": "early", "offered_offset_ms": 0, "duration_ms": 2000},
        {"request_id": "late-1", "offered_offset_ms": 3001, "duration_ms": 20000},
        {"request_id": "late-2", "offered_offset_ms": 3002, "duration_ms": 20000},
        {"request_id": "late-3", "offered_offset_ms": 3003, "duration_ms": 20000},
    ]
    assert runner_replay_problem(recipe) is None

    nxt = generate_next_candidate(
        recipe,
        stage_index=0,
        tried_request_counts={4},
        tried_concurrencies={8},
        tried_window_spans=set(),
    )
    assert nxt is not None
    _, stage, candidate, _ = nxt
    # Both "fewer requests" proposals keep only the late requests, so that stage is skipped.
    assert stage == ReductionStage.LOWER_CONCURRENCY
    assert runner_replay_problem(candidate) is None


@pytest.mark.asyncio
async def test_every_replayed_candidate_is_loadable_by_runner() -> None:
    original = _sample_failing_recipe()
    replay_fn = SyntheticReplayCallable()
    await BoundedReducer(replay_fn, run_nonce="loadable").reduce(original)
    assert replay_fn.calls
    frozen_pool = {k: original["client_settings"][k] for k in ("max_connections", "max_keepalive_connections")}
    for recipe, _namespace in replay_fn.calls:
        assert runner_replay_problem(recipe) is None
        # The keep-alive pool is the frozen client policy (C1); only concurrency may shrink.
        assert {k: recipe["client_settings"][k] for k in frozen_pool} == frozen_pool
