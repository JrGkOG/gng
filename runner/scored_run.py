"""Compose the runner-owned pieces with the service and Flagsmith adapters."""

from collections.abc import Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from uuid import uuid4

import httpx

from runner.evidence import PodObservation
from runner.experiment import ScoredRun
from runner.identity import LabIdentity, lab_identity
from runner.lanes import LaneResult, run_lanes
from runner.ledger import ConversionReceipt, EvidenceLedger
from runner.profiles import ClientSettings
from runner.rehearsal import RolloutEvidence, rehearse
from runner.scoring import Publisher, deliver_conversion, deliver_handoff, score_handoff, score_rehearsal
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
    publish: Publisher,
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
        handoff = score_handoff(
            evidence, assigned_mode=assigned, old_pod_uids=service.original_pod_uids,
        )

    async def publish_and_record(who: LabIdentity, event: str) -> None:
        receipt = await publish(who, event)
        if receipt is not None:
            ledger.record_conversion(run_id, ConversionReceipt(
                receipt.event_id, receipt.status, receipt.attempts, receipt.last_error,
            ), event)

    await deliver_conversion(identity, score, publish_and_record)
    await deliver_handoff(identity, handoff, publish_and_record)
    return ScoredRun(identity, assigned, score, handoff)


@dataclass(frozen=True)
class FrozenRun:
    run_id: str
    plan: WorkloadPlan
    client: ClientSettings


@dataclass(frozen=True)
class FrozenBatch:
    protocol_id: str
    runs: tuple[FrozenRun, ...]


def build_frozen_batch(
    protocol_id: str,
    workloads: Iterable[tuple[WorkloadPlan, ClientSettings]],
) -> FrozenBatch:
    """Allocate identities for new trials, independent of profile, seed and batch.

    Persist the constructed batch before launch. Recovery of an existing trial
    must reuse its recorded ID rather than build a new batch.
    """
    return FrozenBatch(
        protocol_id,
        tuple(FrozenRun(uuid4().hex, plan, client) for plan, client in workloads),
    )


async def run_scored_batch(
    batch: FrozenBatch,
    *,
    ledger: EvidenceLedger,
    assign: Callable[[LabIdentity], Awaitable[str]],
    prepare: Callable[[str, LabIdentity], AbstractAsyncContextManager[SampleTarget]],
    enabled: Callable[[], Awaitable[bool]],
    publish: Publisher,
    rehearsal_deadline_seconds: float,
    lane_deadline_seconds: float,
    client_factory: Callable[[ClientSettings], httpx.AsyncClient] = open_client,
) -> tuple[LaneResult[ScoredRun], ...]:
    """Run the explicit schedule supplied by the frozen experiment protocol."""

    if not batch.protocol_id.strip() or not batch.runs:
        raise ValueError("a scored batch requires a frozen protocol ID and a schedule")
    if len({run.run_id for run in batch.runs}) != len(batch.runs):
        raise ValueError("each scored run needs a distinct run ID")

    async def execute(
        run: FrozenRun, namespace: str, checkpoint: Callable[[], Awaitable[None]],
    ) -> ScoredRun:
        return await run_scored(
            run_id=run.run_id, namespace=namespace, plan=run.plan, client_settings=run.client,
            ledger=ledger, assign=assign, prepare=prepare, checkpoint=checkpoint,
            publish=publish, rehearsal_deadline_seconds=rehearsal_deadline_seconds,
            client_factory=client_factory,
        )

    return await run_lanes(
        batch.runs, execute=execute, enabled=enabled, deadline_seconds=lane_deadline_seconds,
    )
