"""Validate a recorded recipe and evaluate a baseline and rollout replay."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
import re

from runner.evidence import RequestOutcome, reconcile_requests
from runner.profiles import ClientSettings, TrafficProfile
from runner.rehearsal import RehearsalEvidence
from runner.workload import PlannedRequest, WorkloadPlan


class ReplayVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class ReplayRecipe:
    plan: WorkloadPlan
    client: ClientSettings
    image_digest: str
    shutdown_mode: str
    termination_grace_seconds: int
    prestop_sleep_seconds: int
    drain_timeout_seconds: int
    synthetic: bool


def load_recipe(document: Mapping[str, object]) -> ReplayRecipe:
    """Validate a parsed recipe. Parsing YAML/JSON is the caller's responsibility."""
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise ValueError("unsupported replay recipe version")
    if document.get("failure_predicate") != "request_dropped":
        raise ValueError("unsupported replay failure predicate")
    try:
        digest = document["image_digest"]
        synthetic = document.get("synthetic", False)
        if type(synthetic) is not bool:
            raise ValueError("synthetic must be a boolean")
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError("the recipe needs an image digest")
        if not synthetic and digest == "sha256:" + "0" * 64:
            raise ValueError("the synthetic digest cannot be used for a live run")

        mode = document["shutdown_mode"]
        if mode not in ("none", "prestop_sleep", "sleep_then_drain", "drain_then_exit"):
            raise ValueError("unknown shutdown mode")
        grace = document["termination_grace_seconds"]
        sleep = document["prestop_sleep_seconds"]
        drain = document["drain_timeout_seconds"]
        if (any(type(value) is not int for value in (grace, sleep, drain))
                or not 0 <= sleep <= 15 or not 0 <= drain <= 25 or grace <= sleep + drain):
            raise ValueError("invalid shutdown timings")

        profile = TrafficProfile(document["profile"])
        seed = document["seed"]
        offset = document["rollout_offset_ms"]
        if type(seed) is not int or type(offset) is not int or offset <= 0:
            raise ValueError("invalid seed or rollout offset")
        client = document["client_settings"]
        if not isinstance(client, Mapping) or client.get("http_version") != "1.1":
            raise ValueError("replay requires recorded HTTP/1.1 client settings")
        settings = ClientSettings(*(client[key] for key in (
            "concurrency", "max_connections", "max_keepalive_connections", "timeout_ms"
        )))

        rows = document["requests"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10_000:
            raise ValueError("replay must have between 1 and 10,000 recorded requests")
        requests = tuple(PlannedRequest(
            row["request_id"], row["offered_offset_ms"], row["duration_ms"],
        ) for row in rows)
        minimum, maximum = (50, 500) if profile is TrafficProfile.SHORT_API else (2_000, 30_000)
        for request in requests:
            if (not isinstance(request.request_id, str) or not request.request_id
                    or type(request.offered_offset_ms) is not int or request.offered_offset_ms < 0
                    or type(request.duration_ms) is not int or not minimum <= request.duration_ms <= maximum):
                raise ValueError("invalid recorded request")
        if len({request.request_id for request in requests}) != len(requests):
            raise ValueError("duplicate replay request ID")
        if min(request.offered_offset_ms for request in requests) >= offset:
            raise ValueError("the rollout must start after traffic is first offered")
    except (KeyError, TypeError) as error:
        raise ValueError("malformed replay recipe") from error

    return ReplayRecipe(WorkloadPlan(profile, seed, requests, offset), settings,
                        digest, mode, grace, sleep, drain, synthetic)


@dataclass(frozen=True)
class ReplayResult:
    verdict: ReplayVerdict
    reason: str
    baseline: RehearsalEvidence | None
    rollout: RehearsalEvidence | None


async def replay(
    recipe: ReplayRecipe,
    run_phase: Callable[[ReplayRecipe, bool], Awaitable[RehearsalEvidence]],
) -> ReplayResult:
    """Only a clean no-rollout baseline permits a shutdown verdict."""
    expected = tuple(request.request_id for request in recipe.plan.requests)

    def outcomes(evidence: RehearsalEvidence) -> set[RequestOutcome]:
        return {
            result.outcome
            for result in reconcile_requests(expected, (row.result for row in evidence.requests))
        }

    baseline = None
    rollout = None
    try:
        baseline = await run_phase(recipe, False)
        if baseline.rollout is not None or outcomes(baseline) != {RequestOutcome.COMPLETED}:
            return ReplayResult(ReplayVerdict.INCONCLUSIVE, "baseline_invalid", baseline, None)
        rollout = await run_phase(recipe, True)
        observed = outcomes(rollout)
    except (TimeoutError, OSError, ValueError):
        return ReplayResult(ReplayVerdict.INCONCLUSIVE, "invalid_or_unavailable_evidence", baseline, rollout)
    if (rollout.rollout is None or rollout.rollout.timing.guardrail_duration_ms is None
            or RequestOutcome.UNOBSERVED in observed):
        return ReplayResult(ReplayVerdict.INCONCLUSIVE, "rollout_evidence_incomplete", baseline, rollout)
    if RequestOutcome.FAILED in observed:
        return ReplayResult(ReplayVerdict.FAIL, "failure_predicate_matched", baseline, rollout)
    return ReplayResult(ReplayVerdict.PASS, "all_requests_completed", baseline, rollout)
