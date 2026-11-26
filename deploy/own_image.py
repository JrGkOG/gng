"""Optional own-image adapter for local kind replay after core gates pass (A13).

Scope disclaimer (A13, P5, P6):
Core experiment and exported CI regression coverage remain strictly scoped to the Dr Doom
`sample_service` image. This optional adapter allows local users to replay a workload recipe
against their own container image on local kind ONLY when an explicit HTTP readiness and
graceful shutdown contract is declared.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from deploy.constants import (
    DEFAULT_SERVICE_PORT,
    DEFAULT_TERMINATION_GRACE_SECONDS,
    SCORED_MAX_SURGE,
    SCORED_MAX_UNAVAILABLE,
    SCORED_REPLICAS,
)
from deploy.manifests import validate_dns_label

CORE_COVERAGE_DISCLAIMER = (
    "Optional local own-image replay only (A13). Core experiment results and CI regression "
    "coverage apply strictly to the Dr Doom sample_service image."
)


@dataclass(frozen=True)
class OwnImageContract:
    """Explicit readiness and shutdown contract required for user-supplied local images (A13)."""

    image: str
    container_port: int = 8080
    readiness_path: str = "/readyz"
    work_path: str = "/"
    prestop_http_path: str | None = None
    prestop_exec_command: tuple[str, ...] | None = None
    handles_sigterm: bool = True
    termination_grace_seconds: int = DEFAULT_TERMINATION_GRACE_SECONDS
    image_pull_policy: str = "IfNotPresent"

    def validate(self) -> None:
        if not self.image or not self.image.strip():
            raise ValueError("User-supplied image reference must be non-empty")
        if not (1 <= self.container_port <= 65535):
            raise ValueError(f"container_port must be in 1..65535, got {self.container_port}")
        if not self.readiness_path.startswith("/"):
            raise ValueError(f"readiness_path must start with '/', got {self.readiness_path!r}")
        if not self.work_path.startswith("/"):
            raise ValueError(f"work_path must start with '/', got {self.work_path!r}")
        if not self.handles_sigterm:
            raise ValueError("OwnImageContract requires explicit SIGTERM handling acknowledgment")
        if self.prestop_http_path and self.prestop_exec_command:
            raise ValueError("Specify at most one of prestop_http_path or prestop_exec_command")
        if self.prestop_http_path and not self.prestop_http_path.startswith("/"):
            raise ValueError("prestop_http_path must start with '/'")
        if not (5 <= self.termination_grace_seconds <= 300):
            raise ValueError("termination_grace_seconds must be between 5 and 300 seconds")

    def to_metadata(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.prestop_exec_command is not None:
            payload["prestop_exec_command"] = list(self.prestop_exec_command)
        payload["coverage_scope"] = "user_supplied_image_optional"
        payload["core_regression_coverage"] = False
        payload["disclaimer"] = CORE_COVERAGE_DISCLAIMER
        return payload


def build_own_image_deployment_manifest(
    *,
    run_id: str,
    namespace: str,
    contract: OwnImageContract,
    rollout_nonce: str = "initial",
) -> dict[str, Any]:
    """Build local kind Deployment manifest for a user-supplied image (A13)."""
    validate_dns_label(run_id, "run_id")
    validate_dns_label(namespace, "namespace")
    contract.validate()

    labels = {
        "app.kubernetes.io/name": "dr-doom-own-image",
        "app.kubernetes.io/part-of": "dr-doom",
        "dr-doom.io/run-id": run_id,
        "dr-doom.io/coverage-scope": "optional-own-image",
    }

    container_spec: dict[str, Any] = {
        "name": "user-service",
        "image": contract.image,
        "imagePullPolicy": contract.image_pull_policy,
        "ports": [{"name": "http", "containerPort": contract.container_port, "protocol": "TCP"}],
        "readinessProbe": {
            "httpGet": {"path": contract.readiness_path, "port": contract.container_port},
            "initialDelaySeconds": 1,
            "periodSeconds": 1,
            "timeoutSeconds": 1,
            "failureThreshold": 2,
        },
    }

    if contract.prestop_http_path:
        container_spec["lifecycle"] = {
            "preStop": {"httpGet": {"path": contract.prestop_http_path, "port": contract.container_port}}
        }
    elif contract.prestop_exec_command:
        container_spec["lifecycle"] = {
            "preStop": {"exec": {"command": list(contract.prestop_exec_command)}}
        }

    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {
            "name": f"own-{run_id}"[:63].rstrip("-"),
            "namespace": namespace,
            "labels": labels,
            "annotations": {
                "dr-doom.io/disclaimer": CORE_COVERAGE_DISCLAIMER,
            },
        },
        "spec": {
            "replicas": SCORED_REPLICAS,
            "selector": {"matchLabels": labels},
            "strategy": {
                "type": "RollingUpdate",
                "rollingUpdate": {
                    "maxSurge": SCORED_MAX_SURGE,
                    "maxUnavailable": SCORED_MAX_UNAVAILABLE,
                },
            },
            "template": {
                "metadata": {
                    "labels": labels,
                    "annotations": {"dr-doom.io/rollout-nonce": rollout_nonce},
                },
                "spec": {
                    "terminationGracePeriodSeconds": contract.termination_grace_seconds,
                    "containers": [container_spec],
                },
            },
        },
    }


def build_own_image_service_manifest(
    *,
    run_id: str,
    namespace: str,
    contract: OwnImageContract,
) -> dict[str, Any]:
    validate_dns_label(run_id, "run_id")
    validate_dns_label(namespace, "namespace")
    contract.validate()
    labels = {
        "app.kubernetes.io/name": "dr-doom-own-image",
        "app.kubernetes.io/part-of": "dr-doom",
        "dr-doom.io/run-id": run_id,
        "dr-doom.io/coverage-scope": "optional-own-image",
    }
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {
            "name": f"own-svc-{run_id}"[:63].rstrip("-"),
            "namespace": namespace,
            "labels": labels,
        },
        "spec": {
            "type": "ClusterIP",
            "selector": labels,
            "ports": [
                {
                    "name": "http",
                    "port": DEFAULT_SERVICE_PORT,
                    "targetPort": contract.container_port,
                    "protocol": "TCP",
                }
            ],
        },
    }
