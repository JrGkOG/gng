"""`doom compare` (#24): run the frozen C06 scored comparison on local kind, or report a campaign.

    doom compare run    --context kind-<name> --environment lab-short --profile short_api
                        --protocol c06-v1-fallback --image dr-doom-sample:local --campaign <dir> --runs N
    doom compare report --campaign <dir> [--json]

Flagsmith assigns every arm. This command never chooses or forces a mode. Exit codes: 0 every run
completed (or the report was written), 1 some runs errored or were canceled, 2 refused (configuration or
preflight). The key is read from the environment or the git-ignored .env and is never printed.
"""

import argparse
import asyncio
import json
import subprocess
import sys
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

import httpx

from experiments.compare_preflight import (
    active_experiment, check_environment_document, check_gate, fetch_environment_document, mode_problem,
)
from experiments.compare_protocol import ARMS, PROTOCOLS, FrozenProfile, allocate_seeds, frozen_profile, plan_runs
from experiments.compare_report import write_comparison
from experiments.compare_store import (
    Campaign, append_result, ledger_path, open_campaign, outbox_path, used_seeds, write_batch,
)
from runner.identity import LabIdentity, lab_identity
from runner.lanes import LaneResult
from runner.ledger import EvidenceLedger
from runner.profiles import ClientSettings, TrafficProfile
from runner.scored_run import FrozenRun, SampleTarget, build_frozen_batch, run_scored_batch
from runner.scoring import Publisher
from runner.traffic import open_client
from runner.workload import WorkloadPlan

ENV_FILE = Path(".env")
REHEARSAL_DEADLINE_SECONDS = 90
LANE_DEADLINE_SECONDS = 300  # deploy + rehearsal + namespace cleanup for one run
OBSERVATION_TIMEOUT_SECONDS = 65
NAMESPACE_CLEANUP_SECONDS = 80

PlanBuilder = Callable[[FrozenProfile, Sequence[int]], tuple[tuple[WorkloadPlan, ClientSettings], ...]]
Prepare = Callable[[str, LabIdentity], AbstractAsyncContextManager[SampleTarget]]


class Refused(ValueError):
    """A preflight or configuration refusal (exit 2)."""


def _result_row(run: FrozenRun, lane: LaneResult, assignments: dict[str, str]) -> dict:
    identity = lab_identity(run.plan.profile, run.run_id).identifier
    row = {"run_id": run.run_id, "identity": identity, "seed": run.plan.seed, "assigned_mode": assignments.get(identity),
           "eligible": False, "converted": False, "reason": None, "error": lane.error}
    if lane.result is not None:
        score = lane.result.score
        return row | {"status": "completed", "assigned_mode": lane.result.assigned_mode,
                      "eligible": score.eligible, "converted": score.converted, "reason": score.reason}
    return row | {"status": "canceled" if lane.canceled else "errored"}


async def run_campaign(
    root: Path, frozen: FrozenProfile, protocol: str, runs: int, *,
    assign: Callable[[LabIdentity], Awaitable[str]], enabled: Callable[[], Awaitable[bool]],
    publish: Publisher, prepare: Prepare, plan_builder: PlanBuilder = plan_runs,
    rehearsal_deadline_seconds: float = REHEARSAL_DEADLINE_SECONDS,
    lane_deadline_seconds: float = LANE_DEADLINE_SECONDS,
    client_factory: Callable[[ClientSettings], httpx.AsyncClient] = open_client,
) -> int:
    """Allocate seeds, persist the batch before launch, run it and record one row per run."""
    seeds = allocate_seeds(frozen, used_seeds(root), runs)
    batch = build_frozen_batch(protocol, plan_builder(frozen, seeds))
    write_batch(root, protocol, [(run.run_id, run.plan.seed) for run in batch.runs])
    assignments: dict[str, str] = {}

    async def record_assignment(identity: LabIdentity) -> str:
        mode = await assign(identity)
        assignments[identity.identifier] = mode
        return mode

    lanes = await run_scored_batch(
        batch, ledger=EvidenceLedger(ledger_path(root)), assign=record_assignment, prepare=prepare, enabled=enabled,
        publish=publish, rehearsal_deadline_seconds=rehearsal_deadline_seconds,
        lane_deadline_seconds=lane_deadline_seconds, client_factory=client_factory,
    )
    rows = [_result_row(run, lane, assignments) for run, lane in zip(batch.runs, lanes)]
    for row in rows:
        append_result(root, row)
    return 0 if all(row["status"] == "completed" for row in rows) else 1


def kube_prepare(*, core, apps, discovery, config_path: Path, context: str, image: str, digest: str) -> Prepare:
    """Deploy A's lab sample (runtime Secret, no forced mode) in the lane namespace; B observes it."""
    from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter
    from runner.kind_service import service_via_relay
    from runner.namespace import rehearsal_namespace
    from runner.sample_service import bind_sample_target

    deployer = KubernetesDeploymentAdapter(core_v1=core, apps_v1=apps, env_file=ENV_FILE)

    @asynccontextmanager
    async def prepare(namespace: str, identity: LabIdentity):
        run_id = identity.identifier.removeprefix(f"sim-{identity.profile.value}-")
        request = DeploymentRequest(
            run_id=run_id, namespace=namespace, identity=identity.identifier, traits=identity.traits,
            pinned_image=image, image_digest=digest, run_context="lab", inject_flagsmith_secret=True,
        )
        async with rehearsal_namespace(core, namespace, cleanup_timeout_seconds=NAMESPACE_CLEANUP_SECONDS):
            deployment = asyncio.create_task(asyncio.to_thread(deployer.deploy, request))
            try:
                target = await asyncio.shield(deployment)
            except asyncio.CancelledError:
                await deployment  # never leave a worker writing into a namespace being deleted
                raise
            async with service_via_relay(
                core, kubeconfig=config_path, context=context, namespace=namespace, image=image,
                service_url=target.service_target, service_port=target.service_port,
            ) as url:
                yield bind_sample_target(
                    apps=apps, core=core, namespace=namespace, deployment=target.deployment_name,
                    service=target.service_name, discovery=discovery, run_id=run_id,
                    original_pod_uids=frozenset(target.pod_uids), service_url=url,
                    observation_timeout_seconds=OBSERVATION_TIMEOUT_SECONDS,
                )

    return prepare


def add_arguments(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="compare_command", metavar="<run|report>", required=True)
    run = sub.add_parser("run", help="Run scored rehearsals into a campaign directory")
    run.add_argument("--context", required=True, help="Explicit local kind context (kind-*)")
    run.add_argument("--environment", required=True, help="Flagsmith environment the key must belong to")
    run.add_argument("--profile", choices=tuple(TrafficProfile), required=True)
    run.add_argument("--protocol", choices=sorted(PROTOCOLS), required=True)
    run.add_argument("--image", required=True, help="Locally built sample image")
    run.add_argument("--campaign", type=Path, required=True, help="Campaign directory (created or resumed)")
    run.add_argument("--runs", type=int, required=True, help="Runs in this batch")
    report = sub.add_parser("report", help="Summarise a campaign into comparison.json")
    report.add_argument("--campaign", type=Path, required=True)
    report.add_argument("--json", action="store_true", help="Print the report JSON")


def _report(args: argparse.Namespace) -> int:
    if not (args.campaign / "campaign.json").exists():
        raise Refused(f"no campaign at {args.campaign}")
    path = write_comparison(args.campaign)
    report = json.loads(path.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for mode, arm in report["arms"].items():
            print(f"{mode:18} assigned {arm['assigned']:4}  valid {arm['valid']:4}  "
                  f"conversions {arm['conversions']:4}  over 60 s {arm['over_60s']}")
        print(f"{report['verdict'].upper()}: {'; '.join(report['reasons']) or 'every arm at the floor'}")
        print(f"Report: {path}")
    return 0


def _preflight(args: argparse.Namespace, frozen: FrozenProfile):
    """Return the key, adapter and active experiment ID, or refuse the launch. Only names and values are printed."""
    from deploy.secrets import load_flagsmith_environment_key
    from flagsmith_integration.adapter import PolicyAdapter

    key, _source = load_flagsmith_environment_key(ENV_FILE)
    if not key:
        raise Refused("FLAGSMITH_ENVIRONMENT_KEY is not set in the environment or .env")
    document = fetch_environment_document(key)
    problems = check_environment_document(document, frozen)
    if problems:
        raise Refused("; ".join(problems))
    experiment_id, mode_state = active_experiment(document)
    if problem := mode_problem(mode_state):
        raise Refused(problem)
    adapter = PolicyAdapter.local(key)
    gate_problems = check_gate(adapter.rehearsals_enabled())
    if gate_problems:
        adapter.close()
        raise Refused("; ".join(gate_problems))
    return key, adapter, experiment_id


def _run(args: argparse.Namespace) -> int:
    from kubernetes import client, config

    from flagsmith_integration.conversions import ConversionPublisher
    from runner.kind_service import load_sample_image, local_kind_config
    from runner.lab_policy import LabPolicy

    frozen = frozen_profile(args.protocol, TrafficProfile(args.profile), environment=args.environment)
    if args.environment != frozen.environment:
        raise Refused(f"{frozen.profile.value} runs need environment {frozen.environment!r}, "
                      f"not {args.environment!r}")
    if args.runs < 1:
        raise Refused("--runs must be at least 1")
    key, adapter, experiment_id = _preflight(args, frozen)
    try:
        with local_kind_config(args.context) as config_path:
            digest = load_sample_image(args.context, args.image)
            root = args.campaign
            open_campaign(root, Campaign(args.protocol, frozen.environment, frozen.profile.value,
                                         args.image, digest, experiment_id=experiment_id))
            publisher = ConversionPublisher.from_env({"FLAGSMITH_ENVIRONMENT_KEY": key},
                                                     outbox_path=outbox_path(root))
            policy = LabPolicy(adapter, experiment_id=experiment_id, allowed_modes=ARMS)
            with config.new_client_from_config(config_file=str(config_path), context=args.context) as api:
                prepare = kube_prepare(
                    core=client.CoreV1Api(api), apps=client.AppsV1Api(api), discovery=client.DiscoveryV1Api(api),
                    config_path=config_path, context=args.context, image=args.image, digest=digest,
                )
                code = asyncio.run(run_campaign(
                    root, frozen, args.protocol, args.runs, assign=policy.assign, enabled=policy.enabled,
                    publish=publisher, prepare=prepare,
                ))
    finally:
        adapter.close()
    print(f"Batch finished (exit {code}). Report: {write_comparison(root)}")
    return code


def run_command(args: argparse.Namespace) -> int:
    try:
        return _run(args) if args.compare_command == "run" else _report(args)
    except (OSError, ValueError, subprocess.SubprocessError, httpx.HTTPError) as error:
        print(f"doom compare: {error}", file=sys.stderr)
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(prog="doom compare", description=__doc__)
    add_arguments(parser)
    return run_command(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
