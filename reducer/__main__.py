"""CLI entrypoint for `python -m reducer` (A14, A15)."""

from __future__ import annotations

import argparse
import asyncio
import copy
import importlib
import json
from pathlib import Path
from typing import Any

import yaml

from reducer.engine import BoundedReducer, SyntheticReplayCallable, verify_repair_against_winner
from reducer.runner_bridge import (
    build_reproducible_failing_recipe,
    kind_replay_callable,
    load_image_digest,
    local_http_replay_callable,
)


def _load_replay_callable(
    spec: str | None,
    *,
    image: str = "dr-doom-sample:local",
    time_scale: float = 1.0,
) -> Any:
    if not spec or spec == "synthetic":
        return SyntheticReplayCallable()
    if spec == "local-http":
        return local_http_replay_callable(time_scale=time_scale)
    if spec == "kind":
        return kind_replay_callable(image_name=image)
    mod_name, _, attr = spec.partition(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, attr or "replay_recipe")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Dr Doom bounded failure reducer (A14, A15).")
    parser.add_argument(
        "--recipe",
        default=str(Path(__file__).resolve().parent / "fixtures" / "failing-recipe.example.json"),
        help="Path to failing recipe YAML or JSON",
    )
    parser.add_argument(
        "--replay-adapter",
        default="synthetic",
        help="Built-in ('synthetic', 'local-http', 'kind') or Python 'module:callable' for B's replay call",
    )
    parser.add_argument("--image", default="dr-doom-sample:local", help="Pinned sample image for --replay-adapter kind")
    parser.add_argument(
        "--time-scale",
        type=float,
        default=1.0,
        help="Time scale in (0, 1.0] for --replay-adapter local-http (1.0 = real time)",
    )
    parser.add_argument("--output-report", help="Optional path to write full ReductionReport JSON")
    parser.add_argument("--output-yaml", help="Optional path to write exported recipe.yaml")
    parser.add_argument("--deadline-seconds", type=float, default=1200.0)
    parser.add_argument(
        "--verify-repair",
        action="store_true",
        help="After reduction, also run red-to-green repair verification (B12/C11) against --winning-mode",
    )
    parser.add_argument("--winning-mode", default="sleep_then_drain")
    parser.add_argument(
        "--generate-failing-recipe",
        help="Write a reproducible non-synthetic failing recipe JSON using --digest-file and exit",
    )
    parser.add_argument(
        "--digest-file",
        default="artifacts/image-digest.json",
        help="Path to image-digest.json from deploy/build_image.sh",
    )
    parser.add_argument(
        "--failing-mode",
        default="prestop_sleep",
        choices=["none", "prestop_sleep", "drain_then_exit"],
        help="Shutdown mode when using --generate-failing-recipe",
    )
    parser.add_argument(
        "--stamp-recipe",
        help="Stamp a YAML/JSON recipe template (e.g. reducer/fixtures/reduced-failing-recipe.example.yaml) "
        "with the real digest from --digest-file, mark synthetic=false, preserve provenance, and write to --output-yaml",
    )
    args = parser.parse_args()

    if args.stamp_recipe:
        digest = load_image_digest(args.digest_file)
        template_path = Path(args.stamp_recipe)
        stamped = yaml.safe_load(template_path.read_text(encoding="utf-8"))
        if not isinstance(stamped, dict):
            raise SystemExit(f"Template recipe must be a YAML/JSON mapping: {template_path}")
        stamped["synthetic"] = False
        stamped["image_digest"] = digest
        try:
            from runner.replay import load_recipe

            load_recipe(stamped)
        except ModuleNotFoundError:
            pass
        rendered = yaml.safe_dump(stamped, sort_keys=False)
        if args.output_yaml:
            out_yaml = Path(args.output_yaml)
            out_yaml.parent.mkdir(parents=True, exist_ok=True)
            out_yaml.write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return

    if args.generate_failing_recipe:
        digest = load_image_digest(args.digest_file)
        recipe = build_reproducible_failing_recipe(image_digest=digest, shutdown_mode=args.failing_mode)
        out = Path(args.generate_failing_recipe)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(recipe, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(recipe, indent=2))
        return

    recipe_data = yaml.safe_load(Path(args.recipe).read_text(encoding="utf-8"))
    if not isinstance(recipe_data, dict):
        raise SystemExit(f"Recipe file must contain a YAML or JSON mapping: {args.recipe}")
    replay_fn = _load_replay_callable(args.replay_adapter, image=args.image, time_scale=args.time_scale)
    reducer = BoundedReducer(replay_fn, deadline_seconds=args.deadline_seconds)
    report = reducer.reduce_sync(recipe_data)
    payload: dict[str, Any] = report.to_dict()

    if args.verify_repair:
        clean_exported = copy.deepcopy(report.exported_recipe)
        clean_exported.pop("reduction", None)
        payload["repair_verification"] = asyncio.run(
            verify_repair_against_winner(
                clean_exported,
                replay_fn,
                losing_mode=str(clean_exported["shutdown_mode"]),
                winning_mode=args.winning_mode,
            )
        )

    if args.output_report:
        out_path = Path(args.output_report)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.output_yaml:
        yaml_path = Path(args.output_yaml)
        yaml_path.parent.mkdir(parents=True, exist_ok=True)
        yaml_path.write_text(report.render_recipe_yaml(), encoding="utf-8")

    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
