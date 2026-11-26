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


def test_build_reproducible_failing_recipe_passes_strict_non_synthetic_runner_validation() -> None:
    """Karthik #39: build a non-synthetic failing recipe accepted by B's real runner.replay.load_recipe."""
    from reducer.runner_bridge import build_reproducible_failing_recipe

    real_like_digest = "sha256:" + "a1b2c3d4" * 8
    recipe = build_reproducible_failing_recipe(
        image_digest=real_like_digest,
        shutdown_mode="prestop_sleep",
    )
    assert recipe["synthetic"] is False
    parsed = load_recipe(recipe)
    assert parsed.image_digest == real_like_digest
    assert parsed.shutdown_mode == "prestop_sleep"
    assert parsed.client.max_keepalive_connections == 0

    with pytest.raises(ValueError, match="real image digest"):
        build_reproducible_failing_recipe(image_digest="sha256:" + "0" * 64, synthetic=False)


@pytest.mark.asyncio
async def test_live_http_bounded_reducer_and_red_to_green_repair_with_real_b_runner() -> None:
    """Zero-mock A <-> B proof: BoundedReducer + local_http_replay_callable -> real SampleServiceController
    + real runner.traffic + real runner.sample_service + real runner.replay.replay!
    """
    from reducer.engine import verify_repair_against_winner
    from reducer.runner_bridge import build_reproducible_failing_recipe, local_http_replay_callable

    recipe = build_reproducible_failing_recipe(
        image_digest="sha256:" + "1234abcd" * 8,
        shutdown_mode="prestop_sleep",
        max_keepalive_connections=0,
    )
    replay_fn = local_http_replay_callable(time_scale=0.015)

    reducer = BoundedReducer(replay_fn, max_candidates=2, max_candidate_replays=6, run_nonce="livehttp")
    report = await reducer.reduce(recipe)

    assert report.reduced is True
    assert report.label == ReductionLabel.REDUCED_WITHIN_BUDGET
    assert len(report.exported_recipe["requests"]) < len(recipe["requests"])
    # Exported YAML loads cleanly through B's real load_recipe.
    exported_doc = yaml.safe_load(report.render_recipe_yaml())
    load_recipe(exported_doc)

    # Red-to-green repair verification against real SampleServiceController + real runner.replay!
    clean_exported = dict(report.exported_recipe)
    clean_exported.pop("reduction", None)
    repair = await verify_repair_against_winner(
        clean_exported,
        replay_fn,
        losing_mode="prestop_sleep",
        winning_mode="sleep_then_drain",
    )
    assert repair["verified_repair"] is True
    assert repair["loser_fail_count"] >= 2
    assert repair["winner_pass_count"] == 3


@pytest.mark.asyncio
async def test_reducer_namespace_accepts_reduce_names_with_uid_guarded_cleanup() -> None:
    """Kind replay uses unique `reduce-*` namespaces instead of B's `lane-1..4`-only helper."""
    from types import SimpleNamespace

    from kubernetes.client.exceptions import ApiException

    from reducer.runner_bridge import _reducer_namespace

    class FakeCore:
        def __init__(self) -> None:
            self.created: list[str] = []
            self.deleted: list[tuple[str, str | None]] = []
            self.exists = False

        def create_namespace(self, body: dict[str, Any], _request_timeout: int = 5) -> Any:
            name = body["metadata"]["name"]
            self.created.append(name)
            self.exists = True
            return SimpleNamespace(metadata=SimpleNamespace(name=name, uid="uid-reduce-1"))

        def delete_namespace(self, name: str, body: Any = None, _request_timeout: int = 5) -> None:
            uid = getattr(getattr(body, "preconditions", None), "uid", None)
            self.deleted.append((name, uid))
            self.exists = False

        def read_namespace(self, name: str, _request_timeout: int = 5) -> Any:
            if not self.exists:
                raise ApiException(status=404)
            return SimpleNamespace(metadata=SimpleNamespace(name=name, uid="uid-reduce-1"))

    core = FakeCore()
    async with _reducer_namespace(core, "reduce-1-init-01-abc123-b", cleanup_timeout_seconds=5.0) as ns:
        assert ns == "reduce-1-init-01-abc123-b"
        assert core.exists is True

    assert core.created == ["reduce-1-init-01-abc123-b"]
    assert core.deleted == [("reduce-1-init-01-abc123-b", "uid-reduce-1")]
    assert core.exists is False
