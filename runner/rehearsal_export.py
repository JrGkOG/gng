"""Export offline rehearsal evidence using the dashboard's v1 contract."""

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import tempfile
from uuid import UUID

import yaml

from runner.evidence import RequestOutcome, reconcile_requests
from runner.profiles import ClientSettings
from runner.rehearsal import RolloutEvidence
from runner.replay import load_recipe
from runner.traffic import TimedObservation
from runner.workload import WorkloadPlan


PRESTOP_SECONDS = 12
DRAIN_SECONDS = 25


@dataclass
class RehearsalCapture:
    requests: dict[str, TimedObservation] = field(default_factory=dict)
    rollout: RolloutEvidence | None = None
    old_uids: tuple[str, ...] = ()

    def observe_request(self, request: TimedObservation) -> None:
        self.requests[request.result.request_id] = request

    def observe_rollout(self, rollout: RolloutEvidence) -> None:
        self.rollout = rollout


def atomic_write(path: Path, text: str) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".doom-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _pod_uid(observation: TimedObservation | None) -> str | None:
    # The sample supplies a UUID response header. Export nothing from other headers
    # or from a malformed response.
    if observation is None or observation.pod_uid is None:
        return None
    try:
        return str(UUID(observation.pod_uid))
    except ValueError:
        return None


def export_rehearsal(
    directory: Path, *, run_id: str, plan: WorkloadPlan, settings: ClientSettings,
    capture: RehearsalCapture, image: str, digest: str | None, mode: str, grace_seconds: int,
    context: str, errors: list[str],
) -> tuple[Path, str]:
    client = {"http_version": "1.1", **asdict(settings)}
    request_outcomes = reconcile_requests(
        (row.request_id for row in plan.requests),
        (row.result for row in capture.requests.values()),
    )
    requests = [
        {
            "request_id": planned.request_id,
            "offered_offset_ms": planned.offered_offset_ms,
            "planned_duration_ms": planned.duration_ms,
            "sent_offset_ms": outcome.sent_offset_ms,
            "finished_offset_ms": outcome.finished_offset_ms,
            "accepted_offset_ms": None,
            "outcome": outcome.outcome,
            "http_status": outcome.http_status,
            "error_kind": outcome.error_kind,
            "pod_uid": _pod_uid(capture.requests.get(planned.request_id)),
        }
        for planned, outcome in zip(plan.requests, request_outcomes, strict=True)
    ]
    rollout = {
        "old_pod_uids": list(capture.old_uids), "planned_offset_ms": plan.rollout_offset_ms,
        "patch_ack_offset_ms": None, "deployment_complete_offset_ms": None,
        "guardrail_complete_offset_ms": None,
    }
    pod_events = []
    timing = None
    if capture.rollout is not None:
        timing = capture.rollout.timing
        rollout.update(asdict(timing))
        pod_events = [asdict(event) for event in capture.rollout.events]

    errors = list(errors)
    if (timing is None or timing.deployment_complete_offset_ms is None
            or timing.guardrail_complete_offset_ms is None):
        errors.append("rollout_clocks_incomplete")
    if any(row.outcome is RequestOutcome.UNOBSERVED for row in request_outcomes):
        errors.append("request_observations_incomplete")
    applied = {row["pod_uid"] for row in pod_events
               if row["kind"] == "shutdown_mode_applied" and row["applied_mode"] == mode}
    mismatched = {row["pod_uid"] for row in pod_events if
                  row["kind"] == "shutdown_mode_fallback" or
                  (row["kind"] == "shutdown_mode_applied" and row["applied_mode"] != mode)}
    if not capture.old_uids or not set(capture.old_uids) <= applied or mismatched.intersection(capture.old_uids):
        errors.append("applied_mode_not_confirmed")
    ready = {row["pod_uid"] for row in pod_events if row["kind"] == "ready"}
    known_pods = set(capture.old_uids) | ready
    unverified_response = False
    for row in requests:
        if row["outcome"] != RequestOutcome.COMPLETED:
            continue
        observation = capture.requests[row["request_id"]]
        if not observation.request_id_matches or row["pod_uid"] not in known_pods:
            row["outcome"] = RequestOutcome.UNOBSERVED
            row["error_kind"] = "response_identity_unverified"
            unverified_response = True
    if unverified_response:
        errors.append("response_identity_unverified")
    if timing is not None and timing.guardrail_complete_offset_ms is not None:
        before = any(row["outcome"] == RequestOutcome.COMPLETED and row["pod_uid"] in capture.old_uids
                     and row["sent_offset_ms"] is not None
                     and row["sent_offset_ms"] < timing.patch_ack_offset_ms for row in requests)
        during = any(row["sent_offset_ms"] is not None
                     and timing.patch_ack_offset_ms <= row["sent_offset_ms"]
                     < timing.guardrail_complete_offset_ms for row in requests)
        after = any(row["outcome"] == RequestOutcome.COMPLETED and row["pod_uid"] in ready
                    and row["sent_offset_ms"] is not None
                    and row["sent_offset_ms"] >= timing.guardrail_complete_offset_ms
                    for row in requests)
        if not (before and during and after):
            errors.append("rollout_traffic_phases_incomplete")
    routed = {row["pod_uid"] for row in pod_events if row["kind"] == "endpoint_ready"}
    removed = {row["pod_uid"] for row in pod_events if row["kind"] == "endpoint_removed"}
    if not ready.intersection(routed) or not set(capture.old_uids) <= removed:
        errors.append("endpoint_handoff_incomplete")

    identity = f"sim-{plan.profile.value}-{run_id}"
    failed = [row for row in requests if row["outcome"] == RequestOutcome.FAILED]
    verdict = "inconclusive" if errors else "fail" if failed else "pass"
    artifacts = ["evidence.json"]
    # Replay's supported predicate is a dropped request. Qualify the observed
    # failure against the rollout window before exporting the observed plan.
    during_failure = timing is not None and timing.guardrail_complete_offset_ms is not None and any(
        row["error_kind"] in {"connection_reset", "connection_refused", "protocol_error", "transport_error", "timeout"}
        and row["sent_offset_ms"] is not None
        and row["sent_offset_ms"] <= timing.guardrail_complete_offset_ms
        and row["finished_offset_ms"] is not None
        and row["finished_offset_ms"] >= timing.patch_ack_offset_ms
        for row in failed
    )
    recipe_available = verdict == "fail" and during_failure and digest is not None
    if recipe_available:
        recipe = {
            "schema_version": 1, "synthetic": False, "profile": plan.profile.value,
            "seed": plan.seed, "image_digest": digest, "shutdown_mode": mode,
            "termination_grace_seconds": grace_seconds, "prestop_sleep_seconds": PRESTOP_SECONDS,
            "drain_timeout_seconds": DRAIN_SECONDS, "client_settings": client,
            "requests": [asdict(row) for row in plan.requests],
            "rollout_offset_ms": plan.rollout_offset_ms, "failure_predicate": "request_dropped",
        }
        load_recipe(recipe)
        atomic_write(directory / "recipe.yaml", yaml.safe_dump(recipe, sort_keys=False))
        artifacts.append("recipe.yaml")

    record = {
        "schema_version": 1, "synthetic": False, "run_id": run_id,
        "state": "error" if errors else "completed",
        "profile": plan.profile.value, "seed": plan.seed, "client_settings": client,
        "assignment": {"identity": identity, "assigned_mode": mode},
        "requests": requests, "pod_events": pod_events, "rollout": rollout,
        "errors": errors, "exclusions": ["offline_preset"], "artifacts": artifacts,
    }
    detail = {
        "schema_version": 1, "source": "offline", "run_id": run_id, "verdict": verdict,
        "mode_source": "preset", "image": image, "image_digest": digest, "kind_context": context,
        "termination_grace_seconds": grace_seconds, "prestop_sleep_seconds": PRESTOP_SECONDS,
        "drain_timeout_seconds": DRAIN_SECONDS, "traffic_path": "kind_cluster_ip",
        "pod_event_clock": "first_observed_on_runner", "recipe_available": recipe_available,
        "run_record": record,
    }
    atomic_write(directory / "evidence.json", json.dumps(detail, indent=2) + "\n")
    path = directory / f"run-record-{run_id}.json"
    atomic_write(path, json.dumps(record, indent=2) + "\n")
    return path, verdict
