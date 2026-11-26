"""Compose the runner-owned pieces with the service and Flagsmith adapters."""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace

import httpx

from runner.evidence import PodObservation
from runner.experiment import ScoredRun
from runner.identity import LabIdentity, lab_identity
from runner.ledger import EvidenceLedger
from runner.profiles import ClientSettings
from runner.rehearsal import RolloutEvidence, rehearse
from runner.scoring import deliver_conversion, score_rehearsal
from runner.traffic import open_client
from runner.workload import PlannedRequest, WorkloadPlan


@dataclass(frozen=True)
class SampleTarget:
    """One prepared sample. The deployment adapter owns namespace cleanup."""

    build_request: Callable[[httpx.AsyncClient, PlannedRequest], httpx.Request]
    rollout: Callable[[float], Awaitable[RolloutEvidence]]
    collect: Callable[[], Awaitable["ServiceEvidence"]]


@dataclass(frozen=True)
class ServiceEvidence:
    original_pod_uids: frozenset[str]
    shutdown_events: tuple[PodObservation, ...]
    completed_request_ids: frozenset[str]


async def run_scored(
    *,
    run_id: str,
    namespace: str,
    plan: WorkloadPlan,
    client_settings: ClientSettings,
    ledger: EvidenceLedger,
    assign: Callable[[LabIdentity], Awaitable[str]],
    prepare: Callable[[str, LabIdentity], AbstractAsyncContextManager[SampleTarget]],
    checkpoint: Callable[[], Awaitable[None]],
    publish: Callable[[LabIdentity, str], Awaitable[None]],
    rehearsal_deadline_seconds: float,
    client_factory: Callable[[ClientSettings], httpx.AsyncClient] = open_client,
) -> ScoredRun:
    """Run one lab assignment without sending the treatment to the deployment adapter."""
    identity = lab_identity(plan.profile, run_id)
    await checkpoint()
    assigned = await assign(identity)
    ledger.start_run(run_id, plan, client_settings)
    async with prepare(namespace, identity) as target, client_factory(client_settings) as client:
        async def rollout(started_at: float) -> RolloutEvidence:
            await checkpoint()
            return await target.rollout(started_at)

        evidence = await rehearse(
            plan, client_settings, client, build_request=target.build_request,
            rollout=rollout, deadline_seconds=rehearsal_deadline_seconds,
        )
        service = await target.collect()
        assert evidence.rollout is not None
        events = tuple(sorted(
            evidence.rollout.events + service.shutdown_events, key=lambda event: event.offset_ms,
        ))
        evidence = replace(evidence, rollout=replace(evidence.rollout, events=events))
        ledger.finish_run(
            run_id, (item.result for item in evidence.requests),
            pod_events=events, timing=evidence.rollout.timing,
        )
        score = score_rehearsal(
            plan, evidence, assigned_mode=assigned, old_pod_uids=service.original_pod_uids,
            server_completed_ids=service.completed_request_ids,
        )

    await deliver_conversion(identity, score, publish)
    return ScoredRun(identity, assigned, score)
