from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from runner.evidence import RequestObservation, RequestOutcome
from runner.ledger import EvidenceLedger
from runner.profiles import ClientSettings, TrafficProfile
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
            self.plan.requests[0].request_id, RequestOutcome.COMPLETED, 200,
        )

    def test_reopened_ledger_keeps_plan_and_terminal_evidence(self):
        self.ledger.finish_run("run-1", [self.completed])
        snapshot = EvidenceLedger(self.path).read_run("run-1")
        self.assertEqual(snapshot["seed"], self.plan.seed)
        self.assertEqual(snapshot["state"], "completed")
        self.assertEqual(snapshot["max_keepalive_connections"], 0)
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
