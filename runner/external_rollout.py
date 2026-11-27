"""Read-only observation of one externally started Deployment rollout."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic
from typing import Any

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from runner.endpoints import EndpointObserver
from runner.rollout import rollout_timing
from runner.sample_service import PodLogCapture


REVISION = "deployment.kubernetes.io/revision"
SAMPLE_RUN = "dr-doom.io/run-id"


@dataclass(frozen=True)
class WatchEvent:
    pod_uid: str
    kind: str
    observed_offset_ms: int
    kubernetes_timestamp: str | None = None
    applied_mode: str | None = None


@dataclass
class WatchReport:
    status: str = "partial"
    reason: str = "no_rollout_observed"
    deployment_uid: str | None = None
    generation: int | None = None
    revision: str | None = None
    replica_set_uid: str | None = None
    started_observing_rollout_ms: int | None = None
    deployment_complete_offset_ms: int | None = None
    handoff_complete_offset_ms: int | None = None
    late_attach: bool = False
    gaps: list[str] = field(default_factory=list)
    events: list[WatchEvent] = field(default_factory=list)


def controller_uid(resource, kind: str) -> str | None:
    return next((ref.uid for ref in resource.metadata.owner_references or []
                 if ref.controller and ref.kind == kind), None)


def template_key(api: client.ApiClient, template) -> dict:
    # Deployment controllers attach pod-template-hash to ReplicaSet templates.
    data = api.sanitize_for_serialization(template)
    metadata = data.setdefault("metadata", {})
    labels = metadata.get("labels") or {}
    metadata["labels"] = {key: value for key, value in labels.items() if key != "pod-template-hash"}
    return data


def selector_text(selector) -> str:
    expressions = [f"{key}={value}" for key, value in (selector.match_labels or {}).items()]
    for item in selector.match_expressions or []:
        if item.operator == "Exists":
            expressions.append(item.key)
        elif item.operator == "DoesNotExist":
            expressions.append(f"!{item.key}")
        else:
            operator = {"In": "in", "NotIn": "notin"}[item.operator]
            expressions.append(f"{item.key} {operator} ({','.join(item.values)})")
    return ",".join(expressions)


def _ready(pod):
    if pod.metadata.deletion_timestamp is not None:
        return None
    return next((condition for condition in pod.status.conditions or []
                 if condition.type == "Ready" and condition.status == "True"), None)


def _server_time(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _controller_complete(deployment, desired: int) -> bool:
    status = deployment.status
    return (
        status is not None
        and status.observed_generation is not None
        and status.observed_generation >= deployment.metadata.generation
        and status.updated_replicas == desired
        and status.replicas == desired
        and status.available_replicas == desired
    )


@dataclass
class _Target:
    template: dict
    generation: int
    desired: int
    original_uids: set[str]
    original_runs: dict[str, str]
    replica_set_uid: str | None = None
    revision: str | None = None


def _add(report: WatchReport, observed: set[tuple], event: WatchEvent) -> None:
    key = (event.pod_uid, event.kind, event.applied_mode)
    if key not in observed:
        report.events.append(event)
        observed.add(key)


async def observe_external_rollout(
    api: client.ApiClient, *, namespace: str, deployment: str, service: str,
    timeout_seconds: float, report: WatchReport, poll_seconds: float = 0.25,
) -> None:
    """Observe until handoff, timeout, or supersession. Never patch any resource."""
    apps = client.AppsV1Api(api)
    core = client.CoreV1Api(api)
    endpoints = EndpointObserver(client.DiscoveryV1Api(api), namespace, service)
    start = monotonic()
    logs = PodLogCapture(core, namespace, start)

    def offset() -> int:
        return round((monotonic() - start) * 1_000)

    before_template: dict | None = None
    baseline: dict[str, Any] = {}
    baseline_endpoints: dict[str, tuple[str, int]] = {}
    target: _Target | None = None
    observed: set[tuple] = set()
    new_uids: set[str] = set()
    service_observed = False
    endpoint_removed: set[str] = set()
    read_logs = True

    try:
        async with asyncio.timeout(timeout_seconds):
            await asyncio.to_thread(core.read_namespaced_service, service, namespace, _request_timeout=3)
            while True:
                dep = await asyncio.to_thread(
                    apps.read_namespaced_deployment, deployment, namespace, _request_timeout=3,
                )
                uid, generation = dep.metadata.uid, dep.metadata.generation
                if report.deployment_uid is not None and uid != report.deployment_uid:
                    report.reason = "deployment_replaced"
                    break
                report.deployment_uid = uid
                key = template_key(api, dep.spec.template)
                desired = dep.spec.replicas if dep.spec.replicas is not None else 1
                if target is not None and (key != target.template or desired != target.desired
                                           or generation != target.generation):
                    report.reason = "rollout_superseded"
                    break
                selector = selector_text(dep.spec.selector)
                sets, pods, endpoint_snapshot = await asyncio.gather(
                    asyncio.to_thread(apps.list_namespaced_replica_set, namespace,
                                      label_selector=selector, _request_timeout=3),
                    asyncio.to_thread(core.list_namespaced_pod, namespace,
                                      label_selector=selector, _request_timeout=3),
                    asyncio.to_thread(endpoints.read),
                )
                latest = await asyncio.to_thread(
                    apps.read_namespaced_deployment, deployment, namespace, _request_timeout=3,
                )
                if (latest.metadata.uid, latest.metadata.generation) != (uid, generation):
                    # A spec change raced these LISTs. Keep the previous coherent sample.
                    continue
                if not endpoint_snapshot.has_endpoints and "service_has_no_endpoints" not in report.gaps:
                    report.gaps.append("service_has_no_endpoints")
                endpoint_state = endpoint_snapshot.pods
                observed_at = offset()
                owned = {rs.metadata.uid: rs for rs in sets.items
                         if controller_uid(rs, "Deployment") == uid}
                present = frozenset(p.metadata.uid for p in pods.items)
                inventory = {p.metadata.uid: p for p in pods.items
                             if controller_uid(p, "ReplicaSet") in owned}
                candidates = [
                    rs for rs in owned.values() if template_key(api, rs.spec.template) == key
                ]
                # During a rollout Kubernetes gives its active ReplicaSet the Deployment revision.
                deployment_revision = (dep.metadata.annotations or {}).get(REVISION)
                exact_revision = [
                    rs for rs in candidates
                    if deployment_revision and (rs.metadata.annotations or {}).get(REVISION) == deployment_revision
                ]
                matches = exact_revision or candidates
                current_set = matches[0] if len(matches) == 1 else None
                rs_uid = current_set.metadata.uid if current_set is not None else None
                revision = (current_set.metadata.annotations or {}).get(REVISION) if current_set else None
                replacements = {pid: p for pid, p in inventory.items()
                                if controller_uid(p, "ReplicaSet") == rs_uid}
                prior = {pid: p for pid, p in inventory.items() if pid not in replacements}
                complete = desired > 0 and _controller_complete(dep, desired)

                if target is None:
                    late = before_template is None and (bool(prior) or not complete)
                    started = before_template is not None and key != before_template
                    if not late and not started:
                        before_template, baseline = key, inventory
                        baseline_state = {pid: state for pid, state in endpoint_state.items()
                                          if pid in baseline}
                        endpoints.record(baseline_state, observed_at)
                        baseline_endpoints = {pid: (state, observed_at) for pid, state in baseline_state.items()}
                        await asyncio.sleep(poll_seconds)
                        continue
                    first_old = prior if late and rs_uid is not None else baseline
                    target = _Target(
                        key, generation, desired, set(first_old),
                        {pid: name for pid, pod in first_old.items()
                         if (name := (pod.metadata.labels or {}).get(SAMPLE_RUN))},
                    )
                    report.generation = generation
                    report.late_attach = late
                    report.started_observing_rollout_ms = observed_at
                    if late:
                        report.gaps.append("early_events_unobserved")
                    else:
                        for pid, (state, when) in sorted(baseline_endpoints.items()):
                            report.events.append(WatchEvent(pid, state, when))

                if target.replica_set_uid is not None and (
                    (rs_uid is not None and rs_uid != target.replica_set_uid)
                    or (revision is not None and target.revision is not None and revision != target.revision)
                ):
                    report.reason = "rollout_superseded"
                    break
                if rs_uid is not None:
                    target.replica_set_uid, target.revision = rs_uid, revision
                    report.replica_set_uid, report.revision = rs_uid, revision

                if rs_uid is not None:
                    # The currently matching ReplicaSet is the only source of replacement pods.
                    target.original_uids.update(prior)
                    target.original_uids.difference_update(replacements)
                    target.original_runs.update(
                        (pid, name) for pid, pod in prior.items()
                        if (name := (pod.metadata.labels or {}).get(SAMPLE_RUN))
                    )
                new_uids.update(replacements)
                ready = {}
                for pid, pod in replacements.items():
                    if (condition := _ready(pod)) is not None:
                        ready[pid] = condition
                        _add(report, observed, WatchEvent(
                            pid, "ready", observed_at, _server_time(condition.last_transition_time),
                        ))
                for pid in sorted(target.original_uids - present):
                    _add(report, observed, WatchEvent(pid, "deleted", observed_at))
                tracked = target.original_uids | new_uids
                scoped_endpoints = {pid: state for pid, state in endpoint_state.items() if pid in tracked}
                for event in endpoints.record(scoped_endpoints, observed_at):
                    report.events.append(WatchEvent(event.pod_uid, event.kind, event.offset_ms))
                    if event.kind == "endpoint_removed":
                        endpoint_removed.add(event.pod_uid)

                if read_logs:
                    names = [pod.metadata.name for pid, pod in prior.items()
                             if pid in target.original_runs]
                    try:
                        await logs.capture(names)
                    except ApiException as error:
                        if error.status != 403:
                            raise
                        report.gaps.append("pod_logs_forbidden")
                        read_logs = False

                if complete and rs_uid is not None and report.deployment_complete_offset_ms is None:
                    report.deployment_complete_offset_ms = observed_at
                if target.original_uids and desired > 0 and rs_uid is not None:
                    # The observer has no patch ACK. Its own start is used only
                    # to reuse the simultaneous pod absence/readiness predicate.
                    timing = rollout_timing(
                        patch_ack_offset_ms=report.started_observing_rollout_ms,
                        deployment_complete_offset_ms=report.deployment_complete_offset_ms,
                        old_pod_uids=frozenset(target.original_uids), observed_at_ms=observed_at,
                        current_pod_uids=present, ready_replacement_uids=frozenset(ready),
                        desired_replicas=desired,
                    )
                    if report.handoff_complete_offset_ms is None:
                        report.handoff_complete_offset_ms = timing.guardrail_complete_offset_ms
                service_observed = (
                    len([pid for pid in ready if endpoint_state.get(pid) == "endpoint_ready"]) >= desired
                    and not target.original_uids.intersection(endpoint_state)
                    and bool(endpoint_removed & target.original_uids)
                )
                if report.deployment_complete_offset_ms is not None:
                    if report.late_attach and (not target.original_uids or report.handoff_complete_offset_ms is not None):
                        report.reason = "late_attach"
                        break
                    if report.handoff_complete_offset_ms is not None and service_observed:
                        report.status = "complete"
                        report.reason = "handoff_observed"
                        break
                await asyncio.sleep(poll_seconds)
    except TimeoutError:
        report.reason = "observation_timeout" if target else "no_rollout_observed"
    except asyncio.CancelledError:
        report.reason = "observation_interrupted"
        raise
    finally:
        if target is not None:
            groups: dict[str, set[str]] = {}
            for pid in target.original_uids:
                if name := target.original_runs.get(pid):
                    groups.setdefault(name, set()).add(pid)
            for name, pids in groups.items():
                for event in logs.evidence(name, frozenset(pids)).shutdown_events:
                    _add(report, observed, WatchEvent(
                        event.pod_uid, event.kind, event.offset_ms, applied_mode=event.applied_mode,
                    ))
            if not target.original_uids:
                report.gaps.append("original_pods_unobserved")
            if not service_observed:
                report.gaps.append("service_handoff_unobserved")
        report.events.sort(key=lambda row: row.observed_offset_ms)
