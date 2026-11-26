"""Bounded workload reducer engine with 20-minute whole-search deadline (A14, A15)."""

from __future__ import annotations

import asyncio
import copy
import inspect
import time
import uuid
from typing import Any, Awaitable, Callable, Mapping

from reducer.candidates import (
    generate_next_candidate,
    recipe_window_span_ms,
    validate_recipe_structure,
)
from reducer.models import (
    CandidateAttempt,
    ReductionLabel,
    ReductionReport,
    ReplayOutcome,
    ReplayVerdict,
    StoppingReason,
)

# Frozen Revision 2 search budgets (A14, A15).
DEFAULT_MAX_CANDIDATES: int = 5
DEFAULT_MAX_CANDIDATE_REPLAYS: int = 15
DEFAULT_REPLAYS_PER_CANDIDATE: int = 3
DEFAULT_MIN_FAILURES_TO_KEEP: int = 2
DEFAULT_DEADLINE_SECONDS: float = 20.0 * 60.0  # 1200 seconds = 20 minutes
DEFAULT_LANES: tuple[str, ...] = ("reduce-1", "reduce-2", "reduce-3")

ReplayCallable = Callable[
    [dict[str, Any], str],
    ReplayOutcome | Mapping[str, Any] | Awaitable[ReplayOutcome | Mapping[str, Any]],
]


class BoundedReducer:
    """Shrinks a failing rollout recipe within fixed candidate, replay, and wall-clock budgets."""

    def __init__(
        self,
        replay_fn: ReplayCallable,
        *,
        max_candidates: int = DEFAULT_MAX_CANDIDATES,
        max_candidate_replays: int = DEFAULT_MAX_CANDIDATE_REPLAYS,
        replays_per_candidate: int = DEFAULT_REPLAYS_PER_CANDIDATE,
        min_failures_to_keep: int = DEFAULT_MIN_FAILURES_TO_KEEP,
        deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
        lanes: tuple[str, ...] = DEFAULT_LANES,
        confirm_original_first: bool = True,
        clock: Callable[[], float] = time.monotonic,
        run_nonce: str | None = None,
    ) -> None:
        if max_candidates < 1 or max_candidates > DEFAULT_MAX_CANDIDATES:
            raise ValueError(f"max_candidates must be in 1..{DEFAULT_MAX_CANDIDATES} (A14), got {max_candidates}")
        if max_candidate_replays < 1 or max_candidate_replays > DEFAULT_MAX_CANDIDATE_REPLAYS:
            raise ValueError(
                f"max_candidate_replays must be in 1..{DEFAULT_MAX_CANDIDATE_REPLAYS} (A14), "
                f"got {max_candidate_replays}"
            )
        if replays_per_candidate != 3 or min_failures_to_keep != 2:
            raise ValueError("A14 requires the 2-of-3 fresh-namespace confirmation rule.")
        if deadline_seconds <= 0 or deadline_seconds > DEFAULT_DEADLINE_SECONDS:
            raise ValueError(
                f"deadline_seconds must be in (0, {DEFAULT_DEADLINE_SECONDS}] (A15 20-min cap), "
                f"got {deadline_seconds}"
            )
        if not lanes or len(lanes) > 3:
            raise ValueError(f"lanes must specify 1..3 lanes (A14), got {lanes!r}")

        self._replay_fn = replay_fn
        self.max_candidates = max_candidates
        self.max_candidate_replays = max_candidate_replays
        self.replays_per_candidate = replays_per_candidate
        self.min_failures_to_keep = min_failures_to_keep
        self.deadline_seconds = deadline_seconds
        self.lanes = tuple(lanes)
        self.confirm_original_first = confirm_original_first
        self._clock = clock
        self._nonce = run_nonce or uuid.uuid4().hex[:6]
        self._namespace_counter = 0
        self.seen_namespaces: list[str] = []

    def _fresh_namespace(self, lane: str, tag: str) -> str:
        self._namespace_counter += 1
        ns = f"{lane}-{tag}-{self._namespace_counter:02d}-{self._nonce}".lower()[:63].rstrip("-")
        self.seen_namespaces.append(ns)
        return ns

    async def _invoke_single_replay(
        self,
        recipe: dict[str, Any],
        *,
        lane: str,
        tag: str,
        deadline_at: float,
    ) -> ReplayOutcome | None:
        remaining = deadline_at - self._clock()
        if remaining <= 0:
            return None

        namespace = self._fresh_namespace(lane, tag)
        started = self._clock()
        recipe_copy = copy.deepcopy(recipe)

        try:
            res = self._replay_fn(recipe_copy, namespace)
            if inspect.isawaitable(res):
                raw = await asyncio.wait_for(res, timeout=remaining)
            else:
                raw = res
        except asyncio.TimeoutError:
            elapsed = max(0.0, self._clock() - started)
            return ReplayOutcome(
                verdict=ReplayVerdict.INCONCLUSIVE,
                reason="reducer_deadline_timeout",
                namespace=namespace,
                lane=lane,
                duration_seconds=round(elapsed, 4),
            )
        except Exception as exc:
            elapsed = max(0.0, self._clock() - started)
            return ReplayOutcome(
                verdict=ReplayVerdict.INCONCLUSIVE,
                reason=f"replay_exception:{type(exc).__name__}:{exc}",
                namespace=namespace,
                lane=lane,
                duration_seconds=round(elapsed, 4),
            )

        elapsed = max(0.0, self._clock() - started)
        # Check if virtual/wall clock crossed deadline during synchronous execution.
        if self._clock() > deadline_at:
            return ReplayOutcome(
                verdict=ReplayVerdict.INCONCLUSIVE,
                reason="reducer_deadline_exceeded_during_replay",
                namespace=namespace,
                lane=lane,
                duration_seconds=round(elapsed, 4),
            )
        return ReplayOutcome.from_raw(raw, namespace=namespace, lane=lane, duration_seconds=elapsed)

    async def _run_batch_across_lanes(
        self,
        recipe: dict[str, Any],
        *,
        count: int,
        tag_prefix: str,
        deadline_at: float,
    ) -> tuple[list[ReplayOutcome], bool]:
        """Execute up to `count` replays across `self.lanes` using fresh namespaces per replay."""
        outcomes: list[ReplayOutcome] = []
        deadline_hit = False

        idx = 0
        while idx < count:
            if self._clock() >= deadline_at:
                deadline_hit = True
                break

            batch_size = min(len(self.lanes), count - idx)
            tasks = [
                self._invoke_single_replay(
                    recipe,
                    lane=self.lanes[(idx + offset) % len(self.lanes)],
                    tag=f"{tag_prefix}-r{idx + offset + 1}",
                    deadline_at=deadline_at,
                )
                for offset in range(batch_size)
            ]
            results = await asyncio.gather(*tasks)
            for item in results:
                if item is None:
                    deadline_hit = True
                else:
                    outcomes.append(item)
                    if item.reason in {"reducer_deadline_timeout", "reducer_deadline_exceeded_during_replay"}:
                        deadline_hit = True
            idx += batch_size
            if deadline_hit:
                break

        return outcomes, deadline_hit

    @staticmethod
    def _stamp_exported_recipe(
        recipe: Mapping[str, Any],
        *,
        reduced: bool,
        label: ReductionLabel,
        stopping_reason: StoppingReason,
        candidates_evaluated: int,
        candidate_replays_used: int,
        elapsed_seconds: float,
    ) -> dict[str, Any]:
        stamped = copy.deepcopy(dict(recipe))
        stamped["reduction"] = {
            "reduced": reduced,
            "label": label.value,
            "is_global_minimum": False,
            "stopping_reason": stopping_reason.value,
            "candidates_evaluated": candidates_evaluated,
            "candidate_replays_used": candidate_replays_used,
            "elapsed_seconds": round(elapsed_seconds, 4),
        }
        return stamped

    async def reduce(self, failing_recipe: Mapping[str, Any]) -> ReductionReport:
        """Execute the bounded reduction search asynchronously (A14, A15)."""
        validate_recipe_structure(failing_recipe)
        original = copy.deepcopy(dict(failing_recipe))
        current_best = copy.deepcopy(original)

        search_start = self._clock()
        deadline_at = search_start + self.deadline_seconds

        initial_outcomes: list[ReplayOutcome] = []
        total_replays = 0

        # Step 0 (A15 / B09): Baseline & initial confirmation work counts inside the 20-minute deadline.
        if self.confirm_original_first:
            first_check = await self._invoke_single_replay(
                original,
                lane=self.lanes[0],
                tag="init",
                deadline_at=deadline_at,
            )
            if first_check is None or first_check.reason in {
                "reducer_deadline_timeout",
                "reducer_deadline_exceeded_during_replay",
            }:
                if first_check is not None:
                    initial_outcomes.append(first_check)
                    total_replays += 1
                return self._finalize_report(
                    original=original,
                    best=original,
                    reduced=False,
                    stopping_reason=StoppingReason.DEADLINE_EXCEEDED,
                    search_start=search_start,
                    candidates_evaluated=0,
                    candidate_replays_used=0,
                    total_replays=total_replays,
                    initial_confirmation=initial_outcomes,
                    attempts=[],
                )

            initial_outcomes.append(first_check)
            total_replays += 1

            # If B's no-rollout baseline check returned INCONCLUSIVE, stop immediately (B09, A15).
            if first_check.verdict == ReplayVerdict.INCONCLUSIVE and "baseline" in first_check.reason.lower():
                return self._finalize_report(
                    original=original,
                    best=original,
                    reduced=False,
                    stopping_reason=StoppingReason.BASELINE_INCONCLUSIVE,
                    search_start=search_start,
                    candidates_evaluated=0,
                    candidate_replays_used=0,
                    total_replays=total_replays,
                    initial_confirmation=initial_outcomes,
                    attempts=[],
                )

            if first_check.verdict != ReplayVerdict.FAIL:
                # Try up to 2 additional confirmation replays to see if original meets 2-of-3 FAIL.
                extra, hit_deadline = await self._run_batch_across_lanes(
                    original,
                    count=2,
                    tag_prefix="init",
                    deadline_at=deadline_at,
                )
                initial_outcomes.extend(extra)
                total_replays += len(extra)
                if hit_deadline:
                    return self._finalize_report(
                        original=original,
                        best=original,
                        reduced=False,
                        stopping_reason=StoppingReason.DEADLINE_EXCEEDED,
                        search_start=search_start,
                        candidates_evaluated=0,
                        candidate_replays_used=0,
                        total_replays=total_replays,
                        initial_confirmation=initial_outcomes,
                        attempts=[],
                    )
                init_fails = sum(1 for o in initial_outcomes if o.verdict == ReplayVerdict.FAIL)
                if init_fails < self.min_failures_to_keep:
                    return self._finalize_report(
                        original=original,
                        best=original,
                        reduced=False,
                        stopping_reason=StoppingReason.ORIGINAL_NOT_RECONFIRMED,
                        search_start=search_start,
                        candidates_evaluated=0,
                        candidate_replays_used=0,
                        total_replays=total_replays,
                        initial_confirmation=initial_outcomes,
                        attempts=[],
                    )

        attempts: list[CandidateAttempt] = []
        candidates_evaluated = 0
        candidate_replays_used = 0
        reduced_any = False

        stage_index = 0
        tried_req_counts: set[int] = {len(current_best["requests"])}
        tried_concurrencies: set[int] = {int(current_best["client_settings"]["concurrency"])}
        tried_spans: set[int] = {recipe_window_span_ms(current_best)}

        stopping_reason = StoppingReason.NO_FURTHER_CANDIDATES

        while True:
            if self._clock() >= deadline_at:
                stopping_reason = StoppingReason.DEADLINE_EXCEEDED
                break
            if candidates_evaluated >= self.max_candidates:
                stopping_reason = StoppingReason.CANDIDATE_BUDGET_EXHAUSTED
                break
            remaining_replay_budget = self.max_candidate_replays - candidate_replays_used
            if remaining_replay_budget < self.min_failures_to_keep:
                stopping_reason = StoppingReason.REPLAY_BUDGET_EXHAUSTED
                break

            next_cand = generate_next_candidate(
                current_best,
                stage_index=stage_index,
                tried_request_counts=tried_req_counts,
                tried_concurrencies=tried_concurrencies,
                tried_window_spans=tried_spans,
            )
            if next_cand is None:
                stopping_reason = StoppingReason.NO_FURTHER_CANDIDATES
                break

            stage_index, stage, cand_recipe, description = next_cand
            candidates_evaluated += 1
            replays_to_run = min(self.replays_per_candidate, remaining_replay_budget)

            outcomes, hit_deadline = await self._run_batch_across_lanes(
                cand_recipe,
                count=replays_to_run,
                tag_prefix=f"c{candidates_evaluated}",
                deadline_at=deadline_at,
            )
            candidate_replays_used += len(outcomes)
            total_replays += len(outcomes)

            fail_count = sum(1 for o in outcomes if o.verdict == ReplayVerdict.FAIL)
            pass_count = sum(1 for o in outcomes if o.verdict == ReplayVerdict.PASS)
            inc_count = sum(1 for o in outcomes if o.verdict == ReplayVerdict.INCONCLUSIVE)

            # A14: Keep candidate ONLY if it fails in >= 2 of 3 fresh-namespace replays (and deadline wasn't exceeded mid-replay).
            valid_fail_count = sum(
                1
                for o in outcomes
                if o.verdict == ReplayVerdict.FAIL
                and o.reason not in {"reducer_deadline_timeout", "reducer_deadline_exceeded_during_replay"}
            )
            accepted = valid_fail_count >= self.min_failures_to_keep
            truncated = hit_deadline or len(outcomes) < self.replays_per_candidate

            attempts.append(
                CandidateAttempt(
                    candidate_index=candidates_evaluated,
                    stage=stage,
                    description=description,
                    candidate_recipe=cand_recipe,
                    replays=tuple(outcomes),
                    fail_count=fail_count,
                    pass_count=pass_count,
                    inconclusive_count=inc_count,
                    accepted=accepted,
                    truncated_by_budget_or_deadline=truncated,
                )
            )

            if accepted:
                current_best = cand_recipe
                reduced_any = True
                # Reset tried sets relative to the new smaller baseline so further halving can proceed.
                tried_req_counts = {len(current_best["requests"])}
                tried_concurrencies = {int(current_best["client_settings"]["concurrency"])}
                tried_spans = {recipe_window_span_ms(current_best)}

            if hit_deadline or self._clock() >= deadline_at:
                stopping_reason = StoppingReason.DEADLINE_EXCEEDED
                break

            if candidate_replays_used >= self.max_candidate_replays:
                stopping_reason = StoppingReason.REPLAY_BUDGET_EXHAUSTED
                break
            if candidates_evaluated >= self.max_candidates:
                stopping_reason = StoppingReason.CANDIDATE_BUDGET_EXHAUSTED
                break

        return self._finalize_report(
            original=original,
            best=current_best if reduced_any else original,
            reduced=reduced_any,
            stopping_reason=stopping_reason,
            search_start=search_start,
            candidates_evaluated=candidates_evaluated,
            candidate_replays_used=candidate_replays_used,
            total_replays=total_replays,
            initial_confirmation=initial_outcomes,
            attempts=attempts,
        )

    def reduce_sync(self, failing_recipe: Mapping[str, Any]) -> ReductionReport:
        """Synchronous wrapper around `reduce()` for CLI scripts and non-async callers."""
        return asyncio.run(self.reduce(failing_recipe))

    def _finalize_report(
        self,
        *,
        original: dict[str, Any],
        best: dict[str, Any],
        reduced: bool,
        stopping_reason: StoppingReason,
        search_start: float,
        candidates_evaluated: int,
        candidate_replays_used: int,
        total_replays: int,
        initial_confirmation: list[ReplayOutcome],
        attempts: list[CandidateAttempt],
    ) -> ReductionReport:
        elapsed = max(0.0, self._clock() - search_start)
        label = ReductionLabel.REDUCED_WITHIN_BUDGET if reduced else ReductionLabel.NOT_REDUCED
        exported = self._stamp_exported_recipe(
            best,
            reduced=reduced,
            label=label,
            stopping_reason=stopping_reason,
            candidates_evaluated=candidates_evaluated,
            candidate_replays_used=candidate_replays_used,
            elapsed_seconds=elapsed,
        )
        return ReductionReport(
            schema_version=1,
            reduced=reduced,
            label=label,
            is_global_minimum=False,
            stopping_reason=stopping_reason,
            elapsed_seconds=elapsed,
            deadline_seconds=self.deadline_seconds,
            max_candidates=self.max_candidates,
            max_candidate_replays=self.max_candidate_replays,
            candidates_evaluated=candidates_evaluated,
            candidate_replays_used=candidate_replays_used,
            total_replays_including_confirmation=total_replays,
            lanes=self.lanes,
            initial_confirmation=tuple(initial_confirmation),
            attempts=tuple(attempts),
            original_recipe=original,
            exported_recipe=exported,
        )


async def verify_repair_against_winner(
    recipe: Mapping[str, Any],
    replay_fn: ReplayCallable,
    *,
    losing_mode: str,
    winning_mode: str,
    lanes: tuple[str, ...] = DEFAULT_LANES,
) -> dict[str, Any]:
    """Verify red-to-green regression recipe behavior (supports B12 / C11):
    - Losing mode must FAIL in >= 2 of 3 fresh-namespace replays.
    - Winning mode must PASS in 3 of 3 consecutive valid fresh-namespace replays.
    """
    validate_recipe_structure(recipe)
    reducer = BoundedReducer(replay_fn, lanes=lanes, confirm_original_first=False)
    deadline_at = time.monotonic() + DEFAULT_DEADLINE_SECONDS

    loser_recipe = copy.deepcopy(dict(recipe))
    loser_recipe["shutdown_mode"] = losing_mode
    loser_outcomes, _ = await reducer._run_batch_across_lanes(
        loser_recipe, count=3, tag_prefix="verify-loser", deadline_at=deadline_at
    )

    winner_recipe = copy.deepcopy(dict(recipe))
    winner_recipe["shutdown_mode"] = winning_mode
    winner_outcomes, _ = await reducer._run_batch_across_lanes(
        winner_recipe, count=3, tag_prefix="verify-winner", deadline_at=deadline_at
    )

    loser_fails = sum(1 for o in loser_outcomes if o.verdict == ReplayVerdict.FAIL)
    winner_passes = sum(1 for o in winner_outcomes if o.verdict == ReplayVerdict.PASS)
    verified = (loser_fails >= 2) and (winner_passes == 3)

    return {
        "schema_version": 1,
        "verified_repair": verified,
        "classification": "verified_repair" if verified else "exploratory_unverified",
        "losing_mode": losing_mode,
        "winning_mode": winning_mode,
        "loser_fail_count": loser_fails,
        "winner_pass_count": winner_passes,
        "loser_replays": [o.to_dict() for o in loser_outcomes],
        "winner_replays": [o.to_dict() for o in winner_outcomes],
    }


class SyntheticReplayCallable:
    """Synthetic B -> A replay fixture callable matching `runner/fixtures/replay-results.example.json`.

    Simulates realistic shutdown physics:
    - Under `prestop_sleep` (12s) or `none`, any request still active when shutdown exits fails!
    - Under `sleep_then_drain`, requests overlapping rollout drain cleanly within 25s and PASS!
    """

    def __init__(self, *, simulated_step_seconds: float = 0.0) -> None:
        self.simulated_step_seconds = simulated_step_seconds
        self.calls: list[tuple[dict[str, Any], str]] = []

    def __call__(self, recipe: dict[str, Any], namespace: str) -> dict[str, Any]:
        self.calls.append((copy.deepcopy(recipe), namespace))
        if self.simulated_step_seconds > 0:
            time.sleep(self.simulated_step_seconds)

        requests = recipe.get("requests", [])
        expected = len(requests)
        rollout_ms = int(recipe.get("rollout_offset_ms", 0))
        mode = str(recipe.get("shutdown_mode", "prestop_sleep"))
        sleep_ms = int(float(recipe.get("prestop_sleep_seconds", 12)) * 1000)
        drain_ms = int(float(recipe.get("drain_timeout_seconds", 25)) * 1000)

        failed = 0
        for req in requests:
            start_ms = int(req.get("offered_offset_ms", 0))
            dur_ms = int(req.get("duration_ms", 0))
            end_ms = start_ms + dur_ms

            if mode == "none":
                if start_ms <= rollout_ms < end_ms:
                    failed += 1
            elif mode == "prestop_sleep":
                exit_ms = rollout_ms + sleep_ms
                if start_ms <= exit_ms < end_ms:
                    failed += 1
            elif mode == "drain_then_exit":
                # Immediate stop-accepting drops requests arriving in the propagation window (0..250ms after rollout).
                if rollout_ms < start_ms <= rollout_ms + 250:
                    failed += 1
                elif start_ms <= rollout_ms and (end_ms - rollout_ms) > drain_ms:
                    failed += 1
            elif mode == "sleep_then_drain":
                drain_deadline_ms = rollout_ms + sleep_ms + drain_ms
                if start_ms <= rollout_ms + sleep_ms and end_ms > drain_deadline_ms:
                    failed += 1

        completed = expected - failed
        verdict = "FAIL" if failed > 0 else "PASS"
        reason = "failure_predicate_matched" if failed > 0 else "all_requests_completed"
        return {
            "verdict": verdict,
            "reason": reason,
            "baseline": {"expected": expected, "completed": expected, "failed": 0, "unobserved": 0},
            "rollout": {"expected": expected, "completed": completed, "failed": failed, "unobserved": 0},
        }
