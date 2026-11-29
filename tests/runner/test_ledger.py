from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from runner.evidence import PodObservation, RequestObservation, RequestOutcome
from runner.ledger import EvidenceLedger
from runner.profiles import ClientSettings, TrafficProfile
from runner.rollout import RolloutTiming
from runner.workload import plan_workload


class EvidenceLedgerTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "evidence.sqlite"
        self.ledger = EvidenceLedger(self.path)
        self.plan = plan_workload(
            TrafficProfile.SHORT_API, seed=2**100, request_count=2,
            request_interval_ms=20, rollout_window_ms=(5, 10),
        )
        self.ledger.start_run("run-1", self.plan, ClientSettings(2, 2, 0, 2_000))
        self.completed = RequestObservation(
            self.plan.requests[0].request_id, RequestOutcome.COMPLETED, 200, sent_offset_ms=1, finished_offset_ms=120,
        )

    def test_reopened_ledger_keeps_plan_and_terminal_evidence(self):
        self.ledger.finish_run("run-1", [self.completed])
        snapshot = EvidenceLedger(self.path).read_run("run-1")
        self.assertEqual(snapshot["seed"], self.plan.seed)
        self.assertEqual(snapshot["state"], "completed")
        self.assertEqual(snapshot["max_keepalive_connections"], 0)
        self.assertEqual(snapshot["requests"][0]["sent_offset_ms"], 1)
        self.assertEqual(snapshot["requests"][0]["finished_offset_ms"], 120)
        self.assertEqual([r["outcome"] for r in snapshot["requests"]], ["completed", "unobserved"])

    def test_bad_finalization_rolls_back_and_retry_is_idempotent(self):
        unplanned = RequestObservation("unplanned", RequestOutcome.COMPLETED, 200)
        with self.assertRaisesRegex(ValueError, "unplanned"):
            self.ledger.finish_run("run-1", [self.completed, unplanned])
        snapshot = self.ledger.read_run("run-1")
        self.assertEqual(snapshot["state"], "running")
        self.assertTrue(all(r["outcome"] is None for r in snapshot["requests"]))
        self.ledger.finish_run("run-1", [self.completed])
        self.ledger.finish_run("run-1", [self.completed])
        with self.assertRaisesRegex(ValueError, "different evidence"):
            self.ledger.finish_run("run-1", [])

    def test_database_failure_rolls_back_a_partial_write(self):
        with sqlite3.connect(self.path) as connection:
            connection.execute("""
                CREATE TRIGGER reject_second_request BEFORE UPDATE ON requests
                WHEN OLD.position = 1
                BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.ledger.finish_run("run-1", [self.completed])
        snapshot = self.ledger.read_run("run-1")
        self.assertEqual(snapshot["state"], "running")
        self.assertTrue(all(r["outcome"] is None for r in snapshot["requests"]))

    def test_reopened_ledger_keeps_pod_events_and_separate_rollout_clocks(self):
        events = [PodObservation("old", "shutdown_mode_applied", 20, "sleep_then_drain"),
                  PodObservation("new", "endpoint_ready", 25),
                  PodObservation("old", "deleted", 100)]
        timing = RolloutTiming(10, 30, 100)
        self.ledger.finish_run("run-1", [self.completed], pod_events=events, timing=timing)
        self.ledger.finish_run("run-1", [self.completed], pod_events=events, timing=timing)
        snapshot = EvidenceLedger(self.path).read_run("run-1")
        self.assertEqual([event["kind"] for event in snapshot["pod_events"]],
                         ["shutdown_mode_applied", "endpoint_ready", "deleted"])
        self.assertEqual(snapshot["pod_events"][0]["applied_mode"], "sleep_then_drain")
        self.assertEqual(snapshot["rollout_timing"]["deployment_complete_offset_ms"], 30)
        self.assertEqual(snapshot["rollout_timing"]["guardrail_complete_offset_ms"], 100)
        with self.assertRaisesRegex(ValueError, "different evidence"):
            self.ledger.finish_run("run-1", [self.completed], pod_events=events[:-1], timing=timing)

    def test_invalid_clock_rolls_back_pod_and_request_evidence(self):
        events = [PodObservation("old", "deleted", 5)]
        with self.assertRaises(sqlite3.IntegrityError):
            self.ledger.finish_run(
                "run-1", [self.completed], pod_events=events, timing=RolloutTiming(20, 30, 5),
            )
        snapshot = self.ledger.read_run("run-1")
        self.assertEqual(snapshot["state"], "running")
        self.assertEqual(snapshot["pod_events"], [])
        self.assertIsNone(snapshot["requests"][0]["outcome"])

    def test_migrates_version_one_without_losing_existing_runs(self):
        with sqlite3.connect(self.path) as connection:
            connection.execute("DROP TABLE pod_events")
            connection.execute("DROP TABLE rollout_timings")
            connection.execute("ALTER TABLE requests DROP COLUMN sent_offset_ms")
            connection.execute("ALTER TABLE requests DROP COLUMN finished_offset_ms")
            connection.execute("ALTER TABLE runs DROP COLUMN conversion_receipt")
            connection.execute("ALTER TABLE runs DROP COLUMN handoff_receipt")
            connection.execute("PRAGMA user_version = 1")
        snapshot = EvidenceLedger(self.path).read_run("run-1")
        self.assertEqual(snapshot["state"], "running")
        self.assertEqual(len(snapshot["requests"]), 2)
        self.assertEqual(snapshot["pod_events"], [])
        self.assertIsNone(snapshot["rollout_timing"])

    def test_keeps_publisher_disposition_separate_from_run_state(self):
        from runner.ledger import ConversionReceipt

        with self.assertRaisesRegex(ValueError, "unfinished"):
            self.ledger.record_conversion("run-1", ConversionReceipt("evt", "pending", 0, None))
        self.ledger.finish_run("run-1", [self.completed])
        for status in ("pending", "delivered", "duplicate_suppressed", "rejected"):
            with self.subTest(status=status):
                self.ledger.record_conversion("run-1", ConversionReceipt("evt", status, 2, None))
                saved = EvidenceLedger(self.path).read_run("run-1")
                self.assertEqual(saved["state"], "completed")
                self.assertEqual(saved["conversion_receipt"]["status"], status)
