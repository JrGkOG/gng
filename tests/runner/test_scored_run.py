from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx

from runner.evidence import PodObservation
from runner.ledger import EvidenceLedger
from runner.profiles import ClientSettings, TrafficProfile
from runner.rehearsal import RolloutEvidence
from runner.rollout import RolloutTiming
from runner.scored_run import SampleTarget, ServiceEvidence, run_scored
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
            self.assertEqual(event, "zero_dropped_requests")
            self.assertEqual(ledger.read_run("example-1")["state"], "completed")
            self.assertEqual(lifecycle[-1], "cleaned")
            lifecycle.append("published")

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
        self.assertEqual(lifecycle[-1], "published")
