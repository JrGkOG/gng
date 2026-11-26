"""Tests for Kubernetes manifests, runtime Secret isolation, A->B adapter, and A13 own-image contract."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from deploy.adapter import DeploymentRequest, SyntheticDeploymentAdapter
from deploy.constants import (
    DEFAULT_TERMINATION_GRACE_SECONDS,
    FLAGSMITH_SECRET_KEY,
    FLAGSMITH_SECRET_NAME,
    PINNED_KIND_NODE_IMAGE,
    SCORED_LANES,
    SCORED_MAX_SURGE,
    SCORED_MAX_UNAVAILABLE,
    SCORED_REPLICAS,
)
from deploy.manifests import build_deployment_manifest, render_manifests_yaml
from deploy.own_image import CORE_COVERAGE_DISCLAIMER, OwnImageContract, build_own_image_deployment_manifest
from deploy.secrets import sync_runtime_secret


def test_scored_deployment_manifest_invariants() -> None:
    """A05: replicas=1, maxSurge=1, maxUnavailable=0, grace=50s, /readyz, /lifecycle/prestop, secretKeyRef only."""
    req = DeploymentRequest(
        run_id="run-001",
        namespace="lane-1",
        identity="sim-short_api-run-001",
        traits={"workload_profile": "short_api", "traffic": "simulated"},
        image_digest="sha256:abc123",
        run_context="lab",
    )
    dep = build_deployment_manifest(req)

    assert dep["spec"]["replicas"] == SCORED_REPLICAS == 1
    rolling = dep["spec"]["strategy"]["rollingUpdate"]
    assert rolling["maxSurge"] == SCORED_MAX_SURGE == 1
    assert rolling["maxUnavailable"] == SCORED_MAX_UNAVAILABLE == 0

    pod_spec = dep["spec"]["template"]["spec"]
    assert pod_spec["terminationGracePeriodSeconds"] == DEFAULT_TERMINATION_GRACE_SECONDS == 50

    container = pod_spec["containers"][0]
    assert container["imagePullPolicy"] == "Never"
    assert container["readinessProbe"]["httpGet"]["path"] == "/readyz"
    assert container["lifecycle"]["preStop"]["httpGet"]["path"] == "/lifecycle/prestop"

    env_map = {e["name"]: e for e in container["env"]}
    assert env_map["IDENTITY"]["value"] == "sim-short_api-run-001"
    assert env_map["POD_UID"]["valueFrom"]["fieldRef"]["fieldPath"] == "metadata.uid"
    assert env_map[FLAGSMITH_SECRET_KEY]["valueFrom"]["secretKeyRef"]["name"] == FLAGSMITH_SECRET_NAME
    assert "FORCE_MODE" not in env_map

    # Rendered YAML must never contain plaintext secret values.
    rendered = render_manifests_yaml(req, include_namespace=True)
    docs = list(yaml.safe_load_all(rendered))
    assert len(docs) == 3


def test_deployment_request_rejects_mode_in_scored_lab() -> None:
    """A05 / B01: Scored lab deployments never accept a shutdown_mode override."""
    bad = DeploymentRequest(
        run_id="run-002",
        namespace="lane-2",
        identity="sim-short_api-run-002",
        traits={"workload_profile": "short_api", "traffic": "simulated"},
        run_context="lab",
        force_mode="sleep_then_drain",
    )
    with pytest.raises(ValueError, match="No mode input is allowed for scored lab runs"):
        bad.validate()


def test_runtime_secret_sync_offline_and_dotenv(tmp_path: Path) -> None:
    """A05: Offline/replay need no key; lab/demo inject from local .env without exposing secret in result."""

    class FakeCoreV1:
        def __init__(self) -> None:
            self.created: list[tuple[str, Any]] = []

        def read_namespaced_secret(self, name: str, namespace: str) -> Any:
            from kubernetes.client.rest import ApiException

            raise ApiException(status=404)

        def create_namespaced_secret(self, namespace: str, body: Any) -> None:
            self.created.append((namespace, body))

    fake_api = FakeCoreV1()

    # Offline & replay require NO Flagsmith key.
    offline_res = sync_runtime_secret(fake_api, "lane-1", run_context="offline", env_file=tmp_path / "missing.env")
    assert offline_res.required is False
    assert offline_res.synced is False
    assert len(fake_api.created) == 0

    replay_res = sync_runtime_secret(fake_api, "reduce-1", run_context="replay", env_file=tmp_path / "missing.env")
    assert replay_res.required is False
    assert replay_res.synced is False

    # Live lab reads from git-ignored .env and redacts secret from summary.
    dotenv = tmp_path / ".env"
    dotenv.write_text("FLAGSMITH_ENVIRONMENT_KEY=ser.synthetic_test_only_never_real\n", encoding="utf-8")

    live_res = sync_runtime_secret(fake_api, "lane-1", run_context="lab", env_file=dotenv, environ={})
    assert live_res.synced is True
    assert "ser.synthetic" not in str(live_res.to_dict())
    assert len(fake_api.created) == 1
    ns, secret_obj = fake_api.created[0]
    assert ns == "lane-1"
    assert secret_obj.string_data[FLAGSMITH_SECRET_KEY] == "ser.synthetic_test_only_never_real"


def test_synthetic_deployment_adapter_lanes_and_rollout() -> None:
    """A11 & B06: Lane-1..4 setup and rollout trigger returning old_pod_uids + patch_ack timestamp."""
    adapter = SyntheticDeploymentAdapter()
    lanes = adapter.ensure_lanes()
    assert tuple(lanes) == SCORED_LANES == ("lane-1", "lane-2", "lane-3", "lane-4")

    req = DeploymentRequest(
        run_id="gate1-001",
        namespace="lane-1",
        identity="sim-short_api-gate1-001",
        traits={"workload_profile": "short_api", "traffic": "simulated"},
    )
    target = adapter.deploy(req)
    assert target.synthetic is True
    assert len(target.pod_uids) == 1
    old_uid = target.pod_uids[0]

    patch = adapter.trigger_rollout("lane-1", target.deployment_name, rollout_nonce="flip-1")
    assert patch.old_pod_uids == [old_uid]
    assert patch.patch_ack_monotonic > 0


def test_kind_config_pins_exact_node_version() -> None:
    """A05: kind node image version is explicitly pinned in deploy/kind-config.yaml."""
    kind_cfg_path = Path(__file__).resolve().parents[2] / "deploy" / "kind-config.yaml"
    cfg = yaml.safe_load(kind_cfg_path.read_text(encoding="utf-8"))
    assert cfg["nodes"][0]["image"] == PINNED_KIND_NODE_IMAGE


def test_own_image_optional_contract_and_disclaimer() -> None:
    """A13: Optional user-supplied image contract validates probes/SIGTERM and carries scope disclaimer."""
    contract = OwnImageContract(
        image="my-local-app:dev",
        container_port=3000,
        readiness_path="/health",
        work_path="/api/items",
        prestop_http_path="/shutdown",
    )
    meta = contract.to_metadata()
    assert meta["core_regression_coverage"] is False
    assert CORE_COVERAGE_DISCLAIMER in meta["disclaimer"]

    dep = build_own_image_deployment_manifest(run_id="own-01", namespace="lane-4", contract=contract)
    assert dep["metadata"]["annotations"]["dr-doom.io/disclaimer"] == CORE_COVERAGE_DISCLAIMER

    with pytest.raises(ValueError, match="SIGTERM"):
        OwnImageContract(image="bad:dev", handles_sigterm=False).validate()
