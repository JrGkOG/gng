"""Comprehensive unit and zero-mock local-HTTP tests for `doom replay` (`reducer.replay_cli`, Issue #25)."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from doom import cli as doom_cli
from reducer import replay_cli
from reducer.runner_bridge import build_reproducible_failing_recipe, local_http_replay_callable
from runner.evidence import RequestObservation, RequestOutcome
from runner.rehearsal import RehearsalEvidence, RolloutEvidence
from runner.replay import ReplayResult, ReplayVerdict, load_recipe
from runner.rollout import RolloutTiming
from runner.traffic import TimedObservation

ROOT_DIR = Path(__file__).resolve().parents[2]
REDUCED_TEMPLATE_PATH = ROOT_DIR / "reducer" / "fixtures" / "reduced-failing-recipe.example.yaml"
REAL_DIGEST = "sha256:" + "a" * 64
OTHER_DIGEST = "sha256:" + "b" * 64


def _make_recorded_recipe_dict(
    *,
    digest: str = REAL_DIGEST,
    shutdown_mode: str = "prestop_sleep",
    synthetic: bool = False,
) -> dict[str, Any]:
    doc = yaml.safe_load(REDUCED_TEMPLATE_PATH.read_text(encoding="utf-8"))
    doc["synthetic"] = synthetic
    doc["image_digest"] = digest
    doc["shutdown_mode"] = shutdown_mode
    return doc


def _write_recipe(tmp_path: Path, doc: dict[str, Any], name: str = "recipe.yaml") -> Path:
    path = tmp_path / name
    if name.endswith(".json"):
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def _make_kubeconfig_yaml(context: str, server: str) -> str:
    return yaml.safe_dump(
        {
            "apiVersion": "v1",
            "kind": "Config",
            "current-context": context,
            "clusters": [{"name": context, "cluster": {"server": server}}],
            "contexts": [{"name": context, "context": {"cluster": context, "user": context}}],
            "users": [{"name": context, "user": {}}],
        },
        sort_keys=False,
    )


def _ok_digest(_image: str) -> str:
    return REAL_DIGEST


def _fake_kind_config_provider(tmp_path: Path, server: str = "https://127.0.0.1:6443"):
    @contextmanager
    def _provider(context: str):
        cfg = tmp_path / f"verified-{context}.kubeconfig"
        cfg.write_text(_make_kubeconfig_yaml(context, server), encoding="utf-8")
        yield cfg

    return _provider


def _fake_evidence(
    recipe: dict[str, Any], *, drop_ids: set[str] | None = None, with_rollout: bool = False
) -> RehearsalEvidence:
    drop_ids = drop_ids or set()
    rows = []
    for req in recipe["requests"]:
        rid = req["request_id"]
        failed = rid in drop_ids
        obs = RequestObservation(
            request_id=rid,
            outcome=RequestOutcome.FAILED if failed else RequestOutcome.COMPLETED,
            http_status=None if failed else 200,
            error_kind="connection_reset" if failed else None,
            sent_offset_ms=req["offered_offset_ms"],
            finished_offset_ms=req["offered_offset_ms"] + (100 if failed else req["duration_ms"]),
        )
        rows.append(TimedObservation(obs, obs.sent_offset_ms or 0, obs.finished_offset_ms or 0))
    rollout = None
    if with_rollout:
        rollout = RolloutEvidence(
            events=(),
            timing=RolloutTiming(
                patch_ack_offset_ms=recipe["rollout_offset_ms"],
                deployment_complete_offset_ms=recipe["rollout_offset_ms"] + 2000,
                guardrail_complete_offset_ms=recipe["rollout_offset_ms"] + 15000,
            ),
        )
    return RehearsalEvidence(requests=tuple(rows), rollout=rollout)


def _run_cli(
    argv: list[str],
    tmp_path: Path,
    *,
    replay_factory=None,
    inspect_image_digest=_ok_digest,
    kind_config_provider=None,
) -> int:
    parser = replay_cli.build_parser()
    args = parser.parse_args(argv)
    provider = kind_config_provider or _fake_kind_config_provider(tmp_path)
    return replay_cli.run_command(
        args,
        replay_factory=replay_factory,
        inspect_image_digest=inspect_image_digest,
        kind_config_provider=provider,
    )


# ---------------------------------------------------------------------------
# 1. Committed 6-request reduced YAML fixture & provenance checks
# ---------------------------------------------------------------------------


def test_committed_six_request_yaml_loads_through_runner_load_recipe():
    doc = yaml.safe_load(REDUCED_TEMPLATE_PATH.read_text(encoding="utf-8"))
    parsed = load_recipe(doc)

    assert parsed.synthetic is True
    assert parsed.plan.profile.value == "long_requests"
    assert parsed.plan.seed == 108
    assert parsed.shutdown_mode == "prestop_sleep"
    assert len(parsed.plan.requests) == 6
    assert parsed.client.concurrency == 3
    assert parsed.client.max_keepalive_connections == 0
    assert doc["reduction"]["reduced"] is True
    assert doc["reduction"]["is_global_minimum"] is False
    assert doc["provenance"]["origin"] == "live_kind_reduction"


def test_stamp_recipe_cli_preserves_provenance_and_passes_load_recipe(tmp_path: Path):
    digest_file = tmp_path / "image-digest.json"
    digest_file.write_text(json.dumps({"image_digest": REAL_DIGEST}), encoding="utf-8")
    out_yaml = tmp_path / "stamped.yaml"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "reducer",
            "--stamp-recipe",
            str(REDUCED_TEMPLATE_PATH),
            "--digest-file",
            str(digest_file),
            "--output-yaml",
            str(out_yaml),
        ],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    stamped = yaml.safe_load(out_yaml.read_text(encoding="utf-8"))
    parsed = load_recipe(stamped)
    assert parsed.synthetic is False
    assert parsed.image_digest == REAL_DIGEST
    assert len(parsed.plan.requests) == 6
    assert stamped["reduction"]["label"] == "smallest failing case found within budget"
    assert stamped["provenance"]["origin"] == "live_kind_reduction"


# ---------------------------------------------------------------------------
# 2. Local-kind target verification (PR #28 review blocking fix)
# ---------------------------------------------------------------------------


def test_rejects_synthetic_remote_kubeconfig_with_kind_prefix(tmp_path: Path, capsys):
    """Exact PR #28 review repro: `kind-prod` -> `https://prod.example.invalid:6443` must fail closed."""
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    fake_kc = tmp_path / "remote.kubeconfig"
    fake_kc.write_text(
        _make_kubeconfig_yaml("kind-prod", "https://prod.example.invalid:6443"),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    called = False

    def _forbid(_req, _kc):
        nonlocal called
        called = True
        raise AssertionError("cluster replay must never be invoked for non-local cluster")

    # Use the real `runner.kind_service.local_kind_config` with mocked `kind get clusters`.
    with patch("runner.kind_service.subprocess.run") as run_mock:
        run_mock.return_value = subprocess.CompletedProcess([], 0, stdout="dr-doom\n")
        parser = replay_cli.build_parser()
        args = parser.parse_args(
            [
                str(recipe_file),
                "--context",
                "kind-prod",
                "--kubeconfig",
                str(fake_kc),
                "--image",
                "dr-doom-sample:local",
                "--output-dir",
                str(out_dir),
            ]
        )
        code = replay_cli.run_command(
            args,
            replay_factory=_forbid,
            inspect_image_digest=_ok_digest,
        )

    err = capsys.readouterr().err
    assert code == replay_cli.EXIT_INVALID_INPUT
    assert not called
    assert "not registered locally" in err
    assert not (out_dir / "replay-report.json").exists()
    run_mock.assert_called_once()
    assert run_mock.call_args.args[0] == ("kind", "get", "clusters")


@pytest.mark.parametrize(
    "server_url",
    [
        "https://prod.example.invalid:6443",
        "https://10.0.0.5:6443",
        "http://127.0.0.1:6443",
    ],
)
def test_rejects_kind_kubeconfig_with_non_loopback_endpoint(tmp_path: Path, capsys, server_url: str):
    """Even if `kind get clusters` lists the cluster, a non-HTTPS or non-loopback server URL is rejected."""
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    out_dir = tmp_path / "out"
    called = False

    def _forbid(_req, _kc):
        nonlocal called
        called = True
        raise AssertionError("must not run against non-loopback endpoint")

    def _fake_subprocess(cmd, **_kwargs):
        if cmd == ("kind", "get", "clusters"):
            return subprocess.CompletedProcess(cmd, 0, stdout="dr-doom\n")
        if cmd == ("kind", "get", "kubeconfig", "--name", "dr-doom"):
            return subprocess.CompletedProcess(
                cmd, 0, stdout=_make_kubeconfig_yaml("kind-dr-doom", server_url)
            )
        raise AssertionError(f"unexpected command: {cmd}")

    with patch("runner.kind_service.subprocess.run", side_effect=_fake_subprocess):
        parser = replay_cli.build_parser()
        args = parser.parse_args(
            [
                str(recipe_file),
                "--context",
                "kind-dr-doom",
                "--image",
                "dr-doom-sample:local",
                "--output-dir",
                str(out_dir),
            ]
        )
        code = replay_cli.run_command(
            args,
            replay_factory=_forbid,
            inspect_image_digest=_ok_digest,
        )

    err = capsys.readouterr().err
    assert code == replay_cli.EXIT_INVALID_INPUT
    assert not called
    assert "doom replay: error:" in err


def test_rejects_tampered_explicit_kubeconfig_even_for_registered_kind_cluster(tmp_path: Path, capsys):
    """If `--kubeconfig` redirects a registered kind context to a remote server, reject before cluster work."""
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    tampered_kc = tmp_path / "tampered.kubeconfig"
    tampered_kc.write_text(
        _make_kubeconfig_yaml("kind-dr-doom", "https://prod.example.invalid:6443"),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    called = False

    def _forbid(_req, _kc):
        nonlocal called
        called = True
        raise AssertionError("must not run when explicit kubeconfig is tampered")

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--kubeconfig",
            str(tampered_kc),
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
        ],
        tmp_path,
        replay_factory=_forbid,
    )
    err = capsys.readouterr().err
    assert code == replay_cli.EXIT_INVALID_INPUT
    assert not called
    assert "non-local endpoint" in err


def test_accepts_explicit_kubeconfig_matching_verified_local_kind_loopback(tmp_path: Path):
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    matching_kc = tmp_path / "matching.kubeconfig"
    matching_kc.write_text(
        _make_kubeconfig_yaml("kind-dr-doom", "https://127.0.0.1:6443"),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    received_kc: list[Path] = []

    def _factory(_req, verified_kc: Path):
        received_kc.append(verified_kc)

        async def _pass(rdoc: dict[str, Any], _ns: str) -> ReplayResult:
            return ReplayResult(
                ReplayVerdict.PASS,
                "all_requests_completed",
                _fake_evidence(rdoc),
                _fake_evidence(rdoc, with_rollout=True),
            )

        return _pass

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--kubeconfig",
            str(matching_kc),
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
        ],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == 0
    # Uses the verified private kubeconfig built by local_kind_config, never the untrusted path.
    assert len(received_kc) == 1
    assert received_kc[0] != matching_kc


# ---------------------------------------------------------------------------
# 3. Pre-flight validation & OSError handling BEFORE cluster work
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label,mutator,context,digest_fn,extra_args,expected_err",
    [
        ("non_kind_context", lambda d: d, "prod-cluster", _ok_digest, [], "kind-"),
        ("empty_kind_suffix", lambda d: d, "kind-", _ok_digest, [], "kind-"),
        ("wrong_schema_version", lambda d: d | {"schema_version": 2}, "kind-dr-doom", _ok_digest, [], "unsupported replay recipe version"),
        ("unsupported_predicate", lambda d: d | {"failure_predicate": "p99_latency"}, "kind-dr-doom", _ok_digest, [], "unsupported replay failure predicate"),
        ("synthetic_recipe_rejected", lambda d: d | {"synthetic": True}, "kind-dr-doom", _ok_digest, [], "non-synthetic"),
        ("image_digest_mismatch", lambda d: d, "kind-dr-doom", lambda _img: OTHER_DIGEST, [], "digest mismatch"),
        ("same_repair_mode", lambda d: d, "kind-dr-doom", _ok_digest, ["--repair-mode", "prestop_sleep"], "must differ"),
        ("repair_mode_wrong_attempts", lambda d: d, "kind-dr-doom", _ok_digest, ["--repair-mode", "sleep_then_drain", "--attempts", "2"], "requires 3"),
        ("invalid_attempts_zero", lambda d: d, "kind-dr-doom", _ok_digest, ["--attempts", "0"], "positive integer"),
        ("deadline_above_20min_cap", lambda d: d, "kind-dr-doom", _ok_digest, ["--reduce", "--reduce-deadline-seconds", "1500"], "reduce-deadline-seconds"),
    ],
)
def test_preflight_validation_rejects_before_cluster_work(
    tmp_path: Path,
    capsys,
    label: str,
    mutator,
    context: str,
    digest_fn,
    extra_args: list[str],
    expected_err: str,
):
    doc = mutator(_make_recorded_recipe_dict())
    recipe_file = _write_recipe(tmp_path, doc, f"{label}.yaml")
    out_dir = tmp_path / "out"
    called = False

    def _forbid_cluster(_req, _kc):
        nonlocal called
        called = True
        raise AssertionError("cluster replay must never be invoked on invalid inputs")

    code = _run_cli(
        [str(recipe_file), "--context", context, "--image", "dr-doom-sample:local", "--output-dir", str(out_dir), *extra_args],
        tmp_path,
        replay_factory=_forbid_cluster,
        inspect_image_digest=digest_fn,
    )
    err = capsys.readouterr().err
    assert code == replay_cli.EXIT_INVALID_INPUT
    assert not called
    assert expected_err in err
    assert not (out_dir / "replay-report.json").exists()


def test_repair_mode_disallows_demo_only_none(tmp_path: Path, capsys):
    """Deepak review LOW #2: `none` is demo-only and cannot be selected as `--repair-mode`."""
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    parser = replay_cli.build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(
            [
                str(recipe_file),
                "--context",
                "kind-dr-doom",
                "--image",
                "dr-doom-sample:local",
                "--output-dir",
                str(tmp_path / "out"),
                "--repair-mode",
                "none",
            ]
        )
    assert exc_info.value.code == 2
    assert "invalid choice: 'none'" in capsys.readouterr().err


def test_output_dir_oserror_exits_cleanly_with_code_2(tmp_path: Path, capsys):
    """Deepak review LOW #3: OSError creating --output-dir prints clean error and exits 2."""
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    # A regular file blocking output_dir creation triggers FileExistsError / OSError.
    blocking_file = tmp_path / "not-a-dir"
    blocking_file.write_text("file", encoding="utf-8")

    def _factory(_req, _kc):
        async def _pass(rdoc: dict[str, Any], _ns: str) -> ReplayResult:
            return ReplayResult(ReplayVerdict.PASS, "ok", _fake_evidence(rdoc), _fake_evidence(rdoc, with_rollout=True))

        return _pass

    code = _run_cli(
        [str(recipe_file), "--context", "kind-dr-doom", "--image", "dr-doom-sample:local", "--output-dir", str(blocking_file)],
        tmp_path,
        replay_factory=_factory,
    )
    err = capsys.readouterr().err
    assert code == replay_cli.EXIT_INVALID_INPUT
    assert "doom replay: error:" in err


def test_missing_recipe_file_rejected_before_cluster_work(tmp_path: Path, capsys):
    called = False

    def _forbid(_req, _kc):
        nonlocal called
        called = True
        raise AssertionError("should not invoke cluster")

    code = _run_cli(
        [str(tmp_path / "nope.yaml"), "--context", "kind-dr-doom", "--image", "dr-doom-sample:local", "--output-dir", str(tmp_path / "out")],
        tmp_path,
        replay_factory=_forbid,
    )
    assert code == replay_cli.EXIT_INVALID_INPUT
    assert not called
    assert "not found" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 4. Single / multi-attempt replay verdicts (PASS / FAIL / INCONCLUSIVE) & JSON/YAML
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("filename", ["recipe.yaml", "recipe.json"])
@pytest.mark.parametrize(
    "verdict,reason,expected_exit",
    [
        (ReplayVerdict.PASS, "all_requests_completed", 0),
        (ReplayVerdict.FAIL, "failure_predicate_matched", 1),
        (ReplayVerdict.INCONCLUSIVE, "baseline_invalid", 2),
        (ReplayVerdict.INCONCLUSIVE, "rollout_evidence_incomplete", 2),
    ],
)
def test_single_replay_verdicts_and_provenance_preserved(
    tmp_path: Path,
    filename: str,
    verdict: ReplayVerdict,
    reason: str,
    expected_exit: int,
):
    doc = _make_recorded_recipe_dict()
    recipe_file = _write_recipe(tmp_path, doc, filename)
    out_dir = tmp_path / "out"
    seen_namespaces: list[str] = []

    def _factory(_req, _kc):
        async def _replay(rdoc: dict[str, Any], namespace: str) -> ReplayResult:
            seen_namespaces.append(namespace)
            baseline = _fake_evidence(rdoc, drop_ids={"req-0002"} if reason == "baseline_invalid" else set())
            rollout = (
                None
                if reason == "baseline_invalid"
                else _fake_evidence(
                    rdoc,
                    drop_ids={"req-0003"} if verdict is ReplayVerdict.FAIL else set(),
                    with_rollout=(reason != "rollout_evidence_incomplete"),
                )
            )
            return ReplayResult(verdict, reason, baseline, rollout)

        return _replay

    code = _run_cli(
        [str(recipe_file), "--context", "kind-dr-doom", "--image", "dr-doom-sample:local", "--output-dir", str(out_dir), "--json"],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == expected_exit
    assert len(seen_namespaces) == 1
    assert seen_namespaces[0].startswith("reduce-")

    report = json.loads((out_dir / "replay-report.json").read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["mode"] == "replay"
    assert report["verdict"] == verdict.value
    assert report["exit_code"] == expected_exit
    assert report["target"]["flagsmith_credentials_used"] is False
    assert report["recipe"]["request_count"] == 6
    assert report["recipe"]["provenance"]["reduction"]["reduced"] is True
    assert report["recipe"]["provenance"]["provenance"]["origin"] == "live_kind_reduction"
    assert len(report["attempts"]) == 1
    assert report["attempts"][0]["namespace"] == seen_namespaces[0]
    assert report["attempts"][0]["baseline"] is not None


def test_runtime_exception_becomes_inconclusive_exit_2_with_report(tmp_path: Path):
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    out_dir = tmp_path / "out"

    def _factory(_req, _kc):
        async def _boom(_doc: dict[str, Any], _ns: str) -> ReplayResult:
            raise RuntimeError("apiserver unreachable")

        return _boom

    code = _run_cli(
        [str(recipe_file), "--context", "kind-dr-doom", "--image", "dr-doom-sample:local", "--output-dir", str(out_dir)],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == 2
    report = json.loads((out_dir / "replay-report.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "INCONCLUSIVE"
    assert "replay_runtime_error:RuntimeError" in report["attempts"][0]["reason"]


# ---------------------------------------------------------------------------
# 5. Repair comparison mode (`--repair-mode`): strict 3x3 & trace-order pin
# ---------------------------------------------------------------------------


def test_repair_mode_verified_repair_3x3_holds_workload_fixed_and_pins_trace_order(tmp_path: Path):
    doc = _make_recorded_recipe_dict()
    recipe_file = _write_recipe(tmp_path, doc)
    out_dir = tmp_path / "out"
    seen: list[tuple[dict[str, Any], str]] = []

    def _factory(_req, _kc):
        async def _replay(rdoc: dict[str, Any], namespace: str) -> ReplayResult:
            seen.append((copy.deepcopy(rdoc), namespace))
            if rdoc["shutdown_mode"] == "prestop_sleep":
                return ReplayResult(
                    ReplayVerdict.FAIL,
                    "failure_predicate_matched",
                    _fake_evidence(rdoc),
                    _fake_evidence(rdoc, drop_ids={"req-0003", "req-0004"}, with_rollout=True),
                )
            return ReplayResult(
                ReplayVerdict.PASS,
                "all_requests_completed",
                _fake_evidence(rdoc),
                _fake_evidence(rdoc, with_rollout=True),
            )

        return _replay

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
            "--repair-mode",
            "sleep_then_drain",
        ],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == 0
    assert len(seen) == 6
    assert len({ns for _, ns in seen}) == 6
    assert all(ns.startswith("reduce-") for _, ns in seen)
    # Pin sequential order assumed by _run_repair_with_trace (Deepak review): 3 losing then 3 repair.
    assert [rdoc["shutdown_mode"] for rdoc, _ in seen] == ["prestop_sleep"] * 3 + ["sleep_then_drain"] * 3
    for rdoc, _ in seen:
        assert rdoc["requests"] == doc["requests"]
        assert rdoc["client_settings"] == doc["client_settings"]
        assert rdoc["rollout_offset_ms"] == doc["rollout_offset_ms"]

    report = json.loads((out_dir / "replay-report.json").read_text(encoding="utf-8"))
    assert report["mode"] == "repair"
    assert report["verdict"] == "verified_repair"
    assert report["repair"]["losing_mode"] == "prestop_sleep"
    assert report["repair"]["repair_mode"] == "sleep_then_drain"
    assert [r["verdict"] for r in report["repair"]["losing"]] == ["FAIL", "FAIL", "FAIL"]
    assert [r["verdict"] for r in report["repair"]["repair"]] == ["PASS", "PASS", "PASS"]
    assert [r["namespace"] for r in report["repair"]["losing"]] == [ns for _, ns in seen[:3]]
    assert [r["namespace"] for r in report["repair"]["repair"]] == [ns for _, ns in seen[3:]]
    assert all(r["baseline"] is not None and r["rollout"] is not None for r in report["repair"]["losing"])
    assert all(r["baseline"] is not None and r["rollout"] is not None for r in report["repair"]["repair"])
    assert report["recipe"]["provenance"]["reduction"]["reduced"] is True


def test_repair_mode_partial_failure_is_not_verified_exit_1(tmp_path: Path):
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    out_dir = tmp_path / "out"
    losing_call = 0

    def _factory(_req, _kc):
        async def _replay(rdoc: dict[str, Any], _ns: str) -> ReplayResult:
            nonlocal losing_call
            if rdoc["shutdown_mode"] == "prestop_sleep":
                losing_call += 1
                v = ReplayVerdict.PASS if losing_call == 2 else ReplayVerdict.FAIL
                return ReplayResult(v, "mixed", _fake_evidence(rdoc), _fake_evidence(rdoc, with_rollout=True))
            return ReplayResult(ReplayVerdict.PASS, "ok", _fake_evidence(rdoc), _fake_evidence(rdoc, with_rollout=True))

        return _replay

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
            "--repair-mode",
            "sleep_then_drain",
        ],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == 1
    report = json.loads((out_dir / "replay-report.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "repair_not_verified"


def test_repair_mode_inconclusive_never_marked_verified_exit_2(tmp_path: Path):
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    out_dir = tmp_path / "out"

    def _factory(_req, _kc):
        async def _replay(rdoc: dict[str, Any], _ns: str) -> ReplayResult:
            if rdoc["shutdown_mode"] == "sleep_then_drain":
                return ReplayResult(ReplayVerdict.INCONCLUSIVE, "baseline_invalid", _fake_evidence(rdoc), None)
            return ReplayResult(ReplayVerdict.FAIL, "drop", _fake_evidence(rdoc), _fake_evidence(rdoc, with_rollout=True))

        return _replay

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
            "--repair-mode",
            "sleep_then_drain",
        ],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == 2
    report = json.loads((out_dir / "replay-report.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "inconclusive"


# ---------------------------------------------------------------------------
# 6. Explicit `--reduce` option + zero-mock local-HTTP end-to-end integration
# ---------------------------------------------------------------------------


def test_reduce_and_repair_short_circuits_on_inconclusive_baseline(tmp_path: Path):
    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    out_dir = tmp_path / "out"
    calls = 0

    def _factory(_req, _kc):
        async def _inconclusive(rdoc: dict[str, Any], _ns: str) -> ReplayResult:
            nonlocal calls
            calls += 1
            return ReplayResult(ReplayVerdict.INCONCLUSIVE, "baseline_invalid", _fake_evidence(rdoc), None)

        return _inconclusive

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
            "--reduce",
            "--repair-mode",
            "sleep_then_drain",
        ],
        tmp_path,
        replay_factory=_factory,
    )
    assert code == 2
    assert calls == 1  # Does not waste 6 additional cluster replays after baseline_inconclusive
    report = json.loads((out_dir / "replay-report.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "inconclusive"
    assert "repair" not in report
    assert report["reduction"]["stopping_reason"] == "baseline_inconclusive"


def test_zero_mock_local_http_reduce_and_repair_cli_workflow(tmp_path: Path, monkeypatch):
    """End-to-end zero-mock check: real SampleServiceController + real runner.replay + real compare_repair."""
    # Prove Flagsmith env vars are ignored and never leak into reports or reduced YAML.
    monkeypatch.setenv("FLAGSMITH_ENVIRONMENT_KEY", "ser.SHOULD_NEVER_BE_USED_OR_LOGGED")

    recipe_dict = build_reproducible_failing_recipe(image_digest=REAL_DIGEST, shutdown_mode="prestop_sleep")
    recipe_file = _write_recipe(tmp_path, recipe_dict, "failing.json")
    out_dir = tmp_path / "out"

    code = _run_cli(
        [
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
            "--reduce",
            "--repair-mode",
            "sleep_then_drain",
        ],
        tmp_path,
        replay_factory=lambda _req, _kc: local_http_replay_callable(time_scale=0.015),
    )
    assert code == 0

    report_text = (out_dir / "replay-report.json").read_text(encoding="utf-8")
    assert "SHOULD_NEVER_BE_USED_OR_LOGGED" not in report_text
    report = json.loads(report_text)
    assert report["mode"] == "reduce_and_repair"
    assert report["verdict"] == "verified_repair"
    assert report["target"]["flagsmith_credentials_used"] is False
    assert report["reduction"]["reduced"] is True
    assert report["reduction"]["exported_requests"] < report["reduction"]["original_requests"]
    assert [r["verdict"] for r in report["repair"]["losing"]] == ["FAIL", "FAIL", "FAIL"]
    assert [r["verdict"] for r in report["repair"]["repair"]] == ["PASS", "PASS", "PASS"]

    reduced_yaml_path = out_dir / "reduced-recipe.yaml"
    assert reduced_yaml_path.is_file()
    reduced_yaml_text = reduced_yaml_path.read_text(encoding="utf-8")
    assert "SHOULD_NEVER_BE_USED_OR_LOGGED" not in reduced_yaml_text
    reloaded = load_recipe(yaml.safe_load(reduced_yaml_text))
    assert reloaded.synthetic is False
    assert reloaded.image_digest == REAL_DIGEST


# ---------------------------------------------------------------------------
# 7. Real shared `doom` CLI dispatcher integration (#21/#22)
# ---------------------------------------------------------------------------


def test_real_shared_doom_dispatcher_help_and_dispatch(tmp_path: Path, capsys, monkeypatch):
    """Verify `doom replay` plugs directly into `doom.cli.main` from #29."""
    with pytest.raises(SystemExit) as exc_info:
        doom_cli.main(["replay", "--help"])
    assert exc_info.value.code == 0
    assert "--repair-mode" in capsys.readouterr().out

    recipe_file = _write_recipe(tmp_path, _make_recorded_recipe_dict())
    out_dir = tmp_path / "dispatch-out"

    orig_run = replay_cli.run_command

    def _patched_run(args: argparse.Namespace) -> int:
        def _factory(_req, _kc):
            async def _pass(rdoc: dict[str, Any], _ns: str) -> ReplayResult:
                return ReplayResult(
                    ReplayVerdict.PASS,
                    "all_requests_completed",
                    _fake_evidence(rdoc),
                    _fake_evidence(rdoc, with_rollout=True),
                )

            return _pass

        return orig_run(
            args,
            replay_factory=_factory,
            inspect_image_digest=_ok_digest,
            kind_config_provider=_fake_kind_config_provider(tmp_path),
        )

    monkeypatch.setattr(replay_cli, "run_command", _patched_run)
    exit_code = doom_cli.main(
        [
            "replay",
            str(recipe_file),
            "--context",
            "kind-dr-doom",
            "--image",
            "dr-doom-sample:local",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert exit_code == 0
    assert (out_dir / "replay-report.json").is_file()
