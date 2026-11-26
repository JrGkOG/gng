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


def _request_rollout_distance(req: Mapping[str, Any], rollout_offset_ms: int) -> tuple[int, int]:
    """Rank requests by overlap/proximity to `rollout_offset_ms` so failure-inducing requests stay first."""
    start_ms = int(req.get("offered_offset_ms", 0))
    duration_ms = int(req.get("duration_ms", 0))
    end_ms = start_ms + duration_ms
    # Requests in-flight AT rollout_offset_ms or arriving immediately around rollout get distance 0.
    if start_ms <= rollout_offset_ms <= end_ms:
        return (0, -duration_ms)
    dist = min(abs(start_ms - rollout_offset_ms), abs(end_ms - rollout_offset_ms))
    return (1, dist)


def candidate_fewer_requests(
    current: Mapping[str, Any],
    tried_counts: set[int],
) -> tuple[dict[str, Any], str] | None:
    """Stage 1 (A14): Reduce request count while retaining requests straddling rollout_offset_ms."""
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
    indexed = list(enumerate(requests))
    indexed.sort(key=lambda pair: (_request_rollout_distance(pair[1], rollout_ms), pair[0]))
    kept_indices = sorted(idx for idx, _ in indexed[:target_n])
    kept_requests = [copy.deepcopy(requests[idx]) for idx in kept_indices]

    candidate = copy.deepcopy(dict(current))
    candidate["requests"] = kept_requests
    # Clamp concurrency so it does not exceed the reduced request count unnecessarily.
    cs = dict(candidate["client_settings"])
    if int(cs.get("concurrency", 1)) > target_n:
        cs["concurrency"] = target_n
        if int(cs.get("max_connections", target_n)) > target_n:
            cs["max_connections"] = target_n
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
    old_max_conn = int(new_cs.get("max_connections", conc))
    new_cs["concurrency"] = target_conc
    new_cs["max_connections"] = min(old_max_conn, target_conc)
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
    """Advance deterministically through Stage 1 -> Stage 2 -> Stage 3 (A14)."""
    stages = (
        (0, ReductionStage.FEWER_REQUESTS),
        (1, ReductionStage.LOWER_CONCURRENCY),
        (2, ReductionStage.NARROWER_ROLLOUT_WINDOW),
    )

    for idx, stage in stages[stage_index:]:
        if stage == ReductionStage.FEWER_REQUESTS:
            res = candidate_fewer_requests(current_best, tried_request_counts)
            if res is not None:
                cand, desc = res
                tried_request_counts.add(len(cand["requests"]))
                return idx, stage, cand, desc
        elif stage == ReductionStage.LOWER_CONCURRENCY:
            res = candidate_lower_concurrency(current_best, tried_concurrencies)
            if res is not None:
                cand, desc = res
                tried_concurrencies.add(int(cand["client_settings"]["concurrency"]))
                return idx, stage, cand, desc
        elif stage == ReductionStage.NARROWER_ROLLOUT_WINDOW:
            res = candidate_narrower_window(current_best, tried_window_spans)
            if res is not None:
                cand, desc = res
                tried_window_spans.add(recipe_window_span_ms(cand))
                return idx, stage, cand, desc

    return None
