"""Consume the HTTP and JSONL evidence contract published by Person A."""

from collections.abc import Iterable
import json

import httpx

from runner.evidence import PodObservation
from runner.scored_run import ServiceEvidence
from runner.workload import PlannedRequest


def build_work_request(
    client: httpx.AsyncClient, base_url: str, request: PlannedRequest,
) -> httpx.Request:
    """Build a request to the sample's documented workload route."""
    return client.build_request(
        "GET", f"{base_url.rstrip('/')}/work",
        params={"duration_ms": request.duration_ms},
        headers={"X-Request-ID": request.request_id},
    )


def collect_service_evidence(
    captures: Iterable[tuple[int, str]],
    *,
    run_id: str,
    original_pod_uids: frozenset[str],
) -> ServiceEvidence:
    """Read per-run JSONL snapshots using runner-monotonic capture offsets.

    The workload's own offset begins at pod startup. It cannot be compared
    directly to HTTP dispatch or rollout offsets on the runner's timeline.
    """
    completed: dict[str, bool] = {}
    decisions: dict[tuple[str, str], PodObservation] = {}
    for observed_offset_ms, snapshot in captures:
        for line in snapshot.splitlines():
            if not line.lstrip().startswith("{"):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("schema_version") != 1 or row.get("run_id") != run_id:
                continue
            pod_uid = row.get("pod_uid")
            if not isinstance(pod_uid, str) or not pod_uid:
                continue
            if row.get("event") == "shutdown_mode_applied" and pod_uid in original_pod_uids:
                mode = row.get("applied_mode")
                if isinstance(mode, str) and mode:
                    decisions.setdefault(
                        (pod_uid, mode),
                        PodObservation(pod_uid, "shutdown_mode_applied", observed_offset_ms, mode),
                    )
            if row.get("event") == "request_completed":
                request_id, status = row.get("request_id"), row.get("http_status")
                if not isinstance(request_id, str) or not request_id:
                    continue
                success = row.get("aborted") is False and type(status) is int and 200 <= status < 300
                completed[request_id] = completed.get(request_id, True) and success

    return ServiceEvidence(
        original_pod_uids,
        tuple(decisions.values()),
        frozenset(request_id for request_id, success in completed.items() if success),
    )
