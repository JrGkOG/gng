"""Direct A <-> B integration test: BoundedReducer against merged runner.replay (A14, A15, B09)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from reducer.engine import BoundedReducer
from reducer.models import ReductionLabel, StoppingReason
from runner.evidence import PodObservation, RequestObservation, RequestOutcome
from runner.rehearsal import RehearsalEvidence, RolloutEvidence
from runner.replay import ReplayRecipe, ReplayResult, load_recipe, replay
from runner.rollout import RolloutTiming
from runner.traffic import TimedObservation


def _make_evidence(recipe: ReplayRecipe, *, with_rollout: bool, fail_on_rollout: bool) -> RehearsalEvidence:
    rows: list[TimedObservation] = []
    exit_ms = recipe.plan.rollout_offset_ms + recipe.prestop_sleep_seconds * 1000
    for req in recipe.plan.requests:
        sent = req.offered_offset_ms
        finished = sent + req.duration_ms
        should_fail = with_rollout and fail_on_rollout and (sent <= exit_ms < finished)
        if should_fail:
            obs = RequestObservation(
                request_id=req.request_id,
                outcome=RequestOutcome.FAILED,
                http_status=None,
                error_kind="connection_reset",
                sent_offset_ms=sent,
                finished_offset_ms=exit_ms,
            )
            rows.append(TimedObservation(result=obs, sent_offset_ms=sent, finished_offset_ms=exit_ms))
        else:
            obs = RequestObservation(
                request_id=req.request_id,
                outcome=RequestOutcome.COMPLETED,
                http_status=200,
                error_kind=None,
                sent_offset_ms=sent,
                finished_offset_ms=finished,
            )
            rows.append(TimedObservation(result=obs, sent_offset_ms=sent, finished_offset_ms=finished))

    rollout_ev = (
        RolloutEvidence(
            events=(
                PodObservation(
                    pod_uid="old-pod-1",
                    kind="shutdown_mode_applied",
                    offset_ms=recipe.plan.rollout_offset_ms + 50,
                    applied_mode=recipe.shutdown_mode,
                ),
            ),
            timing=RolloutTiming(
                patch_ack_offset_ms=recipe.plan.rollout_offset_ms,
                deployment_complete_offset_ms=recipe.plan.rollout_offset_ms + 1500,
                guardrail_complete_offset_ms=recipe.plan.rollout_offset_ms + 12500,
            ),
        )
        if with_rollout
        else None
    )
    return RehearsalEvidence(requests=tuple(rows), rollout=rollout_ev)


@pytest.mark.asyncio
async def test_bounded_reducer_integrates_directly_with_runner_replay() -> None:
    """Every generated candidate and the exported YAML must pass B's real runner.replay.load_recipe()."""
    fixture_path = Path(__file__).resolve().parents[2] / "reducer" / "fixtures" / "failing-recipe.example.json"
    recipe_doc: dict[str, Any] = json.loads(fixture_path.read_text(encoding="utf-8"))

    # Verify original fixture parses with B's real validator.
    load_recipe(recipe_doc)

    loaded_recipes: list[ReplayRecipe] = []

    async def b_replay_call(candidate_dict: dict[str, Any], namespace: str) -> ReplayResult:
        # Must NEVER fail B's strict load_recipe validator!
        parsed = load_recipe(candidate_dict)
        loaded_recipes.append(parsed)

        async def run_phase(rec: ReplayRecipe, with_rollout: bool) -> RehearsalEvidence:
            return _make_evidence(rec, with_rollout=with_rollout, fail_on_rollout=True)

        return await replay(parsed, run_phase)

    reducer = BoundedReducer(b_replay_call, run_nonce="bcompat")
    report = await reducer.reduce(recipe_doc)

    assert len(loaded_recipes) > 1
    assert report.reduced is True
    assert report.label == ReductionLabel.REDUCED_WITHIN_BUDGET
    assert report.candidates_evaluated <= 5
    assert report.candidate_replays_used <= 15

    # Exported YAML must reload cleanly through B's runner.replay.load_recipe().
    exported_doc = yaml.safe_load(report.render_recipe_yaml())
    reloaded = load_recipe(exported_doc)
    assert len(reloaded.plan.requests) == len(report.exported_recipe["requests"])
    assert len(reloaded.plan.requests) < len(recipe_doc["requests"])


@pytest.mark.asyncio
async def test_bounded_reducer_stops_on_runner_replay_baseline_invalid() -> None:
    """When B's replay() returns INCONCLUSIVE('baseline_invalid'), reducer stops with BASELINE_INCONCLUSIVE."""
    fixture_path = Path(__file__).resolve().parents[2] / "reducer" / "fixtures" / "failing-recipe.example.json"
    recipe_doc: dict[str, Any] = json.loads(fixture_path.read_text(encoding="utf-8"))

    async def dirty_baseline_replay(candidate_dict: dict[str, Any], namespace: str) -> ReplayResult:
        parsed = load_recipe(candidate_dict)

        async def run_phase(rec: ReplayRecipe, with_rollout: bool) -> RehearsalEvidence:
            first = rec.plan.requests[0]
            bad_obs = RequestObservation(
                request_id=first.request_id,
                outcome=RequestOutcome.FAILED,
                http_status=500,
                error_kind="server_error",
                sent_offset_ms=first.offered_offset_ms,
                finished_offset_ms=first.offered_offset_ms + 10,
            )
            bad_row = TimedObservation(
                result=bad_obs,
                sent_offset_ms=first.offered_offset_ms,
                finished_offset_ms=first.offered_offset_ms + 10,
            )
            return RehearsalEvidence(requests=(bad_row,), rollout=None)

        return await replay(parsed, run_phase)

    report = await BoundedReducer(dirty_baseline_replay).reduce(recipe_doc)
    assert report.reduced is False
    assert report.label == ReductionLabel.NOT_REDUCED
    assert report.stopping_reason == StoppingReason.BASELINE_INCONCLUSIVE
    assert report.candidates_evaluated == 0
