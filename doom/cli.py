"""Shared `doom` dispatcher (#21, #22).

Each subcommand lives in its owner's module and exposes the same two functions:

    add_arguments(parser: argparse.ArgumentParser) -> None
    run_command(args: argparse.Namespace) -> int

Modules are imported only when their command runs, so one owner's dependencies never break
another command. A command whose module is not on main yet prints where it is being built.

Exit codes shared by all commands:
    0  success (findings, if any, are in the output)
    1  completed, but the result failed a check the user asked for (e.g. --fail-on)
    2  usage or local configuration error (bad flags, no kubeconfig context)
    3  forbidden: the Kubernetes identity lacks a needed read permission
    4  a named Kubernetes object does not exist
"""

from __future__ import annotations

import argparse
import importlib
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    module: str
    summary: str
    issue: str


COMMANDS = (
    Command("inspect", "doom.inspect", "Read-only rollout readiness and configuration report", "#22"),
    Command("rehearse", "runner.rehearse_cli", "Run a local rollout under traffic and export evidence", "#23"),
    Command("compare", "experiments.compare_cli", "Run or summarize a native Flagsmith shutdown comparison", "#24"),
    Command("replay", "reducer.replay_cli", "Reproduce a recorded rollout failure and verify a repair", "#25"),
    Command("watch", "runner.watch_cli", "Passively observe an externally triggered rollout", "#26"),
)


def add_target_arguments(parser: argparse.ArgumentParser, *, service: bool = True, context_required: bool = False) -> None:
    """Shared target flags. Pass context_required=True where the issue demands an explicit cluster target."""
    parser.add_argument("--context", required=context_required,
                        help="kubeconfig context to use" + ("" if context_required else " (default: the current context)"))
    parser.add_argument("--namespace", "-n", required=True, help="namespace of the workload")
    parser.add_argument("--deployment", "-d", required=True, help="Deployment name")
    if service:
        parser.add_argument("--service", "-s", help="Service name that routes to the Deployment")


def add_output_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print versioned JSON instead of the human summary")


def _load(cmd: Command) -> tuple[object | None, str | None]:
    """Return (module, problem). One command's missing code or dependency never breaks the others."""
    try:
        module = importlib.import_module(cmd.module)
    except ModuleNotFoundError as exc:
        if exc.name and cmd.module.startswith(exc.name):
            return None, f"is not on this branch yet; it is being built in {cmd.issue}"
        return None, f"is unavailable: missing Python package {exc.name!r} (run `make setup`)"
    except ImportError as exc:
        return None, f"is unavailable: {exc}"
    if not (hasattr(module, "add_arguments") and hasattr(module, "run_command")):
        return None, f"does not expose add_arguments/run_command yet ({cmd.issue})"
    return module, None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="doom",
        description="Dr Doom: understand what happens to requests when Kubernetes replaces a pod.",
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for cmd in COMMANDS:
        p = sub.add_parser(cmd.name, help=cmd.summary, description=cmd.summary)
        module, problem = _load(cmd)
        if module is None:
            p.set_defaults(_missing=f"doom {cmd.name} {problem}.")
        else:
            module.add_arguments(p)
            p.set_defaults(_run=module.run_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    missing = getattr(args, "_missing", None)
    if missing is not None:
        print(missing, file=sys.stderr)
        return 2
    return int(args._run(args))
