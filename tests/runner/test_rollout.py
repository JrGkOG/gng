import unittest

from runner.rollout import rollout_timing


class RolloutTimingTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(
            patch_ack_offset_ms=1000, deployment_complete_offset_ms=1400,
            old_pod_uids=frozenset({"old"}), observed_at_ms=13_000,
            current_pod_uids=frozenset({"new"}), ready_replacement_uids=frozenset({"new"}),
            desired_replicas=1,
        )

    def test_deployment_and_guardrail_clocks_are_distinct(self):
        timing = rollout_timing(**self.snapshot)
        self.assertEqual(timing.deployment_complete_offset_ms, 1400)
        self.assertEqual(timing.guardrail_duration_ms, 12_000)

    def test_waits_for_both_old_pod_disappearance_and_replacement_readiness(self):
        for overrides in (
            {"current_pod_uids": frozenset({"old", "new"})},
            {"ready_replacement_uids": frozenset()},
            {"desired_replicas": 2},
        ):
            with self.subTest(overrides=overrides):
                timing = rollout_timing(**(self.snapshot | overrides))
                self.assertIsNone(timing.guardrail_duration_ms)
                self.assertEqual(timing.deployment_complete_offset_ms, 1400)

    def test_rejects_phantom_replacement(self):
        with self.assertRaisesRegex(ValueError, "must be present"):
            rollout_timing(**(self.snapshot | {"current_pod_uids": frozenset()}))
