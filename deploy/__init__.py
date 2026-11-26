"""Kubernetes lifecycle manifests, runtime Secret injection, and A->B deployment adapter."""

from deploy.adapter import (
    DeploymentRequest,
    DeploymentTarget,
    KubernetesDeploymentAdapter,
    RolloutPatchResult,
    SyntheticDeploymentAdapter,
)
from deploy.constants import (
    DEFAULT_CLUSTER_NAME,
    DEFAULT_IMAGE_TAG,
    DEFAULT_TERMINATION_GRACE_SECONDS,
    DEMO_NAMESPACE,
    FLAGSMITH_SECRET_KEY,
    FLAGSMITH_SECRET_NAME,
    PINNED_KIND_NODE_IMAGE,
    REDUCER_LANES,
    SCORED_LANES,
    SCORED_MAX_SURGE,
    SCORED_MAX_UNAVAILABLE,
    SCORED_REPLICAS,
)
from deploy.manifests import (
    build_deployment_manifest,
    build_namespace_manifest,
    build_service_manifest,
    render_manifests_yaml,
)
from deploy.own_image import OwnImageContract, build_own_image_deployment_manifest

__all__ = [
    "DEFAULT_CLUSTER_NAME",
    "DEFAULT_IMAGE_TAG",
    "DEFAULT_TERMINATION_GRACE_SECONDS",
    "DEMO_NAMESPACE",
    "DeploymentRequest",
    "DeploymentTarget",
    "FLAGSMITH_SECRET_KEY",
    "FLAGSMITH_SECRET_NAME",
    "KubernetesDeploymentAdapter",
    "OwnImageContract",
    "PINNED_KIND_NODE_IMAGE",
    "REDUCER_LANES",
    "RolloutPatchResult",
    "SCORED_LANES",
    "SCORED_MAX_SURGE",
    "SCORED_MAX_UNAVAILABLE",
    "SCORED_REPLICAS",
    "SyntheticDeploymentAdapter",
    "build_deployment_manifest",
    "build_namespace_manifest",
    "build_own_image_deployment_manifest",
    "build_service_manifest",
    "render_manifests_yaml",
]
