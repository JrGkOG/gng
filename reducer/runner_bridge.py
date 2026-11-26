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
import re
import time
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping

_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

_KIND_TRAFFIC_DRIVER = r'''
import asyncio, json, sys, time, aiohttp

URL = sys.argv[1]
SPEC = json.loads(sys.argv[2])
REQUESTS = SPEC["requests"]
CS = SPEC["client_settings"]
CONCURRENCY = int(CS["concurrency"])
MAX_CONNS = int(CS["max_connections"])
MAX_KA = int(CS["max_keepalive_connections"])
TIMEOUT_S = float(CS["timeout_ms"]) / 1000.0

async def main():
    sem = asyncio.Semaphore(CONCURRENCY)
    connector = (
        aiohttp.TCPConnector(force_close=False, limit=MAX_CONNS, keepalive_timeout=60)
        if MAX_KA > 0
        else aiohttp.TCPConnector(force_close=True, limit=MAX_CONNS)
    )
    async with aiohttp.ClientSession(connector=connector) as session:
        print(json.dumps({"event": "client_start"}), flush=True)
        t0 = time.monotonic()

        async def send_one(r):
            await asyncio.sleep(max(0.0, t0 + r["offered_offset_ms"] / 1000.0 - time.monotonic()))
            async with sem:
                sent = round((time.monotonic() - t0) * 1000)
                status = None
                err = None
                try:
                    # POST avoids aiohttp's silent retry on idempotent GET after a dropped socket.
                    async with session.post(
                        URL + "/work",
                        params={"duration_ms": r["duration_ms"]},
                        headers={"X-Request-ID": r["request_id"]},
                        timeout=aiohttp.ClientTimeout(total=TIMEOUT_S),
                    ) as resp:
                        await resp.read()
                        status = resp.status
                except asyncio.TimeoutError:
                    err = "timeout"
                except aiohttp.ClientConnectorError as exc:
                    msg = str(exc).lower()
                    err = "connection_refused" if "refused" in msg else "transport_error"
                except aiohttp.ServerDisconnectedError:
                    err = "connection_reset"
                except Exception:
                    err = "transport_error"
                done = round((time.monotonic() - t0) * 1000)
                print(
                    json.dumps(
                        {
                            "request_id": r["request_id"],
                            "status": status,
                            "error_kind": err,
                            "sent_offset_ms": sent,
                            "finished_offset_ms": done,
                        }
                    ),
                    flush=True,
                )

        await asyncio.gather(*(send_one(r) for r in REQUESTS))
    print(json.dumps({"event": "client_done"}), flush=True)

asyncio.run(main())
'''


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
    UID-guarded teardown and sends traffic from an in-cluster pod through the real ClusterIP Service.
    """

    async def _run_phase(recipe: Any, with_rollout: bool, namespace: str) -> Any:
        from kubernetes import client as k8s_client, config as k8s_config

        from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter
        from runner.endpoints import EndpointObserver
        from runner.evidence import RequestObservation, RequestOutcome
        from runner.kube_rollout import observe_rollout
        from runner.rehearsal import RehearsalEvidence, RolloutEvidence
        from runner.sample_service import PodLogCapture
        from runner.traffic import TimedObservation

        k8s_config.load_kube_config(config_file=kubeconfig, context=context)
        core = k8s_client.CoreV1Api()
        apps = k8s_client.AppsV1Api()
        discovery = k8s_client.DiscoveryV1Api()

        phase_suffix = "r" if with_rollout else "b"
        phase_ns = f"{namespace[:59].rstrip('-')}-{phase_suffix}"
        tail = re.sub(r"[^a-z0-9-]+", "-", namespace[-12:].lower()).strip("-") or "run"
        run_id = f"rep-{phase_suffix}-{tail}"[:40].strip("-")
        deployer = KubernetesDeploymentAdapter(core_v1=core, apps_v1=apps, env_file=None)

        spec_payload = json.dumps(
            {
                "requests": [
                    {
                        "request_id": r.request_id,
                        "offered_offset_ms": r.offered_offset_ms,
                        "duration_ms": r.duration_ms,
                    }
                    for r in recipe.plan.requests
                ],
                "client_settings": {
                    "concurrency": recipe.client.concurrency,
                    "max_connections": recipe.client.max_connections,
                    "max_keepalive_connections": recipe.client.max_keepalive_connections,
                    "timeout_ms": recipe.client.timeout_ms,
                },
            }
        )

        async with _reducer_namespace(core, phase_ns, cleanup_timeout_seconds=90):
            target = await asyncio.to_thread(
                deployer.deploy,
                DeploymentRequest(
                    run_id=run_id,
                    namespace=phase_ns,
                    identity=f"replay-{recipe.plan.profile.value}-{run_id}",
                    traits={"workload_profile": recipe.plan.profile.value, "traffic": "simulated"},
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
            old_uids = frozenset(target.pod_uids)
            selector = f"dr-doom.io/run-id={run_id}"
            client_name = f"driver-{run_id}"[:63].rstrip("-")

            await asyncio.to_thread(
                core.create_namespaced_pod,
                phase_ns,
                k8s_client.V1Pod(
                    metadata=k8s_client.V1ObjectMeta(
                        name=client_name, labels={"app.kubernetes.io/part-of": "dr-doom"}
                    ),
                    spec=k8s_client.V1PodSpec(
                        restart_policy="Never",
                        containers=[
                            k8s_client.V1Container(
                                name="driver",
                                image=image_name,
                                image_pull_policy="Never",
                                command=[
                                    "python",
                                    "-c",
                                    _KIND_TRAFFIC_DRIVER,
                                    target.service_target,
                                    spec_payload,
                                ],
                            )
                        ],
                    ),
                ),
            )

            # Wait until in-cluster traffic driver starts sending.
            start_deadline = time.monotonic() + 60.0
            while time.monotonic() < start_deadline:
                try:
                    log_text = await asyncio.to_thread(core.read_namespaced_pod_log, client_name, phase_ns)
                    if '"client_start"' in log_text:
                        break
                except k8s_client.ApiException:
                    pass
                await asyncio.sleep(0.2)
            started_at = time.monotonic()

            rollout_ev: RolloutEvidence | None = None
            capture = PodLogCapture(core, phase_ns, started_at)
            if with_rollout:
                await asyncio.sleep(max(0.0, recipe.plan.rollout_offset_ms / 1000.0))
                rollout_ev = await observe_rollout(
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

            # Wait for client pod to finish all scheduled requests.
            max_req_end_s = max(
                (r.offered_offset_ms + r.duration_ms for r in recipe.plan.requests), default=1000
            ) / 1000.0
            done_deadline = time.monotonic() + max(60.0, max_req_end_s + recipe.client.timeout_ms / 1000.0 + 15.0)
            client_rows: list[dict[str, Any]] = []
            while time.monotonic() < done_deadline:
                log_text = await asyncio.to_thread(core.read_namespaced_pod_log, client_name, phase_ns)
                if '"client_done"' in log_text:
                    for line in log_text.splitlines():
                        if not line.startswith("{"):
                            continue
                        row = json.loads(line)
                        if "request_id" in row:
                            client_rows.append(row)
                    break
                await asyncio.sleep(0.4)

            if with_rollout and rollout_ev is not None:
                pods = await asyncio.to_thread(core.list_namespaced_pod, phase_ns, label_selector=selector)
                await capture.capture(p.metadata.name for p in pods.items)
                service_ev = capture.evidence(run_id, old_uids)
                merged_events = tuple(
                    sorted(rollout_ev.events + service_ev.shutdown_events, key=lambda e: e.offset_ms)
                )
                rollout_ev = RolloutEvidence(events=merged_events, timing=rollout_ev.timing)

            timed_obs: list[TimedObservation] = []
            for row in client_rows:
                status = row.get("status")
                err = row.get("error_kind")
                ok = isinstance(status, int) and 200 <= status < 300 and not err
                obs = RequestObservation(
                    request_id=row["request_id"],
                    outcome=RequestOutcome.COMPLETED if ok else RequestOutcome.FAILED,
                    http_status=status,
                    error_kind=None if ok else (err or ("server_error" if (status or 0) >= 500 else "http_error")),
                    sent_offset_ms=row.get("sent_offset_ms"),
                    finished_offset_ms=row.get("finished_offset_ms"),
                )
                timed_obs.append(
                    TimedObservation(
                        result=obs,
                        sent_offset_ms=int(row.get("sent_offset_ms") or 0),
                        finished_offset_ms=int(row.get("finished_offset_ms") or 0),
                    )
                )

            return RehearsalEvidence(requests=tuple(timed_obs), rollout=rollout_ev)

    return make_runner_replay_callable(_run_phase)
