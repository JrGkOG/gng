"""Compare a known failing recipe and a proposed repair without Flagsmith."""

import argparse
import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
from uuid import uuid4

import yaml

from runner.experiment import verified_repair
from runner.replay import ReplayResult, ReplayVerdict, load_recipe


@dataclass(frozen=True)
class RepairReport:
    losing_mode: str
    repair_mode: str
    losing: tuple[ReplayResult, ...]
    repair: tuple[ReplayResult, ...]
    verdict: str


async def compare_repair(
    recipe: Mapping,
    repair_mode: str,
    run_replay: Callable[[dict, str], Awaitable[ReplayResult]],
) -> RepairReport:
    """Keep the recorded workload fixed and change only the shutdown strategy."""
    original = dict(recipe)
    losing_recipe = load_recipe(original)
    if losing_recipe.synthetic:
        raise ValueError("repair verification requires a recorded, non-synthetic recipe")
    if repair_mode == losing_recipe.shutdown_mode:
        raise ValueError("the repair and losing modes must differ")
    fixed = original | {"shutdown_mode": repair_mode}
    load_recipe(fixed)

    async def attempts(document: dict) -> tuple[ReplayResult, ...]:
        rows = []
        for _ in range(3):
            rows.append(await run_replay(document.copy(), f"reduce-{uuid4().hex}"))
        return tuple(rows)

    losing = await attempts(original)
    repaired = await attempts(fixed)
    if verified_repair(losing, repaired):
        verdict = "verified_repair"
    elif any(row.verdict is ReplayVerdict.INCONCLUSIVE for row in losing + repaired):
        verdict = "inconclusive"
    else:
        verdict = "repair_not_verified"
    return RepairReport(losing_recipe.shutdown_mode, repair_mode, losing, repaired, verdict)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", type=Path, help="Recorded recipe YAML or JSON")
    parser.add_argument("--image", required=True, help="Locally built and kind-loaded sample image")
    parser.add_argument("--context", required=True, help="Explicit local kind kubeconfig context")
    parser.add_argument("--kubeconfig")
    parser.add_argument("--repair-mode", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.context.startswith("kind-"):
        parser.error("--context must be a local kind context")

    try:
        document = yaml.safe_load(args.recipe.read_text())
        if not isinstance(document, dict):
            raise ValueError("recipe must be a mapping")
        recipe = load_recipe(document)
        if recipe.synthetic:
            raise ValueError("recipe is synthetic")
        if args.repair_mode == recipe.shutdown_mode:
            raise ValueError("the repair and losing modes must differ")
        load_recipe(document | {"shutdown_mode": args.repair_mode})
        actual_digest = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", args.image],
            text=True, timeout=10,
        ).strip()
        if actual_digest != recipe.image_digest:
            raise ValueError("local image digest does not match the recipe")
    except (ValueError, OSError, subprocess.SubprocessError, yaml.YAMLError) as error:
        parser.error(str(error))

    try:
        from reducer.runner_bridge import kind_replay_callable
    except ModuleNotFoundError as error:
        if error.name != "reducer.runner_bridge":
            raise
        parser.error("A's reducer.runner_bridge is required. Include the live integration branch.")

    run_replay = kind_replay_callable(
        image_name=args.image, kubeconfig=args.kubeconfig, context=args.context,
    )
    report = asyncio.run(compare_repair(document, args.repair_mode, run_replay))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(asdict(report), indent=2) + "\n")
    print(f"{report.verdict}: {args.out}")
    return {"verified_repair": 0, "repair_not_verified": 1, "inconclusive": 2}[report.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
