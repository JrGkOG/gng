"""Coordinate HTTP traffic and optional rollout for one rehearsal."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic

import httpx

from runner.evidence import PodObservation
from runner.profiles import ClientSettings
from runner.rollout import RolloutTiming
from runner.traffic import TimedObservation, send_workload
from runner.workload import PlannedRequest, WorkloadPlan


@dataclass(frozen=True)
class RolloutEvidence:
    events: tuple[PodObservation, ...]
    timing: RolloutTiming


@dataclass(frozen=True)
class RehearsalEvidence:
    requests: tuple[TimedObservation, ...]
    rollout: RolloutEvidence | None


async def rehearse(
    plan: WorkloadPlan,
    settings: ClientSettings,
    client: httpx.AsyncClient,
    *,
    build_request: Callable[[httpx.AsyncClient, PlannedRequest], httpx.Request],
    rollout: Callable[[float], Awaitable[RolloutEvidence]] | None,
    deadline_seconds: float,
    observe_request: Callable[[TimedObservation], None] | None = None,
) -> RehearsalEvidence:
    """Execute a plan through adapters and bound the entire rehearsal."""
    if deadline_seconds <= 0:
        raise ValueError("deadline_seconds must be positive")
    sent = asyncio.Event()
    start = monotonic()

    def signal_dispatch(http_client: httpx.AsyncClient, planned: PlannedRequest) -> httpx.Request:
        request = build_request(http_client, planned)
        sent.set()
        return request

    async def run_rollout() -> RolloutEvidence:
        assert rollout is not None
        await sent.wait()
        await asyncio.sleep(max(0, start + plan.rollout_offset_ms / 1_000 - monotonic()))
        return await rollout(start)

    async with asyncio.timeout(deadline_seconds), asyncio.TaskGroup() as group:
        traffic_task = group.create_task(send_workload(
            client, plan.requests, concurrency=settings.concurrency,
            started_at=start, build_request=signal_dispatch, observe=observe_request,
        ))
        rollout_task = group.create_task(run_rollout()) if rollout is not None else None

    return RehearsalEvidence(traffic_task.result(), rollout_task.result() if rollout_task else None)
