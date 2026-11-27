"""CLI adapter for read-only, externally triggered rollouts."""

import argparse
import asyncio
from dataclasses import asdict
import json
import math
import sys

from kubernetes import config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from urllib3.exceptions import HTTPError

from runner.external_rollout import WatchReport, observe_external_rollout


def _positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("timeout must be a positive number") from error
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("timeout must be a positive number")
    return seconds


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--context", required=True, help="explicit kubeconfig context")
    parser.add_argument("--namespace", "-n", required=True)
    parser.add_argument("--deployment", "-d", required=True)
    parser.add_argument("--service", "-s", required=True)
    parser.add_argument("--timeout", type=_positive_seconds, default=120.0, metavar="SECONDS")
    parser.add_argument("--json", action="store_true", help="print versioned JSON evidence")


def _render(args: argparse.Namespace, report: WatchReport) -> None:
    if args.json:
        print(json.dumps({
            "schema": "doom.watch/v1",
            "target": {key: getattr(args, key) for key in ("context", "namespace", "deployment", "service")},
            "patch_ack_offset_ms": None,
            **asdict(report),
        }, indent=2))
        return
    print(f"{report.status.upper()} {args.namespace}/{args.deployment}: {report.reason}")
    print(f"Revision {report.revision or 'unknown'} · ReplicaSet {report.replica_set_uid or 'unknown'}")
    if report.handoff_complete_offset_ms is not None:
        print(f"Handoff first observed at +{report.handoff_complete_offset_ms} ms")
    for gap in report.gaps:
        print(f"Evidence gap: {gap}")
    for event in report.events:
        timestamp = f" · Kubernetes {event.kubernetes_timestamp}" if event.kubernetes_timestamp else ""
        mode = f" · {event.applied_mode}" if event.applied_mode else ""
        print(f"+{event.observed_offset_ms:>6} ms  {event.kind}  {event.pod_uid}{mode}{timestamp}")


def run_command(args: argparse.Namespace) -> int:
    report = WatchReport()
    code = 2
    try:
        with config.new_client_from_config(context=args.context) as api:
            if not args.json:
                print("Watching for an external rollout…", file=sys.stderr, flush=True)
            asyncio.run(observe_external_rollout(
                api, namespace=args.namespace, deployment=args.deployment, service=args.service,
                timeout_seconds=args.timeout, report=report,
            ))
            code = 0 if report.status == "complete" else 2
    except KeyboardInterrupt:
        report.reason = "observation_interrupted"
        code = 130
    except ConfigException:
        report.reason = "kubeconfig_unavailable"
    except ApiException as error:
        report.reason, code = {
            403: ("forbidden", 3), 404: ("target_not_found", 4),
        }.get(error.status, ("kubernetes_api_error", 2))
    except (HTTPError, OSError):
        report.reason = "kubernetes_connection_error"
    _render(args, report)
    return code


def main() -> int:
    parser = argparse.ArgumentParser(prog="doom watch", description=__doc__)
    add_arguments(parser)
    return run_command(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
