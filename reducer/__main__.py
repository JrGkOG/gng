"""CLI entrypoint for `python -m reducer` (A14, A15)."""

from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
from typing import Any

from reducer.engine import BoundedReducer, SyntheticReplayCallable


def _load_replay_callable(spec: str | None) -> Any:
    if not spec or spec == "synthetic":
        return SyntheticReplayCallable()
    mod_name, _, attr = spec.partition(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, attr or "replay_recipe")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Dr Doom bounded failure reducer (A14, A15).")
    parser.add_argument(
        "--recipe",
        default=str(Path(__file__).resolve().parent / "fixtures" / "failing-recipe.example.json"),
        help="Path to failing recipe JSON",
    )
    parser.add_argument(
        "--replay-adapter",
        default="synthetic",
        help="Python module:callable for B's replay call, or 'synthetic'",
    )
    parser.add_argument("--output-report", help="Optional path to write full ReductionReport JSON")
    parser.add_argument("--output-yaml", help="Optional path to write exported recipe.yaml")
    parser.add_argument("--deadline-seconds", type=float, default=1200.0)
    args = parser.parse_args()

    recipe_data = json.loads(Path(args.recipe).read_text(encoding="utf-8"))
    replay_fn = _load_replay_callable(args.replay_adapter)
    reducer = BoundedReducer(replay_fn, deadline_seconds=args.deadline_seconds)
    report = reducer.reduce_sync(recipe_data)

    if args.output_report:
        out_path = Path(args.output_report)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")

    if args.output_yaml:
        yaml_path = Path(args.output_yaml)
        yaml_path.parent.mkdir(parents=True, exist_ok=True)
        yaml_path.write_text(report.render_recipe_yaml(), encoding="utf-8")

    print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
