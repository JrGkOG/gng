"""CLI subcommand implementation for `doom replay` (Issue #25, parent #21).

Reproduces a recorded rollout failure recipe on an explicit local `kind` cluster and
optionally verifies a shutdown-mode repair or runs bounded workload reduction.

Shared CLI dispatcher contract (matches `runner.rehearse_cli` for #21/#22):
- `add_arguments(parser: argparse.ArgumentParser) -> None`
- `run_command(args: argparse.Namespace) -> int`

Standalone invocation:
    python -m doom replay <recipe.yaml|json> \\
        --context kind-dr-doom \\
        --image dr-doom-sample:local \\
        --output-dir artifacts/replay \\
        [--repair-mode sleep_then_drain] [--reduce] [--json]

Process exit codes:
- 0: Replay PASS, repair `verified_repair` (3/3 original FAIL -> 3/3 repair PASS),
     or `--reduce` (without `--repair-mode`) completed with a confirmed failing recipe.
- 1: Replay FAIL (`request_dropped` reproduced), repair `repair_not_verified`,
     or `--reduce` could not reconfirm the original failure.
- 2: INCONCLUSIVE (broken baseline, missing essential evidence, timeout/runtime error)
     or pre-flight input/validation/digest/context/output-dir rejection before cluster work.

Security & scope invariants:
- Uses NO Flagsmith credentials (never reads `.env` or injects cluster Secrets).
- Verifies the target against a locally registered `kind` cluster via
  `runner.kind_service.local_kind_config` (`kind get clusters`, `kind get kubeconfig`,
  HTTPS on loopback) BEFORE any cluster work — rejecting synthetic or remote kubeconfigs.
- Validates recipe schema version (1), predicate (`request_dropped`), non-synthetic flag,
  and local Docker image digest BEFORE cluster work.
- Allocates and cleans up only its own fresh UID-guarded `reduce-*` namespaces.
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import AbstractContextManager
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Awaitable, Callable, Mapping, Sequence
from urllib.parse import urlsplit
from uuid import uuid4

import yaml

from reducer.engine import BoundedReducer, DEFAULT_DEADLINE_SECONDS
from reducer.models import StoppingReason, _jsonable
from reducer.runner_bridge import kind_replay_callable
from runner.kind_service import local_kind_config
from runner.offline_repair import RepairReport, compare_repair
from runner.replay import ReplayRecipe, ReplayResult, ReplayVerdict, load_recipe

COMMAND_NAME = "replay"
COMMAND_HELP = "Reproduce a recorded rollout failure on local kind and verify a repair"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_INCONCLUSIVE = 2
EXIT_INVALID_INPUT = 2

# Repair targets exclude demo-only `none` (never scored per C06 §1); recipes whose losing
# mode is `none` remain valid inputs.
REPAIR_SHUTDOWN_MODES = ("prestop_sleep", "sleep_then_drain", "drain_then_exit")

_KIND_CONTEXT_RE = re.compile(r"kind-[a-z0-9][a-z0-9-]*")

_CORE_RECIPE_KEYS = frozenset(
    {
        "schema_version",
        "synthetic",
        "profile",
        "seed",
        "image_digest",
        "shutdown_mode",
        "termination_grace_seconds",
        "prestop_sleep_seconds",
        "drain_timeout_seconds",
        "client_settings",
        "requests",
        "rollout_offset_ms",
        "failure_predicate",
    }
)

ReplayCallable = Callable[[dict[str, Any], str], Awaitable[ReplayResult]]
ImageDigestInspector = Callable[[str], str]
KindConfigProvider = Callable[[str], AbstractContextManager[Path]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _atomic_write_text(path: Path, content: str) -> None:
    """Write a file atomically inside its target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def extract_recipe_provenance(document: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve all non-core recipe metadata (e.g. `reduction`, `provenance`) verbatim."""
    return {
        str(key): copy.deepcopy(value)
        for key, value in document.items()
        if key not in _CORE_RECIPE_KEYS
    }


def load_recipe_document(recipe_path: Path) -> dict[str, Any]:
    """Parse a recorded YAML or JSON recipe file as a mapping."""
    if not recipe_path.is_file():
        raise ValueError(f"recipe file not found: {recipe_path}")
    try:
        raw_text = recipe_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"failed to read recipe file {recipe_path}: {exc}") from exc
    try:
        parsed = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ValueError(f"failed to parse recipe YAML/JSON {recipe_path}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("recipe must be a YAML or JSON mapping")
    return parsed


def default_inspect_image_digest(image: str) -> str:
    """Inspect the local Docker image ID (`sha256:...`) before any cluster work."""
    try:
        output = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            text=True,
            stderr=subprocess.PIPE,
            timeout=10,
        ).strip()
    except FileNotFoundError as exc:
        raise ValueError("docker CLI not found on PATH; cannot verify local image digest") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise ValueError(
            f"local image {image!r} could not be inspected via Docker"
            + (f": {detail}" if detail else "")
        ) from exc
    except subprocess.SubprocessError as exc:
        raise ValueError(f"failed to inspect local Docker image {image!r}: {exc}") from exc
    if not output:
        raise ValueError(f"docker image inspect returned an empty digest for {image!r}")
    return output


def _is_https_loopback(server_url: str) -> bool:
    parsed = urlsplit(server_url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    if parsed.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        return False


def _context_server_url(kubeconfig_path: Path, context: str) -> str:
    """Extract the API server URL for `context` from a kubeconfig file."""
    if not kubeconfig_path.is_file():
        raise ValueError(f"kubeconfig file not found: {kubeconfig_path}")
    try:
        doc = yaml.safe_load(kubeconfig_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"could not read kubeconfig {kubeconfig_path}: {exc}") from exc
    if not isinstance(doc, Mapping):
        raise ValueError(f"kubeconfig {kubeconfig_path} must be a YAML mapping")

    cluster_name = None
    for entry in doc.get("contexts") or []:
        if isinstance(entry, Mapping) and entry.get("name") == context:
            ctx_obj = entry.get("context")
            if isinstance(ctx_obj, Mapping):
                cluster_name = ctx_obj.get("cluster")
            break
    if not cluster_name:
        raise ValueError(f"kubeconfig {kubeconfig_path} does not define context {context!r}")

    for entry in doc.get("clusters") or []:
        if isinstance(entry, Mapping) and entry.get("name") == cluster_name:
            cluster_obj = entry.get("cluster")
            if isinstance(cluster_obj, Mapping) and isinstance(cluster_obj.get("server"), str):
                return cluster_obj["server"]
    raise ValueError(
        f"kubeconfig {kubeconfig_path} context {context!r} references missing cluster {cluster_name!r}"
    )


def verify_explicit_kubeconfig_matches_local_kind(
    explicit_kubeconfig: str | Path,
    context: str,
    verified_kind_kubeconfig: Path,
) -> None:
    """If `--kubeconfig` was supplied explicitly, reject any remote or mismatched endpoint."""
    supplied_server = _context_server_url(Path(explicit_kubeconfig), context)
    if not _is_https_loopback(supplied_server):
        raise ValueError(
            f"supplied --kubeconfig context {context!r} points to a non-local endpoint; "
            "the kind API endpoint must be HTTPS on loopback"
        )
    expected_server = _context_server_url(verified_kind_kubeconfig, context)
    if supplied_server.rstrip("/") != expected_server.rstrip("/"):
        raise ValueError(
            f"supplied --kubeconfig context {context!r} endpoint does not match local kind cluster {context!r}"
        )


@dataclass(frozen=True)
class ValidatedReplayRequest:
    """Pre-flight validated inputs guaranteed safe to execute on local kind."""

    recipe_path: Path
    document: dict[str, Any]
    recipe: ReplayRecipe
    provenance: dict[str, Any]
    context: str
    kubeconfig: str | None
    image: str
    image_digest: str
    output_dir: Path
    attempts: int
    repair_mode: str | None
    reduce_enabled: bool
    reduce_deadline_seconds: float


def validate_replay_inputs(
    *,
    recipe_path: Path,
    context: str,
    image: str,
    output_dir: Path,
    kubeconfig: str | None = None,
    attempts: int | None = None,
    repair_mode: str | None = None,
    reduce_enabled: bool = False,
    reduce_deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
    inspect_image_digest: ImageDigestInspector = default_inspect_image_digest,
) -> ValidatedReplayRequest:
    """Validate all non-cluster inputs, recipe schema, and local image digest BEFORE cluster work."""
    ctx = (context or "").strip()
    if not _KIND_CONTEXT_RE.fullmatch(ctx):
        raise ValueError(
            f"--context must be an explicit local kind context matching 'kind-<cluster>' (got {context!r})"
        )

    img = (image or "").strip()
    if not img or any(ch.isspace() for ch in img):
        raise ValueError(f"--image must be a non-empty local image reference (got {image!r})")

    if reduce_deadline_seconds <= 0 or reduce_deadline_seconds > DEFAULT_DEADLINE_SECONDS:
        raise ValueError(
            f"--reduce-deadline-seconds must be in (0, {DEFAULT_DEADLINE_SECONDS}], got {reduce_deadline_seconds}"
        )

    if repair_mode is not None:
        if attempts is not None and attempts != 3:
            raise ValueError(
                f"repair comparison requires 3 original and 3 repair attempts (got --attempts {attempts})"
            )
        resolved_attempts = 3
    else:
        resolved_attempts = 1 if attempts is None else attempts
        if type(resolved_attempts) is not int or resolved_attempts < 1:
            raise ValueError(f"--attempts must be a positive integer, got {attempts!r}")

    document = load_recipe_document(recipe_path)
    recipe = load_recipe(document)
    if recipe.synthetic:
        raise ValueError(
            "replay requires a recorded, non-synthetic recipe (synthetic=true is rejected before cluster work)"
        )

    if repair_mode is not None:
        if repair_mode not in REPAIR_SHUTDOWN_MODES:
            raise ValueError(
                f"--repair-mode must be one of {', '.join(REPAIR_SHUTDOWN_MODES)}, got {repair_mode!r}"
            )
        if repair_mode == recipe.shutdown_mode:
            raise ValueError(
                f"--repair-mode ({repair_mode!r}) must differ from the recipe's shutdown_mode "
                f"({recipe.shutdown_mode!r})"
            )
        # Ensure the repaired document also passes B's strict recipe validator before touching kind.
        load_recipe(document | {"shutdown_mode": repair_mode})

    actual_digest = inspect_image_digest(img)
    if actual_digest != recipe.image_digest:
        raise ValueError(
            f"local image digest mismatch for {img!r}: "
            f"expected {recipe.image_digest} from recipe, got {actual_digest}"
        )

    return ValidatedReplayRequest(
        recipe_path=recipe_path,
        document=copy.deepcopy(document),
        recipe=recipe,
        provenance=extract_recipe_provenance(document),
        context=ctx,
        kubeconfig=kubeconfig,
        image=img,
        image_digest=actual_digest,
        output_dir=output_dir,
        attempts=resolved_attempts,
        repair_mode=repair_mode,
        reduce_enabled=reduce_enabled,
        reduce_deadline_seconds=reduce_deadline_seconds,
    )


def _serialize_attempt(
    result: ReplayResult,
    *,
    attempt_index: int,
    namespace: str,
    duration_seconds: float,
    shutdown_mode: str,
) -> dict[str, Any]:
    verdict_str = getattr(result.verdict, "value", str(result.verdict))
    return {
        "attempt": attempt_index,
        "shutdown_mode": shutdown_mode,
        "namespace": namespace,
        "duration_seconds": round(duration_seconds, 4),
        "verdict": verdict_str,
        "reason": result.reason,
        "baseline": _jsonable(result.baseline),
        "rollout": _jsonable(result.rollout),
    }


def _aggregate_replay_verdict(attempts: Sequence[ReplayResult]) -> tuple[str, int]:
    """Combine attempt verdicts: any INCONCLUSIVE -> INCONCLUSIVE (2); any FAIL -> FAIL (1); else PASS (0)."""
    verdicts = [row.verdict for row in attempts]
    if not verdicts or any(v is ReplayVerdict.INCONCLUSIVE for v in verdicts):
        return ReplayVerdict.INCONCLUSIVE.value, EXIT_INCONCLUSIVE
    if any(v is ReplayVerdict.FAIL for v in verdicts):
        return ReplayVerdict.FAIL.value, EXIT_FAIL
    return ReplayVerdict.PASS.value, EXIT_PASS


def _recipe_summary(request: ValidatedReplayRequest, active_document: Mapping[str, Any]) -> dict[str, Any]:
    provenance = extract_recipe_provenance(active_document)
    if not provenance and request.provenance:
        provenance = copy.deepcopy(request.provenance)
    return {
        "source_path": str(request.recipe_path),
        "schema_version": active_document["schema_version"],
        "synthetic": active_document.get("synthetic", False),
        "profile": active_document["profile"],
        "seed": active_document["seed"],
        "image_digest": active_document["image_digest"],
        "shutdown_mode": active_document["shutdown_mode"],
        "termination_grace_seconds": active_document["termination_grace_seconds"],
        "prestop_sleep_seconds": active_document["prestop_sleep_seconds"],
        "drain_timeout_seconds": active_document["drain_timeout_seconds"],
        "rollout_offset_ms": active_document["rollout_offset_ms"],
        "failure_predicate": active_document["failure_predicate"],
        "request_count": len(active_document["requests"]),
        "client_settings": copy.deepcopy(active_document["client_settings"]),
        "provenance": provenance,
    }


async def _safe_run_replay(
    run_replay: ReplayCallable,
    document: dict[str, Any],
    namespace: str,
) -> ReplayResult:
    """Ensure any unexpected runtime/cluster error yields a structured INCONCLUSIVE result."""
    try:
        return await run_replay(document, namespace)
    except Exception as exc:
        return ReplayResult(
            ReplayVerdict.INCONCLUSIVE,
            f"replay_runtime_error:{type(exc).__name__}:{exc}",
            None,
            None,
        )


def _strict_repair_verdict(report: RepairReport) -> str:
    """Enforce Issue #25's strict 3/3 original FAIL + 3/3 repair PASS criterion.

    `runner.offline_repair.compare_repair` runs the 3+3 fresh-namespace replays and allows
    2-of-3 losing failures; Issue #25 requires all 3 original attempts to FAIL and all 3
    repair attempts to PASS before declaring `verified_repair`, while keeping any
    INCONCLUSIVE attempt strictly `inconclusive`.
    """
    losing_verdicts = tuple(row.verdict for row in report.losing)
    repair_verdicts = tuple(row.verdict for row in report.repair)
    if any(v is ReplayVerdict.INCONCLUSIVE for v in losing_verdicts + repair_verdicts):
        return "inconclusive"
    if losing_verdicts == (ReplayVerdict.FAIL,) * 3 and repair_verdicts == (ReplayVerdict.PASS,) * 3:
        return "verified_repair"
    return "repair_not_verified"


async def _run_repair_with_trace(
    document: Mapping[str, Any],
    repair_mode: str,
    run_replay: ReplayCallable,
) -> tuple[RepairReport, str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Invoke B's `runner.offline_repair.compare_repair` while recording per-attempt namespaces & timings."""
    trace: list[tuple[str, str, float]] = []

    async def _traced_replay(doc: dict[str, Any], namespace: str) -> ReplayResult:
        t0 = time.monotonic()
        res = await _safe_run_replay(run_replay, doc, namespace)
        trace.append((str(doc["shutdown_mode"]), namespace, time.monotonic() - t0))
        return res

    report = await compare_repair(document, repair_mode, _traced_replay)
    verdict = _strict_repair_verdict(report)

    losing_rows: list[dict[str, Any]] = []
    for idx, res in enumerate(report.losing):
        mode, ns, dur = trace[idx] if idx < len(trace) else (report.losing_mode, f"losing-{idx + 1}", 0.0)
        losing_rows.append(
            _serialize_attempt(res, attempt_index=idx + 1, namespace=ns, duration_seconds=dur, shutdown_mode=mode)
        )

    repair_rows: list[dict[str, Any]] = []
    offset = len(report.losing)
    for idx, res in enumerate(report.repair):
        t_idx = offset + idx
        mode, ns, dur = trace[t_idx] if t_idx < len(trace) else (report.repair_mode, f"repair-{idx + 1}", 0.0)
        repair_rows.append(
            _serialize_attempt(res, attempt_index=idx + 1, namespace=ns, duration_seconds=dur, shutdown_mode=mode)
        )

    return report, verdict, losing_rows, repair_rows


async def _repair_outcome(
    document: Mapping[str, Any],
    repair_mode: str,
    run_replay: ReplayCallable,
) -> tuple[dict[str, Any], str, int]:
    """Run 3x3 repair comparison and return `(repair_section, verdict, exit_code)`."""
    repair_report, strict_verdict, losing_rows, repair_rows = await _run_repair_with_trace(
        document, repair_mode, run_replay
    )
    section = {
        "losing_mode": repair_report.losing_mode,
        "repair_mode": repair_report.repair_mode,
        "verdict": strict_verdict,
        "losing": losing_rows,
        "repair": repair_rows,
    }
    exit_code = {
        "verified_repair": EXIT_PASS,
        "repair_not_verified": EXIT_FAIL,
        "inconclusive": EXIT_INCONCLUSIVE,
    }[strict_verdict]
    return section, strict_verdict, exit_code


async def execute_replay_workflow(
    request: ValidatedReplayRequest,
    run_replay: ReplayCallable,
) -> tuple[dict[str, Any], int]:
    """Execute replay, repair comparison, and/or bounded reduction and write atomic artifacts."""
    started_at = _utc_now()
    t0 = time.monotonic()

    request.output_dir.mkdir(parents=True, exist_ok=True)
    active_document = copy.deepcopy(request.document)
    reduction_section: dict[str, Any] | None = None
    attempts_section: list[dict[str, Any]] | None = None
    repair_section: dict[str, Any] | None = None

    if request.reduce_enabled:
        reducer = BoundedReducer(run_replay, deadline_seconds=request.reduce_deadline_seconds)
        reduction_report = await reducer.reduce(active_document)

        reduction_report_path = request.output_dir / "reduction-report.json"
        reduced_yaml_path = request.output_dir / "reduced-recipe.yaml"
        _atomic_write_text(reduction_report_path, json.dumps(reduction_report.to_dict(), indent=2) + "\n")
        _atomic_write_text(reduced_yaml_path, reduction_report.render_recipe_yaml())

        exported_doc = copy.deepcopy(reduction_report.exported_recipe)
        for key, value in request.provenance.items():
            if key not in exported_doc:
                exported_doc[key] = copy.deepcopy(value)
        load_recipe(exported_doc)
        active_document = exported_doc

        reduction_section = {
            "reduced": reduction_report.reduced,
            "label": reduction_report.label.value,
            "is_global_minimum": False,
            "stopping_reason": reduction_report.stopping_reason.value,
            "elapsed_seconds": round(reduction_report.elapsed_seconds, 4),
            "candidates_evaluated": reduction_report.candidates_evaluated,
            "candidate_replays_used": reduction_report.candidate_replays_used,
            "total_replays_including_confirmation": reduction_report.total_replays_including_confirmation,
            "original_requests": len(reduction_report.original_recipe.get("requests", [])),
            "exported_requests": len(reduction_report.exported_recipe.get("requests", [])),
            "report_path": str(reduction_report_path),
            "exported_recipe_path": str(reduced_yaml_path),
        }

        if request.repair_mode is None:
            mode_label = "reduce"
            if reduction_report.stopping_reason is StoppingReason.BASELINE_INCONCLUSIVE:
                verdict, exit_code = ReplayVerdict.INCONCLUSIVE.value, EXIT_INCONCLUSIVE
            elif reduction_report.stopping_reason is StoppingReason.ORIGINAL_NOT_RECONFIRMED:
                verdict, exit_code = "original_not_reconfirmed", EXIT_FAIL
            else:
                verdict, exit_code = ("reduced" if reduction_report.reduced else "not_reduced"), EXIT_PASS
        elif reduction_report.stopping_reason is StoppingReason.BASELINE_INCONCLUSIVE:
            mode_label, verdict, exit_code = "reduce_and_repair", "inconclusive", EXIT_INCONCLUSIVE
        elif reduction_report.stopping_reason is StoppingReason.ORIGINAL_NOT_RECONFIRMED:
            mode_label, verdict, exit_code = "reduce_and_repair", "repair_not_verified", EXIT_FAIL
        else:
            mode_label = "reduce_and_repair"
            repair_section, verdict, exit_code = await _repair_outcome(
                active_document, request.repair_mode, run_replay
            )
    elif request.repair_mode is not None:
        mode_label = "repair"
        repair_section, verdict, exit_code = await _repair_outcome(
            active_document, request.repair_mode, run_replay
        )
    else:
        mode_label = "replay"
        raw_results: list[ReplayResult] = []
        attempts_section = []
        for idx in range(request.attempts):
            namespace = f"reduce-{uuid4().hex}"
            a_start = time.monotonic()
            res = await _safe_run_replay(run_replay, copy.deepcopy(active_document), namespace)
            a_dur = time.monotonic() - a_start
            raw_results.append(res)
            attempts_section.append(
                _serialize_attempt(
                    res,
                    attempt_index=idx + 1,
                    namespace=namespace,
                    duration_seconds=a_dur,
                    shutdown_mode=str(active_document["shutdown_mode"]),
                )
            )
        verdict, exit_code = _aggregate_replay_verdict(raw_results)

    finished_at = _utc_now()
    duration_seconds = round(time.monotonic() - t0, 4)

    report_path = request.output_dir / "replay-report.json"
    payload: dict[str, Any] = {
        "schema_version": 1,
        "command": "doom replay",
        "mode": mode_label,
        "verdict": verdict,
        "exit_code": exit_code,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "duration_seconds": duration_seconds,
        "target": {
            "context": request.context,
            "image": request.image,
            "image_digest": request.image_digest,
            "flagsmith_credentials_used": False,
        },
        "recipe": _recipe_summary(request, active_document),
        "report_path": str(report_path),
    }
    if attempts_section is not None:
        payload["attempts"] = attempts_section
    if repair_section is not None:
        payload["repair"] = repair_section
    if reduction_section is not None:
        payload["reduction"] = reduction_section

    _atomic_write_text(report_path, json.dumps(payload, indent=2) + "\n")
    return payload, exit_code


def _format_human_summary(report: Mapping[str, Any]) -> str:
    recipe = report["recipe"]
    target = report["target"]
    lines = [
        f"doom replay [{report['mode']}]: {report['verdict']} (exit {report['exit_code']})",
        f"  target: context={target['context']} image={target['image']} digest={target['image_digest'][:19]}...",
        f"  recipe: {recipe['source_path']} (profile={recipe['profile']} seed={recipe['seed']} "
        f"requests={recipe['request_count']} mode={recipe['shutdown_mode']})",
    ]
    if "attempts" in report:
        counts: dict[str, int] = {}
        for row in report["attempts"]:
            counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        lines.append(f"  attempts ({len(report['attempts'])}): {summary}")
        for row in report["attempts"]:
            lines.append(
                f"    #{row['attempt']} [{row['verdict']}] {row['reason']} "
                f"(ns={row['namespace']}, {row['duration_seconds']:.2f}s)"
            )
    if "repair" in report:
        rep = report["repair"]
        losing_v = [r["verdict"] for r in rep["losing"]]
        repair_v = [r["verdict"] for r in rep["repair"]]
        lines.append(
            f"  repair: {rep['losing_mode']} {losing_v} -> {rep['repair_mode']} {repair_v}"
        )
    if "reduction" in report:
        red = report["reduction"]
        lines.append(
            f"  reduction: {red['label']} ({red['original_requests']} -> {red['exported_requests']} reqs, "
            f"stop={red['stopping_reason']}, yaml={red['exported_recipe_path']})"
        )
    lines.append(f"  report: {report['report_path']}")
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register `doom replay` arguments on an argparse parser/subparser (shared CLI contract)."""
    parser.add_argument(
        "recipe",
        type=Path,
        help="Path to a recorded (non-synthetic) YAML or JSON replay recipe",
    )
    parser.add_argument(
        "--context",
        required=True,
        help="Explicit local kind kubeconfig context (must be registered with local `kind`)",
    )
    parser.add_argument(
        "--image",
        required=True,
        help="Locally built and kind-loaded sample image (digest must match recipe)",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        type=Path,
        required=True,
        help="Directory where machine-readable replay-report.json (and reduction artifacts) are written",
    )
    parser.add_argument(
        "--kubeconfig",
        default=None,
        help="Optional kubeconfig path; verified to match local kind's HTTPS loopback endpoint",
    )
    parser.add_argument(
        "--attempts",
        type=int,
        default=None,
        help="Replay attempts to run in single-mode replay (default: 1; fixed at 3 per mode with --repair-mode)",
    )
    parser.add_argument(
        "--repair-mode",
        choices=list(REPAIR_SHUTDOWN_MODES),
        default=None,
        help="Enable 3x3 repair comparison holding workload and client settings fixed while changing shutdown_mode",
    )
    parser.add_argument(
        "--reduce",
        action="store_true",
        help="Run bounded workload reduction (5 candidates / 15 replays / 20 min max) before reporting/repair",
    )
    parser.add_argument(
        "--reduce-deadline-seconds",
        type=float,
        default=DEFAULT_DEADLINE_SECONDS,
        help=f"Whole-search deadline in seconds for --reduce (max {int(DEFAULT_DEADLINE_SECONDS)})",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="Print the full machine-readable JSON report to stdout",
    )


def run_command(
    args: argparse.Namespace,
    *,
    replay_factory: Callable[[ValidatedReplayRequest, Path], ReplayCallable] | None = None,
    inspect_image_digest: ImageDigestInspector = default_inspect_image_digest,
    kind_config_provider: KindConfigProvider = local_kind_config,
) -> int:
    """Execute `doom replay` and return the documented process exit code (0, 1, or 2)."""
    try:
        validated = validate_replay_inputs(
            recipe_path=Path(args.recipe),
            context=args.context,
            image=args.image,
            output_dir=Path(args.output_dir),
            kubeconfig=getattr(args, "kubeconfig", None),
            attempts=getattr(args, "attempts", None),
            repair_mode=getattr(args, "repair_mode", None),
            reduce_enabled=bool(getattr(args, "reduce", False)),
            reduce_deadline_seconds=float(
                getattr(args, "reduce_deadline_seconds", DEFAULT_DEADLINE_SECONDS)
            ),
            inspect_image_digest=inspect_image_digest,
        )

        # Verify target is a locally registered kind cluster with an HTTPS loopback API server
        # and build a private 0o600 kubeconfig directly from `kind` BEFORE any cluster work.
        with kind_config_provider(validated.context) as verified_kubeconfig:
            if validated.kubeconfig is not None:
                verify_explicit_kubeconfig_matches_local_kind(
                    validated.kubeconfig,
                    validated.context,
                    verified_kubeconfig,
                )

            if replay_factory is not None:
                run_replay = replay_factory(validated, verified_kubeconfig)
            else:
                run_replay = kind_replay_callable(
                    image_name=validated.image,
                    kubeconfig=str(verified_kubeconfig),
                    context=validated.context,
                )

            report, exit_code = asyncio.run(execute_replay_workflow(validated, run_replay))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"doom replay: error: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    if getattr(args, "json_output", False):
        print(json.dumps(report, indent=2))
    else:
        print(_format_human_summary(report))
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="doom replay",
        description=COMMAND_HELP,
    )
    add_arguments(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
