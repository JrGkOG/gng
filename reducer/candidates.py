"""Candidate simplification generator ordered strictly per A14:
1. Fewer requests
2. Lower concurrency
3. Narrower rollout window
"""

from __future__ import annotations

import copy
import math
from typing import Any, Mapping

from reducer.models import ReductionStage, recipe_window_span_ms


def validate_recipe_structure(recipe: Mapping[str, Any]) -> None:
    """Validate compatibility with Person B's `replay-recipe.example.json` schema."""
    if not isinstance(recipe, Mapping):
        raise ValueError("recipe must be a mapping")
    requests = recipe.get("requests")
    if not isinstance(requests, list) or len(requests) == 0:
        raise ValueError("recipe.requests must be a non-empty list")
    client_settings = recipe.get("client_settings")
    if not isinstance(client_settings, Mapping):
        raise ValueError("recipe.client_settings must be a mapping")
    concurrency = int(client_settings.get("concurrency", 0))
    if concurrency < 1:
        raise ValueError(f"recipe.client_settings.concurrency must be >= 1, got {concurrency}")
    if "rollout_offset_ms" not in recipe:
        raise ValueError("recipe.rollout_offset_ms is required")
    if int(recipe.get("termination_grace_seconds", 50)) <= 0:
        raise ValueError("recipe.termination_grace_seconds must be positive")


MAX_RUNNER_REQUESTS = 10_000


def runner_replay_problem(recipe: Mapping[str, Any]) -> str | None:
    """Return why B's `runner.replay.load_recipe` would reject this recipe's shape, or None.

    Mirrors only the rules a reduction step can break (B's branch gk/4-runner-evidence):
    1..10,000 requests with unique IDs and integer offsets >= 0, an integer rollout offset > 0,
    at least one request offered before the rollout starts, and B's ClientSettings bounds
    (1 <= concurrency <= max_connections, 0 <= max_keepalive_connections <= max_connections).
    A rejected candidate would only come back INCONCLUSIVE, so the reducer skips it instead of
    spending replays on it.
    """
    cs = recipe.get("client_settings") or {}
    concurrency = cs.get("concurrency")
    max_conn = cs.get("max_connections")
    keepalive = cs.get("max_keepalive_connections")
    if any(type(v) is not int for v in (concurrency, max_conn, keepalive)):
        return "client_settings_not_integers"
    if not 1 <= concurrency <= max_conn:
        return "concurrency_out_of_range"
    if not 0 <= keepalive <= max_conn:
        return "keepalive_out_of_range"
    requests = recipe.get("requests") or []
    if not 1 <= len(requests) <= MAX_RUNNER_REQUESTS:
        return "request_count_out_of_range"
    ids = [r.get("request_id") for r in requests]
    if len(set(ids)) != len(ids):
        return "duplicate_request_id"
    offsets = [r.get("offered_offset_ms") for r in requests]
    if any(type(o) is not int or o < 0 for o in offsets):
        return "invalid_offered_offset"
    rollout = recipe.get("rollout_offset_ms")
    if type(rollout) is not int or rollout <= 0:
        return "rollout_offset_not_positive"
    if min(offsets) >= rollout:
        return "no_request_before_rollout"
    return None


def _request_rollout_distance(
    req: Mapping[str, Any],
    rollout_offset_ms: int,
    *,
    critical_offset_ms: int | None = None,
) -> tuple[int, int]:
    """Rank requests by overlap/proximity to the critical shutdown instant so failing requests stay first.

    For `prestop_sleep`, requests killed by SIGTERM straddle `rollout_offset_ms + prestop_sleep_ms`;
    for `none`, `drain_then_exit`, and `sleep_then_drain`, the primary anchor is `rollout_offset_ms`.
    """
    target_ms = rollout_offset_ms if critical_offset_ms is None else critical_offset_ms
    start_ms = int(req.get("offered_offset_ms", 0))
    duration_ms = int(req.get("duration_ms", 0))
    end_ms = start_ms + duration_ms
    # Requests in-flight AT target_ms get distance 0, preferring longer requests first.
    if start_ms <= target_ms <= end_ms:
        return (0, -duration_ms)
    dist = min(abs(start_ms - target_ms), abs(end_ms - target_ms))
    return (1, dist)


def _critical_shutdown_offset_ms(recipe: Mapping[str, Any]) -> int:
    rollout_ms = int(recipe.get("rollout_offset_ms", 0))
    mode = str(recipe.get("shutdown_mode", ""))
    if mode == "prestop_sleep":
        sleep_s = float(recipe.get("prestop_sleep_seconds", 12))
        return rollout_ms + round(sleep_s * 1000)
    return rollout_ms


def candidate_fewer_requests(
    current: Mapping[str, Any],
    tried_counts: set[int],
) -> tuple[dict[str, Any], str] | None:
    """Stage 1 (A14): Reduce request count while retaining requests straddling the shutdown instant."""
    requests = list(current.get("requests", []))
    n = len(requests)
    if n <= 1:
        return None

    # Propose halving down toward 1; if halving was already rejected, try 75% step once.
    proposals = [max(1, n // 2), max(1, math.ceil(n * 0.75))]
    target_n: int | None = None
    for p in proposals:
        if 1 <= p < n and p not in tried_counts:
            target_n = p
            break
    if target_n is None:
        return None

    rollout_ms = int(current.get("rollout_offset_ms", 0))
    critical_ms = _critical_shutdown_offset_ms(current)
    indexed = list(enumerate(requests))
    indexed.sort(
        key=lambda pair: (
            _request_rollout_distance(pair[1], rollout_ms, critical_offset_ms=critical_ms),
            pair[0],
        )
    )
    kept_indices = sorted(idx for idx, _ in indexed[:target_n])
    kept_requests = [copy.deepcopy(requests[idx]) for idx in kept_indices]

    candidate = copy.deepcopy(dict(current))
    candidate["requests"] = kept_requests
    # Clamp concurrency so it does not exceed the reduced request count unnecessarily.
    # max_connections / max_keepalive_connections are the frozen keep-alive policy (C1) and
    # are never changed by the reducer.
    cs = dict(candidate["client_settings"])
    if int(cs.get("concurrency", 1)) > target_n:
        cs["concurrency"] = target_n
        candidate["client_settings"] = cs

    return candidate, f"fewer_requests:{n}->{target_n}"


def candidate_lower_concurrency(
    current: Mapping[str, Any],
    tried_concurrencies: set[int],
) -> tuple[dict[str, Any], str] | None:
    """Stage 2 (A14): Lower client concurrency toward 1."""
    cs = dict(current.get("client_settings", {}))
    conc = int(cs.get("concurrency", 1))
    if conc <= 1:
        return None

    proposals = [max(1, conc // 2), max(1, math.ceil(conc * 0.75))]
    target_conc: int | None = None
    for p in proposals:
        if 1 <= p < conc and p not in tried_concurrencies:
            target_conc = p
            break
    if target_conc is None:
        return None

    candidate = copy.deepcopy(dict(current))
    new_cs = dict(candidate["client_settings"])
    # Only concurrency changes; the pool limits stay at the frozen keep-alive policy (C1).
    new_cs["concurrency"] = target_conc
    candidate["client_settings"] = new_cs
    return candidate, f"lower_concurrency:{conc}->{target_conc}"


def candidate_narrower_window(
    current: Mapping[str, Any],
    tried_spans: set[int],
) -> tuple[dict[str, Any], str] | None:
    """Stage 3 (A14): Narrow the offered request & rollout timing window by 50% around rollout."""
    current_span = recipe_window_span_ms(current)
    if current_span <= 20:
        return None

    for scale in (0.5, 0.75):
        rollout_ms = int(current.get("rollout_offset_ms", 0))
        requests = copy.deepcopy(list(current.get("requests", [])))

        raw_shifted: list[int] = []
        for req in requests:
            offset = int(req.get("offered_offset_ms", 0))
            rel = round((offset - rollout_ms) * scale)
            raw_shifted.append(rollout_ms + rel)

        min_point = min([*raw_shifted, rollout_ms])
        new_rollout = max(0, rollout_ms - min_point)
        for req, shifted in zip(requests, raw_shifted):
            req["offered_offset_ms"] = max(0, shifted - min_point)

        candidate = copy.deepcopy(dict(current))
        candidate["requests"] = requests
        candidate["rollout_offset_ms"] = new_rollout
        new_span = recipe_window_span_ms(candidate)
        if 0 <= new_span < current_span and new_span not in tried_spans:
            return candidate, f"narrower_rollout_window:{current_span}ms->{new_span}ms"

    return None


def generate_next_candidate(
    current_best: Mapping[str, Any],
    *,
    stage_index: int,
    tried_request_counts: set[int],
    tried_concurrencies: set[int],
    tried_window_spans: set[int],
) -> tuple[int, ReductionStage, dict[str, Any], str] | None:
    """Advance deterministically through Stage 1 -> Stage 2 -> Stage 3 (A14).

    A proposal that B's replay call would reject (see `runner_replay_problem`) is marked as
    tried and the next proposal in the same stage is considered. It never counts against the
    candidate budget because no replay is spent on it.
    """
    stages = (
        (0, ReductionStage.FEWER_REQUESTS),
        (1, ReductionStage.LOWER_CONCURRENCY),
        (2, ReductionStage.NARROWER_ROLLOUT_WINDOW),
    )

    for idx, stage in stages[stage_index:]:
        while True:
            if stage == ReductionStage.FEWER_REQUESTS:
                res = candidate_fewer_requests(current_best, tried_request_counts)
                if res is not None:
                    tried_request_counts.add(len(res[0]["requests"]))
            elif stage == ReductionStage.LOWER_CONCURRENCY:
                res = candidate_lower_concurrency(current_best, tried_concurrencies)
                if res is not None:
                    tried_concurrencies.add(int(res[0]["client_settings"]["concurrency"]))
            else:
                res = candidate_narrower_window(current_best, tried_window_spans)
                if res is not None:
                    tried_window_spans.add(recipe_window_span_ms(res[0]))
            if res is None:
                break  # this stage has nothing left; move to the next stage
            cand, desc = res
            if runner_replay_problem(cand) is None:
                return idx, stage, cand, desc

    return None
