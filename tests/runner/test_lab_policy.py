from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from runner.identity import lab_identity
from runner.lab_policy import LabPolicy
from runner.profiles import TrafficProfile


class LabPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_lookup_preserves_identity_without_evaluating_an_exposure(self):
        policy = Mock()
        identity = lab_identity(TrafficProfile.SHORT_API, "b-1")
        policy.lookup.return_value = SimpleNamespace(
            source="local", mode="prestop_sleep", fallback_reason=None,
        )
        adapter = LabPolicy(policy)
        self.assertEqual(await adapter.assign(identity), "prestop_sleep")
        policy.lookup.assert_called_once_with(identity.identifier, identity.traits)
        policy.evaluate.assert_not_called()
        policy.lookup.return_value.source = "fallback"
        with self.assertRaises(ValueError):
            await adapter.assign(identity)

    async def test_compare_assignment_requires_enrollment_in_expected_experiment(self):
        policy = Mock()
        identity = lab_identity(TrafficProfile.SHORT_API, "b-1")
        decision = SimpleNamespace(
            source="local", mode="prestop_sleep", fallback_reason=None,
            experiment_id=123, exposure="lookup_only",
        )
        policy.lookup.return_value = decision
        adapter = LabPolicy(policy, experiment_id=123, allowed_modes=("prestop_sleep",))
        self.assertEqual(await adapter.assign(identity), "prestop_sleep")
        decision.exposure = "not_in_experiment"
        with self.assertRaisesRegex(ValueError, "expected experiment"):
            await adapter.assign(identity)
        decision.exposure = "lookup_only"
        decision.experiment_id = 456
        with self.assertRaisesRegex(ValueError, "expected experiment"):
            await adapter.assign(identity)
        decision.experiment_id = 123
        decision.mode = "none"
        with self.assertRaisesRegex(ValueError, "outside the frozen protocol"):
            await adapter.assign(identity)

    async def test_gate_is_read_on_each_checkpoint(self):
        policy = Mock()
        policy.rehearsals_enabled.side_effect = [
            SimpleNamespace(enabled=True), SimpleNamespace(enabled=False),
        ]
        adapter = LabPolicy(policy)
        self.assertTrue(await adapter.enabled())
        self.assertFalse(await adapter.enabled())
