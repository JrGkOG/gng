"""A -> B Deployment contract and Kubernetes orchestration adapter (A05, A11)."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

from deploy.constants import (
    DEFAULT_IMAGE_TAG,
    DEFAULT_SERVICE_PORT,
    DEFAULT_TERMINATION_GRACE_SECONDS,
    FLAGSMITH_SECRET_NAME,
    SCORED_LANES,
    SCORED_REPLICAS,
)
from deploy.manifests import (
    build_deployment_manifest,
    build_namespace_manifest,
    build_service_manifest,
    validate_dns_label,
)
from deploy.secrets import SecretSyncResult, sync_runtime_secret

VALID_RUN_CONTEXTS = frozenset({"lab", "demo", "offline", "replay"})
VALID_MODES = frozenset({"none", "prestop_sleep", "sleep_then_drain", "drain_then_exit"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class DeploymentRequest:
    """A -> B contract input: deploy identity/traits and pinned image into a lane namespace.

    Invariant (Page 2 / A05 / B01): No mode input is permitted for scored `lab` runs.
    """

    run_id: str
    namespace: str
    identity: str
    traits: Mapping[str, str]
    pinned_image: str = DEFAULT_IMAGE_TAG
    image_digest: str | None = None
    run_context: str = "lab"
    replicas: int = SCORED_REPLICAS
    termination_grace_seconds: int = DEFAULT_TERMINATION_GRACE_SECONDS
    image_pull_policy: str = "Never"
    inject_flagsmith_secret: bool = True
    secret_name: str = FLAGSMITH_SECRET_NAME

    # Only allowed when `run_context == "replay"` or `force_mode == "none"` in demo baseline.
    force_mode: str | None = None
    force_prestop_sleep_seconds: float | None = None
    force_drain_timeout_seconds: float | None = None

    @property
    def deployment_name(self) -> str:
        return f"sample-{self.run_id}"[:63].rstrip("-")

    @property
    def service_name(self) -> str:
        return f"svc-{self.run_id}"[:63].rstrip("-")

    def validate(self) -> None:
        validate_dns_label(self.run_id, "run_id")
        validate_dns_label(self.namespace, "namespace")
        if not self.identity or not self.identity.strip():
            raise ValueError("identity must be non-empty")
        if not self.pinned_image or not self.pinned_image.strip():
            raise ValueError("pinned_image must be non-empty")
        if self.run_context not in VALID_RUN_CONTEXTS:
            raise ValueError(f"run_context must be one of {sorted(VALID_RUN_CONTEXTS)}, got {self.run_context!r}")
        if self.replicas < 1:
            raise ValueError(f"replicas must be >= 1, got {self.replicas}")
        if self.termination_grace_seconds != DEFAULT_TERMINATION_GRACE_SECONDS:
            raise ValueError(
                f"terminationGracePeriodSeconds is frozen at {DEFAULT_TERMINATION_GRACE_SECONDS}s (A05), "
                f"got {self.termination_grace_seconds}"
            )
        if self.run_context == "lab" and self.replicas != SCORED_REPLICAS:
            raise ValueError(f"Scored lab runs require replicas={SCORED_REPLICAS} (A05), got {self.replicas}")
        if self.force_mode is not None and self.force_mode != "":
            if self.force_mode not in VALID_MODES:
                raise ValueError(f"Invalid force_mode {self.force_mode!r}")
            if self.run_context == "lab":
                raise ValueError(
                    "No mode input is allowed for scored lab runs (A05/A09): remove force_mode."
                )
            if self.run_context != "replay" and self.force_mode != "none":
                raise ValueError(
                    f"force_mode={self.force_mode!r} is only permitted in 'replay' context or 'none' demo baseline."
                )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["traits"] = dict(self.traits)
        return payload


@dataclass(frozen=True)
class DeploymentTarget:
    """A -> B contract output: resource names, active pod UIDs, and service endpoint target."""

    schema_version: int
    synthetic: bool
    run_id: str
    namespace: str
    deployment_name: str
    service_name: str
    pod_uids: list[str]
    service_target: str
    service_port: int
    pinned_image: str
    image_digest: str | None
    termination_grace_seconds: int
    deployed_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RolloutPatchResult:
    """Returned when triggering a graceful rollout so B can start the 60s guardrail clock (B06)."""

    namespace: str
    deployment_name: str
    rollout_nonce: str
    old_pod_uids: list[str]
    patch_ack_utc: str
    patch_ack_monotonic: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_evidence_line(line: Any) -> dict[str, Any] | None:
    """Parse one sample_service JSONL evidence line; None for anything else."""
    text = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
    text = text.strip()
    if not text.startswith("{"):
        return None
    try:
        record = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(record, dict) and "event" in record and "pod_uid" in record:
        return record
    return None


def _pod_is_ready(pod: Any) -> bool:
    if getattr(pod.metadata, "deletion_timestamp", None) is not None:
        return False
    conditions = getattr(pod.status, "conditions", None) or []
    for cond in conditions:
        if getattr(cond, "type", None) == "Ready" and getattr(cond, "status", None) == "True":
            return True
    return False


class KubernetesDeploymentAdapter:
    """Live Kubernetes/kind deployment adapter using the official kubernetes Python client (A05, A11)."""

    def __init__(
        self,
        *,
        kubeconfig: str | None = None,
        context: str | None = None,
        env_file: str | Path | None = ".env",
        core_v1: Any = None,
        apps_v1: Any = None,
    ) -> None:
        self._env_file = env_file
        if core_v1 is not None and apps_v1 is not None:
            self.core_v1 = core_v1
            self.apps_v1 = apps_v1
        else:
            from kubernetes import client, config

            config.load_kube_config(config_file=kubeconfig, context=context)
            self.core_v1 = client.CoreV1Api()
            self.apps_v1 = client.AppsV1Api()

    def ensure_namespace(self, namespace: str, *, lane_role: str = "scored") -> dict[str, Any]:
        from kubernetes.client.rest import ApiException

        body = build_namespace_manifest(namespace, lane_role=lane_role)
        try:
            self.core_v1.read_namespace(name=namespace)
        except ApiException as exc:
            if exc.status == 404:
                self.core_v1.create_namespace(body=body)
            else:
                raise
        return body

    def ensure_lanes(self, lanes: tuple[str, ...] = SCORED_LANES) -> list[str]:
        """Ensure namespaces exist for lane-1 through lane-4 (A11). Manual use only.

        Do NOT call this before B's runner: `runner.namespace.rehearsal_namespace` creates a fresh
        lane-N per rehearsal, deletes it afterwards, and fails with 409 if it already exists.
        `deploy()` creates the namespace (and the Flagsmith Secret) itself when needed.
        """
        for lane in lanes:
            self.ensure_namespace(lane, lane_role="scored")
        return list(lanes)

    def list_pod_uids(self, namespace: str, run_id: str, *, ready_only: bool = False) -> list[str]:
        selector = f"dr-doom.io/run-id={run_id}"
        pods = self.core_v1.list_namespaced_pod(namespace=namespace, label_selector=selector).items
        uids: list[str] = []
        for pod in pods:
            if getattr(pod.metadata, "deletion_timestamp", None) is not None:
                continue
            if ready_only and not _pod_is_ready(pod):
                continue
            if pod.metadata and pod.metadata.uid:
                uids.append(pod.metadata.uid)
        return sorted(uids)

    def wait_for_ready_pods(
        self,
        namespace: str,
        run_id: str,
        *,
        expected_replicas: int = 1,
        timeout_seconds: float = 60.0,
        poll_interval_seconds: float = 0.5,
    ) -> list[str]:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            ready_uids = self.list_pod_uids(namespace, run_id, ready_only=True)
            if len(ready_uids) >= expected_replicas:
                return ready_uids
            time.sleep(poll_interval_seconds)
        raise TimeoutError(
            f"Timed out after {timeout_seconds}s waiting for {expected_replicas} Ready pod(s) "
            f"for run_id={run_id!r} in namespace={namespace!r}"
        )

    def deploy(
        self,
        request: DeploymentRequest,
        *,
        offline_fixture_path: str | Path | None = None,
        ready_timeout_seconds: float = 60.0,
    ) -> DeploymentTarget:
        """Create namespace, optional runtime Secret/offline ConfigMap, Deployment, and Service."""
        from kubernetes import client
        from kubernetes.client.rest import ApiException

        request.validate()
        self.ensure_namespace(request.namespace, lane_role=request.run_context)

        if request.inject_flagsmith_secret:
            sync_runtime_secret(
                self.core_v1,
                request.namespace,
                run_context=request.run_context,
                env_file=self._env_file,
                secret_name=request.secret_name,
            )

        offline_cm_name: str | None = None
        if offline_fixture_path is not None:
            offline_cm_name = f"offline-policy-{request.run_id}"[:63].rstrip("-")
            fixture_text = Path(offline_fixture_path).read_text(encoding="utf-8")
            cm_body = client.V1ConfigMap(
                api_version="v1",
                kind="ConfigMap",
                metadata=client.V1ObjectMeta(name=offline_cm_name, namespace=request.namespace),
                data={"offline-policy.json": fixture_text},
            )
            try:
                self.core_v1.read_namespaced_config_map(name=offline_cm_name, namespace=request.namespace)
                self.core_v1.replace_namespaced_config_map(
                    name=offline_cm_name, namespace=request.namespace, body=cm_body
                )
            except ApiException as exc:
                if exc.status == 404:
                    self.core_v1.create_namespaced_config_map(namespace=request.namespace, body=cm_body)
                else:
                    raise

        deploy_manifest = build_deployment_manifest(
            request,
            rollout_nonce="initial",
            offline_configmap_name=offline_cm_name,
        )
        svc_manifest = build_service_manifest(request)

        try:
            self.apps_v1.read_namespaced_deployment(name=request.deployment_name, namespace=request.namespace)
            self.apps_v1.replace_namespaced_deployment(
                name=request.deployment_name, namespace=request.namespace, body=deploy_manifest
            )
        except ApiException as exc:
            if exc.status == 404:
                self.apps_v1.create_namespaced_deployment(namespace=request.namespace, body=deploy_manifest)
            else:
                raise

        try:
            self.core_v1.read_namespaced_service(name=request.service_name, namespace=request.namespace)
        except ApiException as exc:
            if exc.status == 404:
                self.core_v1.create_namespaced_service(namespace=request.namespace, body=svc_manifest)
            else:
                raise

        pod_uids = self.wait_for_ready_pods(
            request.namespace,
            request.run_id,
            expected_replicas=request.replicas,
            timeout_seconds=ready_timeout_seconds,
        )
        service_target = f"http://{request.service_name}.{request.namespace}.svc.cluster.local"
        return DeploymentTarget(
            schema_version=1,
            synthetic=False,
            run_id=request.run_id,
            namespace=request.namespace,
            deployment_name=request.deployment_name,
            service_name=request.service_name,
            pod_uids=pod_uids,
            service_target=service_target,
            service_port=DEFAULT_SERVICE_PORT,
            pinned_image=request.pinned_image,
            image_digest=request.image_digest,
            termination_grace_seconds=request.termination_grace_seconds,
            deployed_at_utc=_utc_now(),
        )

    def trigger_rollout(
        self,
        namespace: str,
        deployment_name: str,
        *,
        run_id: str | None = None,
        rollout_nonce: str | None = None,
    ) -> RolloutPatchResult:
        """Trigger a graceful RollingUpdate without rebuilding the image or passing a mode (B06)."""
        nonce = rollout_nonce or f"rollout-{uuid.uuid4().hex[:10]}"
        inferred_run_id = run_id or deployment_name.removeprefix("sample-")
        old_uids = self.list_pod_uids(namespace, inferred_run_id, ready_only=False)
        patch_body = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {
                            "dr-doom.io/rollout-nonce": nonce,
                        }
                    }
                }
            }
        }
        self.apps_v1.patch_namespaced_deployment(
            name=deployment_name,
            namespace=namespace,
            body=patch_body,
        )
        ack_mono = time.monotonic()
        ack_utc = _utc_now()
        return RolloutPatchResult(
            namespace=namespace,
            deployment_name=deployment_name,
            rollout_nonce=nonce,
            old_pod_uids=old_uids,
            patch_ack_utc=ack_utc,
            patch_ack_monotonic=ack_mono,
        )

    def get_pod_logs(self, namespace: str, pod_name: str) -> str:
        """One-shot read. Only works while the pod still exists; use follow_pod_evidence for old pods."""
        return str(self.core_v1.read_namespaced_pod_log(name=pod_name, namespace=namespace))

    def pod_names_by_uid(self, namespace: str, run_id: str) -> dict[str, str]:
        """Map pod UID -> pod name for a run (log APIs take names; the contract hands out UIDs)."""
        selector = f"dr-doom.io/run-id={run_id}"
        pods = self.core_v1.list_namespaced_pod(namespace=namespace, label_selector=selector).items
        return {p.metadata.uid: p.metadata.name for p in pods if p.metadata and p.metadata.uid}

    def follow_pod_evidence(self, namespace: str, pod_name: str) -> Iterator[dict[str, Any]]:
        """Yield the pod's JSONL evidence records as they are written, until the container exits.

        Start following as soon as the pod is Ready and keep the stream open through shutdown.
        When Kubernetes deletes an old pod after a rollout its logs are gone: a later
        `get_pod_logs` returns 404, so the shutdown evidence (shutdown_mode_applied,
        request_completed, process_exiting) is lost unless it was followed live.

        Blocking: from async code run it in a thread (e.g. `asyncio.to_thread` over a consumer).
        Non-JSON lines (such as C's `policy_decision ...` lines on stderr) are skipped.
        """
        from kubernetes import watch

        stream = watch.Watch().stream(
            self.core_v1.read_namespaced_pod_log,
            name=pod_name,
            namespace=namespace,
            container="sample-service",
            follow=True,
        )
        for line in stream:
            record = _parse_evidence_line(line)
            if record is not None:
                yield record

    def cleanup_run(self, namespace: str, run_id: str) -> None:
        """Delete Deployment, Service, and any offline ConfigMap for a completed run."""
        from kubernetes.client.rest import ApiException

        dep_name = f"sample-{run_id}"[:63].rstrip("-")
        svc_name = f"svc-{run_id}"[:63].rstrip("-")
        cm_name = f"offline-policy-{run_id}"[:63].rstrip("-")

        for fn, name in (
            (self.apps_v1.delete_namespaced_deployment, dep_name),
            (self.core_v1.delete_namespaced_service, svc_name),
            (self.core_v1.delete_namespaced_config_map, cm_name),
        ):
            try:
                fn(name=name, namespace=namespace)
            except ApiException as exc:
                if exc.status != 404:
                    raise

    def delete_namespace(self, namespace: str) -> None:
        from kubernetes.client.rest import ApiException

        try:
            self.core_v1.delete_namespace(name=namespace)
        except ApiException as exc:
            if exc.status != 404:
                raise


class SyntheticDeploymentAdapter:
    """Deterministic in-memory A -> B deployment fixture adapter for parallel integration testing."""

    def __init__(self) -> None:
        self.namespaces: set[str] = set()
        self.deployments: dict[tuple[str, str], DeploymentTarget] = {}
        self.rollouts: list[RolloutPatchResult] = []

    def ensure_lanes(self, lanes: tuple[str, ...] = SCORED_LANES) -> list[str]:
        for lane in lanes:
            validate_dns_label(lane, "lane")
            self.namespaces.add(lane)
        return list(lanes)

    def deploy(self, request: DeploymentRequest) -> DeploymentTarget:
        request.validate()
        self.namespaces.add(request.namespace)
        pod_uid = f"synthetic-pod-{request.namespace}-{request.run_id}"
        target = DeploymentTarget(
            schema_version=1,
            synthetic=True,
            run_id=request.run_id,
            namespace=request.namespace,
            deployment_name=request.deployment_name,
            service_name=request.service_name,
            pod_uids=[pod_uid],
            service_target=f"http://{request.service_name}.{request.namespace}.svc.cluster.local",
            service_port=DEFAULT_SERVICE_PORT,
            pinned_image=request.pinned_image,
            image_digest=request.image_digest,
            termination_grace_seconds=request.termination_grace_seconds,
            deployed_at_utc="2026-11-26T07:00:00.000Z",
        )
        self.deployments[(request.namespace, request.deployment_name)] = target
        return target

    def trigger_rollout(
        self,
        namespace: str,
        deployment_name: str,
        *,
        rollout_nonce: str = "synthetic-rollout-1",
    ) -> RolloutPatchResult:
        existing = self.deployments.get((namespace, deployment_name))
        old_uids = list(existing.pod_uids) if existing else []
        new_uid = f"synthetic-pod-{namespace}-{rollout_nonce}"
        if existing:
            self.deployments[(namespace, deployment_name)] = DeploymentTarget(
                **{**existing.to_dict(), "pod_uids": [new_uid]}
            )
        result = RolloutPatchResult(
            namespace=namespace,
            deployment_name=deployment_name,
            rollout_nonce=rollout_nonce,
            old_pod_uids=old_uids,
            patch_ack_utc="2026-11-26T07:00:01.000Z",
            patch_ack_monotonic=time.monotonic(),
        )
        self.rollouts.append(result)
        return result


def _cli() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Render or dry-run Dr Doom A->B deployment contract.")
    parser.add_argument("--run-id", default="example-001")
    parser.add_argument("--namespace", default="lane-1")
    parser.add_argument("--identity", default="sim-short_api-example-001")
    parser.add_argument("--profile", default="short_api")
    parser.add_argument("--run-context", default="lab", choices=sorted(VALID_RUN_CONTEXTS))
    parser.add_argument("--image", default=DEFAULT_IMAGE_TAG)
    parser.add_argument("--synthetic-json", action="store_true", help="Emit synthetic DeploymentTarget JSON")
    args = parser.parse_args()

    req = DeploymentRequest(
        run_id=args.run_id,
        namespace=args.namespace,
        identity=args.identity,
        traits={"workload_profile": args.profile, "traffic": "simulated"},
        pinned_image=args.image,
        run_context=args.run_context,
    )
    if args.synthetic_json:
        target = SyntheticDeploymentAdapter().deploy(req)
        print(json.dumps(target.to_dict(), indent=2))
    else:
        from deploy.manifests import render_manifests_yaml

        print(render_manifests_yaml(req, include_namespace=True))


if __name__ == "__main__":
    _cli()
