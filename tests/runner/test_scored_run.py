from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx

from runner.evidence import PodObservation
from runner.ledger import ConversionReceipt, EvidenceLedger
from runner.profiles import ClientSettings, TrafficProfile
from runner.rehearsal import RolloutEvidence
from runner.rollout import RolloutTiming
from runner.scored_run import SampleTarget, ServiceEvidence, build_frozen_batch, run_scored
from runner.workload import plan_workload


class ScoredRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_assignment_stays_out_of_deploy_and_conversion_follows_persisted_evidence(self):
        temporary = self.enterContext(TemporaryDirectory())
        ledger = EvidenceLedger(Path(temporary) / "evidence.sqlite")
        plan = plan_workload(TrafficProfile.SHORT_API, seed=1, request_count=1,
                             request_interval_ms=0, rollout_window_ms=(5, 5))
        lifecycle = []

        async def checkpoint():
            lifecycle.append("checkpoint")

        async def assign(identity):
            lifecycle.append(identity.identifier)
            return "sleep_then_drain"

        async def rollout(_started_at):
            self.assertEqual(lifecycle[-1], "checkpoint")
            return RolloutEvidence((PodObservation("old", "deleted", 20),), RolloutTiming(5, 10, 20))

        async def collect():
            return ServiceEvidence(
                frozenset({"old"}),
                (PodObservation("old", "shutdown_mode_applied", 6, "sleep_then_drain"),),
                frozenset({"request-0001"}),
            )

        @asynccontextmanager
        async def prepare(namespace, identity):
            self.assertEqual(namespace, "lane-1")
            self.assertEqual(identity.identifier, "sim-short_api-example-1")
            yield SampleTarget(lambda c, _: c.build_request("GET", "http://sample.test/"), rollout, collect)
            lifecycle.append("cleaned")

        async def publish(identity, event):
            self.assertEqual(identity.identifier, "sim-short_api-example-1")
            self.assertEqual(ledger.read_run("example-1")["state"], "completed")
            self.assertIn(lifecycle[-1], ("cleaned", "published:zero_dropped_requests"))
            lifecycle.append(f"published:{event}")
            if event == "zero_dropped_requests":
                return ConversionReceipt("event-123", "pending", 2, "unavailable")
            return ConversionReceipt("event-456", "delivered", 1, None)

        result = await run_scored(
            run_id="example-1", namespace="lane-1", plan=plan,
            client_settings=ClientSettings(1, 1, 0, 2000), ledger=ledger,
            assign=assign, prepare=prepare, checkpoint=checkpoint, publish=publish,
            rehearsal_deadline_seconds=1,
            client_factory=lambda _: httpx.AsyncClient(
                transport=httpx.MockTransport(lambda request: httpx.Response(200)),
            ),
        )
        self.assertTrue(result.score.converted)
        self.assertTrue(result.handoff.converted)
        self.assertEqual(lifecycle[-2:], ["published:zero_dropped_requests", "published:handoff_within_60_seconds"])
        saved = ledger.read_run("example-1")
        self.assertEqual(saved["conversion_receipt"], {
            "event_id": "event-123", "status": "pending", "attempts": 2, "last_error": "unavailable",
        })
        self.assertEqual(saved["handoff_receipt"], {
            "event_id": "event-456", "status": "delivered", "attempts": 1, "last_error": None,
        })

    def test_new_batches_get_distinct_run_ids_even_for_identical_workloads(self):
        from runner.identity import lab_identity

        profile = TrafficProfile.SHORT_API
        plan = plan_workload(profile, seed=42, request_count=1,
                             request_interval_ms=0, rollout_window_ms=(5, 5))
        workload = (plan, ClientSettings(1, 1, 0, 2000))
        first = build_frozen_batch("protocol-1", [workload, workload])
        second = build_frozen_batch("protocol-1", [workload])
        fallback = build_frozen_batch("protocol-2", [workload])
        runs = first.runs + second.runs + fallback.runs
        self.assertEqual(len({lab_identity(profile, run.run_id).identifier for run in runs}), 4)
        self.assertTrue(all(run.plan == plan for run in runs))
