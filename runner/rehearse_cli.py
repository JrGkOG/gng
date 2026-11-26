"""Run an offline rollout rehearsal on the bundled kind sample."""

import argparse
import asyncio
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter
from deploy.constants import DEFAULT_TERMINATION_GRACE_SECONDS
from runner.endpoints import EndpointObserver
from runner.kind_service import load_sample_image, local_kind_config, service_via_relay
from runner.kube_rollout import observe_rollout
from runner.namespace import rehearsal_namespace
from runner.profiles import ClientSettings, TrafficProfile
from runner.rehearsal import rehearse
from runner.rehearsal_export import DRAIN_SECONDS, PRESTOP_SECONDS, RehearsalCapture, export_rehearsal
from runner.sample_service import PodLogCapture, build_work_request
from runner.traffic import open_client
from runner.workload import plan_workload


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--context", required=True, help="Explicit local kind context")
    parser.add_argument("--profile", choices=tuple(TrafficProfile), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--image", required=True, help="Locally built bundled sample image")
    parser.add_argument("--out", type=Path, required=True, help="New directory for this run")
    parser.add_argument("--mode", choices=("none", "prestop_sleep", "sleep_then_drain", "drain_then_exit"),
                        default="sleep_then_drain", help="Offline preset shutdown strategy")


async def _run(args, config_path: Path, request: DeploymentRequest, plan, settings, capture) -> None:
    with config.new_client_from_config(config_file=str(config_path), context=args.context) as api:
        core = client.CoreV1Api(api)
        apps = client.AppsV1Api(api)
        discovery = client.DiscoveryV1Api(api)
        deployer = KubernetesDeploymentAdapter(core_v1=core, apps_v1=apps, env_file=None)
        async with rehearsal_namespace(core, request.namespace, cleanup_timeout_seconds=80):
            # Wait for the worker during cancellation so it cannot write into a
            # namespace after the owning task has begun to delete it.
            deployment = asyncio.create_task(asyncio.to_thread(deployer.deploy, request))
            try:
                target = await asyncio.shield(deployment)
            except asyncio.CancelledError:
                await deployment
                raise
            capture.old_uids = tuple(target.pod_uids)
            selector = f"dr-doom.io/run-id={request.run_id}"
            logs = None

            async def rollout(started_at):
                nonlocal logs
                logs = PodLogCapture(core, request.namespace, started_at)
                return await observe_rollout(
                    apps, core, namespace=request.namespace, deployment=target.deployment_name,
                    pod_selector=selector, started_at=started_at, observation_timeout_seconds=65,
                    capture_logs=logs.capture, endpoints=EndpointObserver(discovery, request.namespace,
                                                                          target.service_name),
                    observe=capture.observe_rollout,
                )

            async with service_via_relay(
                core, kubeconfig=config_path, context=args.context, namespace=request.namespace,
                image=args.image, service_url=target.service_target, service_port=target.service_port,
            ) as url, open_client(settings) as http:
                try:
                    await rehearse(
                        plan, settings, http, build_request=lambda session, row: build_work_request(session, url, row),
                        rollout=rollout, deadline_seconds=90,
                        observe_request=capture.observe_request,
                    )
                finally:
                    if logs is not None and capture.rollout is not None:
                        service = logs.evidence(request.run_id, frozenset(capture.old_uids))
                        events = sorted(capture.rollout.events + service.shutdown_events,
                                        key=lambda event: event.offset_ms)
                        capture.rollout = replace(capture.rollout, events=tuple(events))


def _error_code(error: BaseException) -> str:
    if isinstance(error, BaseExceptionGroup):
        return "+".join(sorted({_error_code(cause) for cause in error.exceptions}))
    if isinstance(error, ApiException):
        return f"kubernetes_http_{error.status}"
    return type(error).__name__


def _run_command(args: argparse.Namespace) -> int:
    profile = TrafficProfile(args.profile)
    count, interval = (64, 600) if profile is TrafficProfile.SHORT_API else (40, 1_000)
    plan = plan_workload(profile, seed=args.seed, request_count=count, request_interval_ms=interval,
                         rollout_window_ms=(1_750, 2_250))
    settings = ClientSettings(concurrency=24, max_connections=24, max_keepalive_connections=0,
                              timeout_ms=45_000)
    token = uuid4().hex[:12]
    run_id = f"offline-{token}"
    capture = RehearsalCapture()
    errors: list[str] = []
    with local_kind_config(args.context) as config_path:
        args.out.mkdir(parents=True, exist_ok=False)
        digest = ""
        try:
            digest = load_sample_image(args.context, args.image)
            request = DeploymentRequest(
                run_id=run_id, namespace=f"rehearse-{token}",
                identity=f"sim-{profile.value}-{run_id}",
                traits={"workload_profile": profile.value, "traffic": "simulated"},
                pinned_image=args.image, image_digest=digest, run_context="replay",
                inject_flagsmith_secret=False, force_mode=args.mode,
                force_prestop_sleep_seconds=PRESTOP_SECONDS, force_drain_timeout_seconds=DRAIN_SECONDS,
            )
            asyncio.run(_run(args, config_path, request, plan, settings, capture))
        except KeyboardInterrupt:
            errors.append("rehearsal_interrupted")
        except Exception as error:
            errors.append(f"rehearsal_error:{_error_code(error)}")
        path, verdict = export_rehearsal(
            args.out, run_id=run_id, plan=plan, settings=settings, capture=capture,
            image=args.image, digest=digest or None, mode=args.mode,
            grace_seconds=DEFAULT_TERMINATION_GRACE_SECONDS, context=args.context, errors=errors,
        )
    print(f"{verdict.upper()} (offline preset): {path}")
    return {"pass": 0, "fail": 1, "inconclusive": 2}[verdict]


def run_command(args: argparse.Namespace) -> int:
    try:
        return _run_command(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"doom rehearse: {error}", file=sys.stderr)
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(prog="doom rehearse", description=__doc__)
    add_arguments(parser)
    return run_command(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
