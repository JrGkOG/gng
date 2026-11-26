"""Kubernetes Deployment, Service, Namespace, and ConfigMap manifest builders (A05, A11)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import yaml

from deploy.constants import (
    DEFAULT_CONTAINER_PORT,
    DEFAULT_SERVICE_PORT,
    DEFAULT_TERMINATION_GRACE_SECONDS,
    FLAGSMITH_SECRET_KEY,
    FLAGSMITH_SECRET_NAME,
    SCORED_MAX_SURGE,
    SCORED_MAX_UNAVAILABLE,
    SCORED_REPLICAS,
)

if TYPE_CHECKING:
    from deploy.adapter import DeploymentRequest

_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$")


def validate_dns_label(value: str, field_name: str = "name") -> str:
    if not isinstance(value, str) or _DNS_LABEL_RE.fullmatch(value) is None:
        raise ValueError(f"{field_name} must be a valid RFC 1123 DNS label, got {value!r}")
    return value


def build_namespace_manifest(namespace: str, *, lane_role: str = "scored") -> dict[str, Any]:
    validate_dns_label(namespace, "namespace")
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": namespace,
            "labels": {
                "app.kubernetes.io/part-of": "dr-doom",
                "dr-doom.io/lane": namespace,
                "dr-doom.io/lane-role": lane_role,
            },
        },
    }


def build_deployment_manifest(
    request: "DeploymentRequest",
    *,
    rollout_nonce: str = "initial",
    offline_configmap_name: str | None = None,
) -> dict[str, Any]:
    """Build scored/demo/offline/replay Deployment manifest (A05).

    Enforces:
    - replicas: 1, maxSurge: 1, maxUnavailable: 0
    - explicit terminationGracePeriodSeconds: 50
    - HTTP readinessProbe (/readyz) and HTTP preStop hook (/lifecycle/prestop)
    - Downward API POD_UID, POD_NAME, NAMESPACE
    - No mode input for scored labs (`run_context == "lab"`).
    - Never embeds secret values in manifests.
    """
    request.validate()
    deploy_name = request.deployment_name
    labels = {
        "app.kubernetes.io/name": "dr-doom-sample",
        "app.kubernetes.io/part-of": "dr-doom",
        "dr-doom.io/run-id": request.run_id,
        "dr-doom.io/run-context": request.run_context,
    }

    workload_profile = request.traits.get("workload_profile", "short_api")
    traffic_label = request.traits.get("traffic", "simulated")

    env_vars: list[dict[str, Any]] = [
        {"name": "PORT", "value": str(DEFAULT_CONTAINER_PORT)},
        {"name": "RUN_ID", "value": request.run_id},
        {"name": "RUN_CONTEXT", "value": request.run_context},
        {"name": "IDENTITY", "value": request.identity},
        {"name": "WORKLOAD_PROFILE", "value": workload_profile},
        {"name": "TRAFFIC_LABEL", "value": traffic_label},
        {
            "name": "POD_UID",
            "valueFrom": {"fieldRef": {"apiVersion": "v1", "fieldPath": "metadata.uid"}},
        },
        {
            "name": "POD_NAME",
            "valueFrom": {"fieldRef": {"apiVersion": "v1", "fieldPath": "metadata.name"}},
        },
        {
            "name": "NAMESPACE",
            "valueFrom": {"fieldRef": {"apiVersion": "v1", "fieldPath": "metadata.namespace"}},
        },
    ]

    # Inject Secret reference ONLY when required (live lab/demo); never embed raw key value (A05).
    if request.inject_flagsmith_secret and request.run_context in {"lab", "demo"}:
        env_vars.append(
            {
                "name": FLAGSMITH_SECRET_KEY,
                "valueFrom": {
                    "secretKeyRef": {
                        "name": request.secret_name or FLAGSMITH_SECRET_NAME,
                        "key": FLAGSMITH_SECRET_KEY,
                        "optional": False,
                    }
                },
            }
        )

    # A09: FORCE_MODE only allowed for `none` demo baseline or explicit `replay` runs.
    if request.force_mode:
        env_vars.append({"name": "FORCE_MODE", "value": request.force_mode})
    if request.force_prestop_sleep_seconds is not None:
        env_vars.append(
            {"name": "FORCE_PRESTOP_SLEEP_SECONDS", "value": str(request.force_prestop_sleep_seconds)}
        )
    if request.force_drain_timeout_seconds is not None:
        env_vars.append(
            {"name": "FORCE_DRAIN_TIMEOUT_SECONDS", "value": str(request.force_drain_timeout_seconds)}
        )

    volumes: list[dict[str, Any]] = []
    volume_mounts: list[dict[str, Any]] = []
    if offline_configmap_name:
        # The ConfigMap holds a Flagsmith environment document, read by C's SDK adapter (A09).
        # OFFLINE_FIXTURE_PATH (A's dev-only JSON adapter) is never set in pods.
        env_vars.append(
            {"name": "FLAGSMITH_OFFLINE_ENVIRONMENT_FILE", "value": "/etc/dr-doom/offline-policy.json"}
        )
        volumes.append(
            {
                "name": "offline-policy",
                "configMap": {"name": offline_configmap_name},
            }
        )
        volume_mounts.append(
            {
                "name": "offline-policy",
                "mountPath": "/etc/dr-doom",
                "readOnly": True,
            }
        )

    container_spec: dict[str, Any] = {
        "name": "sample-service",
        "image": request.pinned_image,
        "imagePullPolicy": request.image_pull_policy,
        "ports": [{"name": "http", "containerPort": DEFAULT_CONTAINER_PORT, "protocol": "TCP"}],
        "env": env_vars,
        "startupProbe": {
            "httpGet": {"path": "/healthz", "port": DEFAULT_CONTAINER_PORT},
            "initialDelaySeconds": 1,
            "periodSeconds": 2,
            "timeoutSeconds": 2,
            "failureThreshold": 25,
        },
        "readinessProbe": {
            "httpGet": {"path": "/readyz", "port": DEFAULT_CONTAINER_PORT},
            "initialDelaySeconds": 1,
            "periodSeconds": 1,
            "timeoutSeconds": 1,
            "successThreshold": 1,
            "failureThreshold": 1,
        },
        "livenessProbe": {
            "httpGet": {"path": "/healthz", "port": DEFAULT_CONTAINER_PORT},
            "initialDelaySeconds": 2,
            "periodSeconds": 5,
            "timeoutSeconds": 2,
            "failureThreshold": 3,
        },
        "lifecycle": {
            "preStop": {
                "httpGet": {
                    "path": "/lifecycle/prestop",
                    "port": DEFAULT_CONTAINER_PORT,
                }
            }
        },
        "resources": {
            "requests": {"cpu": "100m", "memory": "128Mi"},
            "limits": {"cpu": "500m", "memory": "256Mi"},
        },
    }
    if volume_mounts:
        container_spec["volumeMounts"] = volume_mounts

    pod_spec: dict[str, Any] = {
        "terminationGracePeriodSeconds": request.termination_grace_seconds,
        "containers": [container_spec],
    }
    if volumes:
        pod_spec["volumes"] = volumes

    pod_annotations: dict[str, str] = {
        "dr-doom.io/rollout-nonce": rollout_nonce,
    }
    if request.image_digest:
        pod_annotations["dr-doom.io/image-digest"] = request.image_digest

    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {
            "name": deploy_name,
            "namespace": request.namespace,
            "labels": labels,
        },
        "spec": {
            "replicas": request.replicas,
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
                    "annotations": pod_annotations,
                },
                "spec": pod_spec,
            },
        },
    }


def build_service_manifest(request: "DeploymentRequest") -> dict[str, Any]:
    request.validate()
    labels = {
        "app.kubernetes.io/name": "dr-doom-sample",
        "app.kubernetes.io/part-of": "dr-doom",
        "dr-doom.io/run-id": request.run_id,
        "dr-doom.io/run-context": request.run_context,
    }
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {
            "name": request.service_name,
            "namespace": request.namespace,
            "labels": labels,
        },
        "spec": {
            "type": "ClusterIP",
            "selector": labels,
            "ports": [
                {
                    "name": "http",
                    "port": DEFAULT_SERVICE_PORT,
                    "targetPort": DEFAULT_CONTAINER_PORT,
                    "protocol": "TCP",
                }
            ],
        },
    }


def render_manifests_yaml(
    request: "DeploymentRequest",
    *,
    include_namespace: bool = False,
    rollout_nonce: str = "initial",
) -> str:
    docs: list[dict[str, Any]] = []
    if include_namespace:
        docs.append(build_namespace_manifest(request.namespace))
    docs.append(build_deployment_manifest(request, rollout_nonce=rollout_nonce))
    docs.append(build_service_manifest(request))
    return yaml.safe_dump_all(docs, sort_keys=False)
