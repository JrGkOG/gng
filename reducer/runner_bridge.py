"""Direct A <-> B replay bridges for BoundedReducer (A14, A15, B09, B12).

Provides:
1. `make_runner_replay_callable`: adapts any `run_phase(recipe, with_rollout, namespace)`
   coroutine into B's `runner.replay.load_recipe` + `runner.replay.replay`.
2. `local_http_replay_callable`: runs A's real `SampleServiceController` on localhost TCP with
   B's real `runner.traffic` + `runner.sample_service.collect_service_evidence` + `runner.replay`
   (zero mocks; useful for fast offline verification and CI).
3. `kind_replay_callable`: runs B's real `runner.replay` against A's pinned sample image on a
   real local `kind` cluster through the ClusterIP Service, creating a fresh UID-guarded
   `reduce-*` namespace per phase and observing rollouts via `runner.kube_rollout`.
4. `build_reproducible_failing_recipe`: builds a non-synthetic, `runner.replay.load_recipe`-valid
   failing recipe stamped with the real local image digest from `artifacts/image-digest.json`.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import io
import json
import os
import re
import time
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping

_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def _resolve_kube_target(
    kubeconfig: str | Path | None,
    context: str | None,
) -> tuple[Path, str]:
    """Resolve an explicit kubeconfig path and context for `service_via_relay`."""
    from kubernetes import config as k8s_config

    if kubeconfig is not None:
        config_path = Path(kubeconfig).expanduser()
    else:
        env_paths = [p for p in os.environ.get("KUBECONFIG", "").split(os.pathsep) if p]
        raw_path = env_paths[0] if env_paths else k8s_config.kube_config.KUBE_CONFIG_DEFAULT_LOCATION
        config_path = Path(raw_path).expanduser()

    if context is not None and context.strip():
        resolved_context = context.strip()
    else:
        _, active = k8s_config.list_kube_config_contexts(config_file=str(config_path))
        if not active or not active.get("name"):
            raise ValueError(f"no active kubeconfig context found in {config_path}")
        resolved_context = str(active["name"])
    return config_path, resolved_context


def load_image_digest(digest_file: str | Path = "artifacts/image-digest.json") -> str:
    """Read the real local image digest produced by `deploy/build_image.sh` (A01)."""
    path = Path(digest_file)
    data = json.loads(path.read_text(encoding="utf-8"))
    digest = str(data.get("image_digest") or "").strip()
    if not _DIGEST_RE.fullmatch(digest):
        raise ValueError(f"Invalid image_digest in {path}: {digest!r}")
    return digest


def build_reproducible_failing_recipe(
    *,
    image_digest: str,
    shutdown_mode: str = "prestop_sleep",
    profile: str = "long_requests",
    seed: int = 108,
    max_keepalive_connections: int = 0,
    synthetic: bool = False,
) -> dict[str, Any]:
    """Build a failing recipe that passes B's strict `runner.replay.load_recipe` validator.

    Under `prestop_sleep` (12 s sleep, no drain) or `none`, the 18 s and 20 s requests straddling
    shutdown are dropped (FAIL); under `sleep_then_drain` (12 s sleep + 25 s drain), all requests
    complete cleanly (PASS). Uses explicit non-pooled HTTP/1.1 settings by default to match B08's
    non-pooled pilot (`max_keepalive_connections=0`), or pooled when requested.
    """
    if not _DIGEST_RE.fullmatch(image_digest):
        raise ValueError(f"image_digest must match sha256:<64 hex>, got {image_digest!r}")
    if not synthetic and image_digest == "sha256:" + "0" * 64:
        raise ValueError("Non-synthetic recipes require a real image digest from deploy/build_image.sh")

    if profile == "long_requests":
        requests = [
            {"request_id": "req-0001", "offered_offset_ms": 0, "duration_ms": 3000},
            {"request_id": "req-0002", "offered_offset_ms": 200, "duration_ms": 4000},
            {"request_id": "req-0003", "offered_offset_ms": 500, "duration_ms": 18000},
            {"request_id": "req-0004", "offered_offset_ms": 800, "duration_ms": 20000},
            {"request_id": "req-0005", "offered_offset_ms": 1200, "duration_ms": 3500},
            {"request_id": "req-0006", "offered_offset_ms": 1600, "duration_ms": 2500},
            {"request_id": "req-0007", "offered_offset_ms": 2000, "duration_ms": 3000},
            {"request_id": "req-0008", "offered_offset_ms": 2400, "duration_ms": 2800},
        ]
        timeout_ms = 35000
    elif profile == "short_api":
        requests = [
            {"request_id": f"req-{i + 1:04d}", "offered_offset_ms": i * 250, "duration_ms": 300}
            for i in range(16)
        ]
        timeout_ms = 10000
    else:
        raise ValueError(f"Unsupported profile {profile!r}; expected 'long_requests' or 'short_api'")

    recipe: dict[str, Any] = {
        "schema_version": 1,
        "synthetic": synthetic,
        "profile": profile,
        "seed": seed,
        "image_digest": image_digest,
        "shutdown_mode": shutdown_mode,
        "termination_grace_seconds": 50,
        "prestop_sleep_seconds": 12,
        "drain_timeout_seconds": 25,
        "client_settings": {
            "http_version": "1.1",
            "concurrency": 8,
            "max_connections": 8,
            "max_keepalive_connections": max_keepalive_connections,
            "timeout_ms": timeout_ms,
        },
        "requests": requests,
        "rollout_offset_ms": 1000,
        "failure_predicate": "request_dropped",
    }
    # Validate immediately with B's real load_recipe when runner is importable.
    try:
        from runner.replay import load_recipe

        load_recipe(recipe)
    except ModuleNotFoundError:
        pass
    return recipe


def make_runner_replay_callable(
    run_phase_for_namespace: Callable[[Any, bool, str], Awaitable[Any]],
) -> Callable[[dict[str, Any], str], Awaitable[Any]]:
    """Wrap a namespace-aware `run_phase` coroutine in B's `runner.replay.load_recipe` + `replay`."""

    async def _replay(recipe_dict: dict[str, Any], namespace: str) -> Any:
        from runner.replay import load_recipe, replay

        parsed = load_recipe(recipe_dict)

        async def _phase(rec: Any, with_rollout: bool) -> Any:
            return await run_phase_for_namespace(rec, with_rollout, namespace)

        return await replay(parsed, _phase)

    return _replay


def local_http_replay_callable(
    *,
    time_scale: float = 1.0,
) -> Callable[[dict[str, Any], str], Awaitable[Any]]:
    """Real localhost HTTP/1.1 replay callable combining A's SampleServiceController and B's runner.

    Uses zero mocks: real aiohttp server, real httpx client via `runner.traffic`, real JSONL parsing
    via `runner.sample_service.collect_service_evidence`, and B's `runner.replay.replay`.
    Set `time_scale` < 1.0 (e.g. 0.02) only in unit tests to compress multi-second sleeps cleanly.
    """
    if time_scale <= 0 or time_scale > 1.0:
        raise ValueError(f"time_scale must be in (0, 1.0], got {time_scale}")

    async def _run_phase(recipe: Any, with_rollout: bool, namespace: str) -> Any:
        import httpx

        from runner.rehearsal import RehearsalEvidence, RolloutEvidence
        from runner.rollout import RolloutTiming
        from runner.sample_service import build_work_request, collect_service_evidence
        from runner.traffic import open_client, send_workload
        from runner.workload import PlannedRequest
        from sample_service.app import SampleServiceController
        from sample_service.config import RunContext, ServiceConfig
        from sample_service.evidence import EvidenceLogger

        phase_label = "rollout" if with_rollout else "baseline"
        run_id = f"{namespace}-{phase_label}"[:60].rstrip("-")
        pod_uid = f"local-{run_id}"
        log_buf = io.StringIO()

        scaled_sleep = round(recipe.prestop_sleep_seconds * time_scale, 4)
        scaled_drain = round(recipe.drain_timeout_seconds * time_scale, 4)

        cfg = ServiceConfig(
            host="127.0.0.1",
            port=0,
            pod_uid=pod_uid,
            pod_name=f"sample-{run_id}",
            namespace=namespace,
            run_id=run_id,
            identity=f"replay-{recipe.plan.profile.value}-{run_id}",
            workload_profile=recipe.plan.profile.value,
            run_context=RunContext.REPLAY,
            force_mode=recipe.shutdown_mode,
            force_prestop_sleep_seconds=scaled_sleep,
            force_drain_timeout_seconds=scaled_drain,
            exit_process_on_shutdown=False,
        )
        ctrl = SampleServiceController(cfg, evidence=EvidenceLogger(cfg, stream=log_buf))
        _, port = await ctrl.start()
        base_url = f"http://127.0.0.1:{port}"

        scaled_requests = tuple(
            PlannedRequest(
                request_id=r.request_id,
                offered_offset_ms=max(0, round(r.offered_offset_ms * time_scale)),
                duration_ms=max(1, round(r.duration_ms * time_scale)),
            )
            for r in recipe.plan.requests
        )

        try:
            async with open_client(recipe.client) as client:
                started_at = time.monotonic()

                if not with_rollout:
                    observations = await send_workload(
                        client,
                        scaled_requests,
                        concurrency=recipe.client.concurrency,
                        started_at=started_at,
                        build_request=lambda c, r: build_work_request(c, base_url, r),
                    )
                    return RehearsalEvidence(requests=observations, rollout=None)

                async def _trigger_local_rollout() -> RolloutTiming:
                    rollout_delay_s = max(0.0, (recipe.plan.rollout_offset_ms * time_scale) / 1000.0)
                    await asyncio.sleep(rollout_delay_s)
                    patch_ack_ms = max(0, round((time.monotonic() - started_at) * 1000))
                    async with httpx.AsyncClient(base_url=base_url, timeout=max(5.0, scaled_sleep + 5.0)) as hook_client:
                        await hook_client.get("/lifecycle/prestop")
                    deploy_complete_ms = max(patch_ack_ms, round((time.monotonic() - started_at) * 1000))
                    await ctrl.handle_sigterm()
                    guardrail_complete_ms = max(deploy_complete_ms, round((time.monotonic() - started_at) * 1000))
                    return RolloutTiming(
                        patch_ack_offset_ms=patch_ack_ms,
                        deployment_complete_offset_ms=deploy_complete_ms,
                        guardrail_complete_offset_ms=guardrail_complete_ms,
                    )

                observations, timing = await asyncio.gather(
                    send_workload(
                        client,
                        scaled_requests,
                        concurrency=recipe.client.concurrency,
                        started_at=started_at,
                        build_request=lambda c, r: build_work_request(c, base_url, r),
                    ),
                    _trigger_local_rollout(),
                )
        finally:
            await ctrl.cleanup()

        observed_ms = max(0, round((time.monotonic() - started_at) * 1000))
        service_ev = collect_service_evidence(
            [(observed_ms, log_buf.getvalue())],
            run_id=run_id,
            original_pod_uids=frozenset({pod_uid}),
        )
        rollout_ev = RolloutEvidence(events=service_ev.shutdown_events, timing=timing)
        return RehearsalEvidence(requests=observations, rollout=rollout_ev)

    return make_runner_replay_callable(_run_phase)


@asynccontextmanager
async def _reducer_namespace(
    core: Any,
    name: str,
    *,
    cleanup_timeout_seconds: float = 90.0,
) -> AsyncIterator[str]:
    """Create a fresh reducer namespace (`reduce-*`) and delete only the UID created here.

    Note: B's `runner.namespace.rehearsal_namespace` restricts names to `lane-1..4` for scored
    runs, whereas A14 requires unique fresh namespaces per reducer replay across `reduce-1..3`.
    """
    from kubernetes import client as k8s_client
    from kubernetes.client.exceptions import ApiException

    from deploy.manifests import build_namespace_manifest, validate_dns_label

    validate_dns_label(name, "namespace")
    if cleanup_timeout_seconds <= 0:
        raise ValueError("cleanup_timeout_seconds must be positive")

    body = build_namespace_manifest(name, lane_role="reducer")
    creation = asyncio.create_task(
        asyncio.to_thread(core.create_namespace, body=body, _request_timeout=5)
    )
    created = None
    try:
        created = await asyncio.shield(creation)
        yield name
    finally:
        if created is None and not creation.cancelled():
            created = await creation
        if created is not None:
            uid = getattr(getattr(created, "metadata", None), "uid", None)
            delete_opts = (
                k8s_client.V1DeleteOptions(preconditions=k8s_client.V1Preconditions(uid=uid))
                if uid
                else None
            )
            try:
                await asyncio.to_thread(
                    core.delete_namespace,
                    name,
                    body=delete_opts,
                    _request_timeout=5,
                )
            except ApiException as error:
                if error.status != 404:
                    raise
            deadline = time.monotonic() + cleanup_timeout_seconds
            while time.monotonic() < deadline:
                try:
                    current = await asyncio.to_thread(core.read_namespace, name, _request_timeout=5)
                except ApiException as error:
                    if error.status != 404:
                        raise
                    break
                if uid and getattr(getattr(current, "metadata", None), "uid", None) != uid:
                    break
                await asyncio.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
            else:
                raise TimeoutError(f"reducer namespace cleanup did not complete: {name}")


def kind_replay_callable(
    *,
    image_name: str = "dr-doom-sample:local",
    kubeconfig: str | None = None,
    context: str | None = None,
) -> Callable[[dict[str, Any], str], Awaitable[Any]]:
    """Live local `kind` replay callable using A's DeploymentAdapter and B's runner.replay (A14/A15/B12).

    Each phase (`baseline` then `rollout`) runs in its own fresh `reduce-*` namespace with
    UID-guarded teardown and sends HTTP/1.1 workload through `runner.kind_service.service_via_relay`
    so traffic dispatch (`runner.traffic.send_workload`) and rollout observation
    (`runner.kube_rollout.observe_rollout`) share the exact same monotonic `started_at` clock
    while every TCP connection still traverses the in-cluster ClusterIP Service.
    """

    async def _run_phase(recipe: Any, with_rollout: bool, namespace: str) -> Any:
        from kubernetes import client as k8s_client, config as k8s_config

        from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter
        from runner.endpoints import EndpointObserver
        from runner.kind_service import service_via_relay
        from runner.kube_rollout import observe_rollout
        from runner.rehearsal import RehearsalEvidence, RolloutEvidence, rehearse
        from runner.sample_service import PodLogCapture, build_work_request
        from runner.traffic import open_client

        config_path, resolved_context = _resolve_kube_target(kubeconfig, context)

        phase_suffix = "r" if with_rollout else "b"
        phase_ns = f"{namespace[:59].rstrip('-')}-{phase_suffix}"
        tail = re.sub(r"[^a-z0-9-]+", "-", namespace[-12:].lower()).strip("-") or "run"
        run_id = f"rep-{phase_suffix}-{tail}"[:40].strip("-")

        max_req_end_s = max(
            (r.offered_offset_ms + r.duration_ms for r in recipe.plan.requests), default=1000
        ) / 1000.0
        deadline_seconds = max(
            90.0,
            max_req_end_s
            + recipe.client.timeout_ms / 1000.0
            + float(recipe.termination_grace_seconds)
            + 20.0,
        )

        with k8s_config.new_client_from_config(
            config_file=str(config_path), context=resolved_context
        ) as api:
            core = k8s_client.CoreV1Api(api)
            apps = k8s_client.AppsV1Api(api)
            discovery = k8s_client.DiscoveryV1Api(api)
            deployer = KubernetesDeploymentAdapter(core_v1=core, apps_v1=apps, env_file=None)

            async with _reducer_namespace(core, phase_ns, cleanup_timeout_seconds=90):
                deploy_task = asyncio.create_task(
                    asyncio.to_thread(
                        deployer.deploy,
                        DeploymentRequest(
                            run_id=run_id,
                            namespace=phase_ns,
                            identity=f"replay-{recipe.plan.profile.value}-{run_id}",
                            traits={
                                "workload_profile": recipe.plan.profile.value,
                                "traffic": "simulated",
                            },
                            pinned_image=image_name,
                            image_digest=recipe.image_digest,
                            run_context="replay",
                            inject_flagsmith_secret=False,
                            force_mode=recipe.shutdown_mode,
                            force_prestop_sleep_seconds=float(recipe.prestop_sleep_seconds),
                            force_drain_timeout_seconds=float(recipe.drain_timeout_seconds),
                        ),
                        ready_timeout_seconds=120,
                    )
                )
                try:
                    target = await asyncio.shield(deploy_task)
                except asyncio.CancelledError:
                    await deploy_task
                    raise

                old_uids = frozenset(target.pod_uids)
                selector = f"dr-doom.io/run-id={run_id}"
                capture: PodLogCapture | None = None

                async def _rollout(started_at: float) -> RolloutEvidence:
                    nonlocal capture
                    capture = PodLogCapture(core, phase_ns, started_at)
                    return await observe_rollout(
                        apps,
                        core,
                        namespace=phase_ns,
                        deployment=target.deployment_name,
                        pod_selector=selector,
                        started_at=started_at,
                        observation_timeout_seconds=float(recipe.termination_grace_seconds + 30),
                        capture_logs=capture.capture,
                        endpoints=EndpointObserver(discovery, phase_ns, target.service_name),
                    )

                async with service_via_relay(
                    core,
                    kubeconfig=config_path,
                    context=resolved_context,
                    namespace=phase_ns,
                    image=image_name,
                    service_url=target.service_target,
                    service_port=target.service_port,
                ) as url, open_client(recipe.client) as http:
                    evidence = await rehearse(
                        recipe.plan,
                        recipe.client,
                        http,
                        build_request=lambda session, row: build_work_request(session, url, row),
                        rollout=_rollout if with_rollout else None,
                        deadline_seconds=deadline_seconds,
                    )

                if with_rollout and evidence.rollout is not None and capture is not None:
                    pods = await asyncio.to_thread(
                        core.list_namespaced_pod,
                        phase_ns,
                        label_selector=selector,
                        _request_timeout=5,
                    )
                    await capture.capture(p.metadata.name for p in pods.items)
                    service_ev = capture.evidence(run_id, old_uids)
                    merged_events = tuple(
                        sorted(
                            evidence.rollout.events + service_ev.shutdown_events,
                            key=lambda e: e.offset_ms,
                        )
                    )
                    evidence = RehearsalEvidence(
                        requests=evidence.requests,
                        rollout=RolloutEvidence(
                            events=merged_events, timing=evidence.rollout.timing
                        ),
                    )

                return evidence

    return make_runner_replay_callable(_run_phase)
