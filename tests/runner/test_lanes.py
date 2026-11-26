import asyncio
import unittest

from runner.lanes import run_lanes


class LaneTests(unittest.IsolatedAsyncioTestCase):
    async def test_isolates_lanes_and_preserves_job_order(self):
        active = set()
        seen = set()

        async def enabled():
            return True

        async def execute(job, namespace, checkpoint):
            self.assertNotIn(namespace, active)
            active.add(namespace)
            seen.add(namespace)
            await checkpoint()
            await asyncio.sleep(0.005)
            active.remove(namespace)
            return job

        results = await run_lanes(range(9), execute=execute, enabled=enabled, deadline_seconds=1)
        self.assertEqual([row.result for row in results], list(range(9)))
        self.assertEqual(seen, {"lane-1", "lane-2", "lane-3", "lane-4"})

    async def test_policy_change_prevents_rollout_and_cancels_queue(self):
        allowed = True
        rolled_out = []

        async def enabled():
            return allowed

        async def execute(job, _namespace, checkpoint):
            nonlocal allowed
            allowed = False
            await checkpoint()
            rolled_out.append(job)

        outcomes = await run_lanes(range(4), execute=execute, enabled=enabled, deadline_seconds=1)
        self.assertFalse(rolled_out)
        self.assertTrue(all(row.canceled for row in outcomes))

    async def test_times_out_a_job_and_releases_its_lane(self):
        async def enabled():
            return True

        async def execute(job, _namespace, _checkpoint):
            if job == 0:
                await asyncio.sleep(10)
            return job

        outcomes = await run_lanes([0, 1], execute=execute, enabled=enabled,
                                   deadline_seconds=0.02, lane_count=1)
        self.assertEqual(outcomes[0].error, "deadline_exceeded")
        self.assertEqual(outcomes[1].result, 1)

    async def test_stop_inside_rollout_task_group_is_a_cancellation(self):
        enabled_now = True

        async def enabled():
            return enabled_now

        async def execute(_job, _namespace, checkpoint):
            nonlocal enabled_now
            enabled_now = False
            async with asyncio.TaskGroup() as group:
                group.create_task(checkpoint())

        results = await run_lanes([0, 1], execute=execute, enabled=enabled,
                                  deadline_seconds=1, lane_count=1)
        self.assertTrue(all(row.canceled and row.error is None for row in results))
