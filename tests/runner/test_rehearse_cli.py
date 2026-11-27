from argparse import Namespace
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml
from runner.evidence import PodObservation, RequestObservation, RequestOutcome
from runner.kind_service import local_kind_config
from runner.profiles import ClientSettings, TrafficProfile
from runner.rehearsal import RolloutEvidence
from runner.rehearse_cli import run_command
from runner.rehearsal_export import RehearsalCapture, export_rehearsal
from runner.replay import load_recipe
from runner.rollout import RolloutTiming
from runner.traffic import TimedObservation
from runner.workload import PlannedRequest, WorkloadPlan


OLD_UID = "10b8198b-0e7a-4a6d-96f0-13095f548dda"
NEW_UID = "a8d0d46e-3fee-4f7a-bd40-bd587179951b"
PLAN = WorkloadPlan(
    TrafficProfile.LONG_REQUESTS, 108,
    (PlannedRequest("before", 0, 2_000), PlannedRequest("during", 2_000, 5_000),
     PlannedRequest("after", 15_000, 2_000)),
    1_800,
)


def export(tmp_path, capture, *, errors=None):
    path, verdict = export_rehearsal(
        tmp_path, run_id="offline-test", plan=PLAN,
        settings=ClientSettings(8, 8, 0, 45_000), capture=capture,
        image="dr-doom-sample:local", digest="sha256:" + "a" * 64,
        mode="prestop_sleep", grace_seconds=50, context="kind-test", errors=errors or [],
    )
    return json.loads(path.read_text()), verdict


class RehearseCliTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def test_partial_run_keeps_dispatch_and_never_exports_recipe(self):
        tmp_path = self.directory
        capture = RehearsalCapture()
        row = RequestObservation("before", RequestOutcome.UNOBSERVED,
                                 error_kind="response_not_observed", sent_offset_ms=10)
        capture.observe_request(TimedObservation(row, 10, None))
        record, verdict = export(tmp_path, capture, errors=["rehearsal_error:TimeoutError"])
        assert verdict == "inconclusive"
        assert record["state"] == "error"
        assert record["requests"][0]["sent_offset_ms"] == 10
        assert record["requests"][0]["finished_offset_ms"] is None
        assert all(row["outcome"] == "unobserved" for row in record["requests"])
        assert not (tmp_path / "recipe.yaml").exists()

    def _sample_capture(self):
        capture = RehearsalCapture(old_uids=(OLD_UID,))
        for name, outcome, sent, done, pod_uid in (
            ("before", RequestOutcome.COMPLETED, 1, 2_001, OLD_UID),
            ("during", RequestOutcome.FAILED, 2_010, 6_000, None),
            ("after", RequestOutcome.COMPLETED, 15_010, 17_010, NEW_UID),
        ):
            failed = outcome is RequestOutcome.FAILED
            capture.observe_request(TimedObservation(RequestObservation(
                name, outcome, None if failed else 200, "protocol_error" if failed else None,
                sent, done,
            ), sent, done, pod_uid, not failed))
        capture.observe_rollout(RolloutEvidence(
            (
                PodObservation(OLD_UID, "endpoint_ready", 1_750),
                PodObservation(NEW_UID, "ready", 3_000),
                PodObservation(NEW_UID, "endpoint_ready", 3_100),
                PodObservation(OLD_UID, "shutdown_mode_applied", 3_100, "prestop_sleep"),
                PodObservation(OLD_UID, "endpoint_removed", 14_000),
            ),
            RolloutTiming(1_850, 8_000, 14_900),
        ))
        return capture

    def test_dropped_run_exports_compatible_recipe_and_measured_timeline(self):
        tmp_path = self.directory
        record, verdict = export(tmp_path, self._sample_capture())
        assert verdict == "fail"
        assert record["requests"][1]["error_kind"] == "protocol_error"
        assert record["requests"][1]["accepted_offset_ms"] is None
        assert record["rollout"]["guardrail_complete_offset_ms"] == 14_900
        recipe = load_recipe(yaml.safe_load((tmp_path / "recipe.yaml").read_text()))
        assert recipe.plan == PLAN
        assert json.loads((tmp_path / "evidence.json").read_text())["source"] == "offline"

    def test_unmatched_success_response_is_not_counted_as_completed(self):
        for pod_uid, request_id_matches in ((NEW_UID, False), (None, True)):
            with self.subTest(pod_uid=pod_uid, request_id_matches=request_id_matches):
                capture = self._sample_capture()
                row = capture.requests["during"]
                capture.observe_request(TimedObservation(
                    RequestObservation("during", RequestOutcome.COMPLETED, 200,
                                       sent_offset_ms=row.sent_offset_ms, finished_offset_ms=row.finished_offset_ms),
                    row.sent_offset_ms, row.finished_offset_ms, pod_uid, request_id_matches,
                ))
                record, verdict = export(self.directory, capture)
                self.assertEqual(verdict, "inconclusive")
                self.assertEqual(record["requests"][1]["outcome"], "unobserved")
                self.assertIn("response_identity_unverified", record["errors"])
                self.assertFalse((self.directory / "recipe.yaml").exists())

    def test_invalid_context_is_rejected_before_any_cluster_mutation(self):
        for context in ("production", "kind-missing"):
            with self.subTest(context=context), patch("subprocess.run") as commands:
                commands.return_value = subprocess.CompletedProcess([], 0, stdout="registered\n")
                with self.assertRaisesRegex(ValueError, "kind"):
                    with local_kind_config(context):
                        self.fail("an unapproved context was accepted")
                if context == "production":
                    commands.assert_not_called()
                else:
                    commands.assert_called_once()
                    self.assertEqual(commands.call_args.args[0], ("kind", "get", "clusters"))

    def test_dispatcher_entry_returns_usage_error_without_traceback(self):
        args = Namespace(context="production", profile="short_api", seed=1, image="sample:local",
                         out=self.directory / "rejected", mode="sleep_then_drain")
        stderr = StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(run_command(args), 2)
        self.assertIn("explicit local kind context is required", stderr.getvalue())
        self.assertFalse(args.out.exists())
