"""Observe a Deployment rollout using the official Kubernetes client."""

import asyncio
from collections.abc import Awaitable, Callable
from time import monotonic
from uuid import uuid4

from kubernetes.client import AppsV1Api, CoreV1Api

from runner.endpoints import EndpointObserver
from runner.evidence import PodObservation
from runner.rehearsal import RolloutEvidence
from runner.rollout import RolloutTiming, rollout_timing


RUN_MARKER = "dr-doom.dev/rehearsal"


async def observe_rollout(
    apps: AppsV1Api,
    core: CoreV1Api,
    *,
    namespace: str,
    deployment: str,
    pod_selector: str,
    started_at: float,
    observation_timeout_seconds: float,
    poll_seconds: float = 0.25,
    capture_logs: Callable[[tuple[str, ...]], Awaitable[None]] | None = None,
    endpoints: EndpointObserver | None = None,
    observe: Callable[[RolloutEvidence], None] | None = None,
) -> RolloutEvidence:
    """Patch the sample Deployment and collect first-observed rollout evidence."""
    if not pod_selector.strip() or poll_seconds <= 0 or observation_timeout_seconds <= 0:
        raise ValueError("a pod selector and positive observation intervals are required")

    async def list_pods():
        result = await asyncio.to_thread(
            core.list_namespaced_pod, namespace, label_selector=pod_selector, _request_timeout=3,
        )
        return result.items

    def offset() -> int:
        return round((monotonic() - started_at) * 1_000)

    original_pods = await list_pods()
    old = frozenset(pod.metadata.uid for pod in original_pods)
    if not old:
        raise ValueError("no original pods matched the sample selector")
    events = list(await asyncio.to_thread(endpoints.sample, offset())) if endpoints is not None else []
    marker = uuid4().hex
    patched = await asyncio.to_thread(
        apps.patch_namespaced_deployment, deployment, namespace,
        {"spec": {"template": {"metadata": {"annotations": {RUN_MARKER: marker}}}}},
        _request_timeout=3,
    )
    ack = offset()
    desired = patched.spec.replicas
    if desired is None or desired < 1:
        raise ValueError("the sample Deployment needs at least one desired replica")
    generation = patched.metadata.generation
    deadline = monotonic() + observation_timeout_seconds
    deployment_complete = None
    guardrail_complete = None
    deleted: set[str] = set()
    ready: set[str] = set()
    if observe is not None:
        observe(RolloutEvidence(tuple(events), RolloutTiming(ack, None, None)))

    while monotonic() < deadline:
        current = await asyncio.to_thread(
            apps.read_namespaced_deployment, deployment, namespace, _request_timeout=3,
        )
        status = current.status
        if deployment_complete is None and (
            status.observed_generation is not None and status.observed_generation >= generation
            and status.updated_replicas == desired and status.replicas == desired
            and status.available_replicas == desired
        ):
            deployment_complete = offset()
        if guardrail_complete is None:
            pods = await list_pods()
            observed_at = offset()
            present = frozenset(pod.metadata.uid for pod in pods)
            replacements = frozenset(
                pod.metadata.uid for pod in pods
                if pod.metadata.uid not in old
                and pod.metadata.deletion_timestamp is None
                and (pod.metadata.annotations or {}).get(RUN_MARKER) == marker
                and any(c.type == "Ready" and c.status == "True" for c in pod.status.conditions or ())
            )
            for uid in sorted((old - present) - deleted):
                events.append(PodObservation(uid, "deleted", observed_at))
                deleted.add(uid)
            for uid in sorted(replacements - ready):
                events.append(PodObservation(uid, "ready", observed_at))
                ready.add(uid)
            timing = rollout_timing(
                patch_ack_offset_ms=ack, deployment_complete_offset_ms=deployment_complete,
                old_pod_uids=old, observed_at_ms=observed_at, current_pod_uids=present,
                ready_replacement_uids=replacements, desired_replicas=desired,
            )
            guardrail_complete = timing.guardrail_complete_offset_ms
            if capture_logs is not None:
                await capture_logs(tuple(pod.metadata.name for pod in pods))
        if endpoints is not None:
            events.extend(await asyncio.to_thread(endpoints.sample, offset()))
        if observe is not None:
            observe(RolloutEvidence(
                tuple(events), RolloutTiming(ack, deployment_complete, guardrail_complete),
            ))
        if deployment_complete is not None and guardrail_complete is not None:
            break
        await asyncio.sleep(min(poll_seconds, max(0, deadline - monotonic())))

    return RolloutEvidence(tuple(events), RolloutTiming(ack, deployment_complete, guardrail_complete))
