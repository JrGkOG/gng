import unittest

from runner.profiles import TrafficProfile
from runner.workload import plan_workload


class WorkloadTests(unittest.TestCase):
    def test_same_inputs_reproduce_the_offered_requests_and_rollout(self):
        settings = dict(seed=42, request_count=4, request_interval_ms=100,
                        rollout_window_ms=(10, 200))
        plan = plan_workload(TrafficProfile.SHORT_API, **settings)
        self.assertEqual(plan, plan_workload(TrafficProfile.SHORT_API, **settings))
        self.assertEqual([r.offered_offset_ms for r in plan.requests], [0, 100, 200, 300])
        self.assertEqual(len({r.request_id for r in plan.requests}), 4)
        self.assertTrue(10 <= plan.rollout_offset_ms <= 200)
        self.assertNotEqual(plan, plan_workload(TrafficProfile.SHORT_API, **(settings | {"seed": 43})))

    def test_rejects_zero_requests_or_rollout_before_traffic(self):
        settings = dict(seed=42, request_count=1, request_interval_ms=0,
                        rollout_window_ms=(10, 200))
        for invalid in ({"request_count": 0}, {"rollout_window_ms": (0, 200)},
                        {"rollout_window_ms": (200, 10)}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                plan_workload(TrafficProfile.SHORT_API, **(settings | invalid))

    def test_narrowing_the_rollout_window_preserves_request_durations(self):
        settings = dict(seed=42, request_count=4, request_interval_ms=100)
        wide = plan_workload(TrafficProfile.SHORT_API, rollout_window_ms=(10, 300), **settings)
        narrow = plan_workload(TrafficProfile.SHORT_API, rollout_window_ms=(140, 140), **settings)
        self.assertEqual(wide.requests, narrow.requests)
        self.assertEqual(narrow.rollout_offset_ms, 140)
