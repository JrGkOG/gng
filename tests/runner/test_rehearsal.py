import asyncio
import unittest

import httpx

from runner.profiles import ClientSettings, TrafficProfile
from runner.rehearsal import RolloutEvidence, rehearse
from runner.rollout import RolloutTiming
from runner.workload import plan_workload


class RehearsalTests(unittest.IsolatedAsyncioTestCase):
    async def test_rollout_starts_while_request_is_in_progress(self):
        sent, rolled = asyncio.Event(), asyncio.Event()

        async def serve(_request):
            sent.set()
            await rolled.wait()
            return httpx.Response(200)

        async def rollout(_start):
            self.assertTrue(sent.is_set())
            rolled.set()
            return RolloutEvidence((), RolloutTiming(10, 11, 12))

        plan = plan_workload(TrafficProfile.SHORT_API, seed=42, request_count=1,
                             request_interval_ms=0, rollout_window_ms=(10, 10))
        async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
            result = await rehearse(
                plan, ClientSettings(1, 1, 0, 2000), client, rollout=rollout,
                deadline_seconds=1, build_request=lambda c, _: c.build_request("GET", "http://test/"),
            )
        self.assertEqual(result.requests[0].result.http_status, 200)
        self.assertEqual(result.rollout.timing.guardrail_duration_ms, 2)
