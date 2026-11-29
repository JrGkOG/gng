import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from doom.cli import build_parser
from experiments.compare_cli import run_campaign, run_command
from experiments.compare_protocol import frozen_profile
from experiments.compare_store import Campaign, open_campaign, read_results, used_seeds
from runner.evidence import PodObservation
from runner.lab_policy import LabPolicy
from runner.ledger import ConversionReceipt
from runner.profiles import TrafficProfile
from runner.rehearsal import RolloutEvidence
from runner.rollout import RolloutTiming
from runner.scored_run import SampleTarget, ServiceEvidence
from runner.workload import plan_workload

SHORT = frozen_profile("c06-v1-fallback", TrafficProfile.SHORT_API)
CAMPAIGN = Campaign("c06-v1-fallback", "lab-short", "short_api", "dr-doom-sample:local", "sha256:abc")


def tiny_plans(frozen, seeds):
    """One request and a 5 ms rollout offset, so a fake run takes milliseconds."""
    return tuple(
        (plan_workload(frozen.profile, seed=seed, request_count=1, request_interval_ms=0,
                       rollout_window_ms=(5, 5)), frozen.client)
        for seed in seeds
    )


def fake_prepare(applied_mode_for=lambda identity, assigned: assigned, assigned_modes=None):
    @asynccontextmanager
    async def prepare(namespace, identity):
        assigned = assigned_modes[identity.identifier]

        async def rollout(_started_at):
            return RolloutEvidence((PodObservation("old", "deleted", 20),), RolloutTiming(5, 10, 20))

        async def collect():
            return ServiceEvidence(
                frozenset({"old"}),
                (PodObservation("old", "shutdown_mode_applied", 6, applied_mode_for(identity, assigned)),),
                frozenset({"request-0001"}),
            )

        yield SampleTarget(lambda c, _: c.build_request("GET", "http://sample.test/"), rollout, collect)

    return prepare


class Recorder:
    def __init__(self, mode="sleep_then_drain"):
        self.mode = mode
        self.assigned = {}
        self.published = []

    async def assign(self, identity):
        self.assigned[identity.identifier] = self.mode
        return self.mode

    async def publish(self, identity, event):
        self.published.append((identity.identifier, event))
        return ConversionReceipt(f"evt-{len(self.published)}", "delivered", 1, None)


def run(root, recorder, *, runs=1, enabled=None, applied_mode_for=None, assign=None):
    async def always_on():
        return True

    kwargs = {} if applied_mode_for is None else {"applied_mode_for": applied_mode_for}
    return asyncio.run(run_campaign(
        root, SHORT, "c06-v1-fallback", runs,
        assign=assign or recorder.assign, enabled=enabled or always_on, publish=recorder.publish,
        prepare=fake_prepare(assigned_modes=recorder.assigned, **kwargs),
        plan_builder=tiny_plans, rehearsal_deadline_seconds=2, lane_deadline_seconds=5,
        client_factory=lambda _: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
    ))


@pytest.fixture
def root(tmp_path):
    open_campaign(tmp_path, CAMPAIGN)
    return tmp_path


def test_batch_written_before_first_assign(root):
    recorder = Recorder()

    async def assign(identity):
        assert (root / "batches" / "0001.json").exists()
        return await recorder.assign(identity)

    assert run(root, recorder, assign=assign) == 0


def test_converted_run_publishes_once_and_records_result(root):
    recorder = Recorder()

    assert run(root, recorder) == 0

    [row] = read_results(root)
    assert recorder.published == [
        (row["identity"], "zero_dropped_requests"), (row["identity"], "handoff_within_60_seconds"),
    ]
    assert row["status"] == "completed"
    assert (row["assigned_mode"], row["eligible"], row["converted"]) == ("sleep_then_drain", True, True)
    assert row["seed"] == 1001
    assert row["identity"] == f"sim-short_api-{row['run_id']}"


def test_mode_mismatch_never_publishes(root):
    recorder = Recorder()

    run(root, recorder, applied_mode_for=lambda identity, assigned: "drain_then_exit")

    [row] = read_results(root)
    assert recorder.published == []
    assert (row["eligible"], row["reason"]) == (False, "mode_mismatch")


def test_fallback_assignment_never_publishes(root):
    recorder = Recorder()
    decision = SimpleNamespace(mode="prestop_sleep", source="fallback", fallback_reason="local_environment_stale")
    policy = LabPolicy(SimpleNamespace(lookup=lambda identity, traits: decision, rehearsals_enabled=None))

    assert run(root, recorder, assign=policy.assign) == 1

    [row] = read_results(root)
    assert recorder.published == []
    assert row["status"] == "errored"
    assert row["assigned_mode"] is None


def test_gate_off_midway_cancels_rest_and_keeps_seeds(root):
    recorder = Recorder()
    checks = []

    async def enabled():
        checks.append(1)
        return len(checks) <= 2  # the first run passes both of its checkpoints

    assert run(root, recorder, runs=6, enabled=enabled) == 1

    rows = read_results(root)
    assert [row["status"] for row in rows].count("canceled") >= 1
    assert all(row["status"] != "completed" or row["converted"] for row in rows)
    assert len(recorder.published) == sum(row["status"] == "completed" for row in rows)
    assert used_seeds(root) == frozenset(range(1001, 1007))


def test_post_assignment_error_keeps_arm(root):
    recorder = Recorder()

    def bad_mode(_identity, _assigned):
        raise RuntimeError("collection failed after assignment")

    assert run(root, recorder, applied_mode_for=bad_mode) == 1
    [row] = read_results(root)
    assert (row["status"], row["assigned_mode"]) == ("errored", "sleep_then_drain")
    assert not recorder.published


def test_gate_cancel_preserves_only_assignments_that_happened(root):
    recorder = Recorder()

    async def enabled():
        return not recorder.assigned

    assert run(root, recorder, runs=2, enabled=enabled) == 1
    assigned, unassigned = read_results(root)
    assert (assigned["status"], assigned["assigned_mode"]) == ("canceled", "sleep_then_drain")
    assert (unassigned["status"], unassigned["assigned_mode"]) == ("canceled", None)
    assert not recorder.published


def test_second_invocation_takes_fresh_seeds(root):
    recorder = Recorder()
    run(root, recorder, runs=2)
    run(root, recorder, runs=1)

    assert [row["seed"] for row in read_results(root)] == [1001, 1002, 1003]


def test_dispatcher_exposes_compare():
    args = build_parser().parse_args(["compare", "report", "--campaign", "x"])

    assert getattr(args, "_missing", None) is None


def test_report_subcommand_writes_comparison_json(root, capsys):
    run(root, Recorder())
    args = build_parser().parse_args(["compare", "report", "--campaign", str(root), "--json"])

    assert run_command(args) == 0

    report = json.loads((root / "comparison.json").read_text())
    assert report["arms"]["sleep_then_drain"]["valid"] == 0
    assert report["exclusions"] == {"delivery_missing": 1}
    assert json.loads(capsys.readouterr().out)["protocol"] == "c06-v1-fallback"


def test_run_refuses_environment_that_does_not_match_profile(tmp_path, capsys):
    args = build_parser().parse_args([
        "compare", "run", "--context", "kind-dr-doom", "--environment", "unconfigured",
        "--profile", "short_api", "--protocol", "c06-v1-fallback", "--image", "dr-doom-sample:local",
        "--campaign", str(tmp_path / "c"), "--runs", "1",
    ])

    assert run_command(args) == 2

    assert "lab-short" in capsys.readouterr().err
    assert not (tmp_path / "c").exists()


@pytest.mark.parametrize(
    ("document_name", "expected_error"),
    [("lab-short", "key belongs to environment"), ("Development", "rehearsals_enabled is off")],
)
def test_development_refuses_a_mismatched_key_or_closed_gate(
    tmp_path, monkeypatch, capsys, document_name, expected_error,
):
    from flagsmith_integration.adapter import PolicyAdapter

    fixture = Path(__file__).parents[2] / "flagsmith_integration/fixtures/environment.lab-short.synthetic.json"
    document = json.loads(fixture.read_text())
    document["name"] = document_name
    mode = next(state for state in document["feature_states"] if state["feature"]["name"] == "shutdown_mode")
    mode["metadata"] = {"experiment": {"in_experiment": True, "id": 1}}
    monkeypatch.setenv("FLAGSMITH_ENVIRONMENT_KEY", "ser.test")
    monkeypatch.setattr("experiments.compare_cli.fetch_environment_document", lambda key: document)
    adapter = SimpleNamespace(
        rehearsals_enabled=lambda: SimpleNamespace(enabled=False, reason="rehearsals_disabled"),
        close=lambda: None,
    )
    monkeypatch.setattr(PolicyAdapter, "local", lambda key: adapter)
    campaign = tmp_path / "campaign"
    args = build_parser().parse_args([
        "compare", "run", "--context", "kind-dr-doom", "--environment", "Development",
        "--profile", "short_api", "--protocol", "c06-v1-fallback", "--image", "dr-doom-sample:local",
        "--campaign", str(campaign), "--runs", "1",
    ])

    assert run_command(args) == 2
    assert expected_error in capsys.readouterr().err
    assert not campaign.exists()


def test_report_on_missing_campaign_is_exit_2(tmp_path, capsys):
    args = build_parser().parse_args(["compare", "report", "--campaign", str(tmp_path / "nope")])

    assert run_command(args) == 2
    assert "doom compare" in capsys.readouterr().err
