import unittest

from runner.identity import lab_identity
from runner.profiles import TrafficProfile


class LabIdentityTests(unittest.TestCase):
    def test_run_identity_has_only_profile_and_simulated_traffic_traits(self):
        identity = lab_identity(TrafficProfile.SHORT_API, "example-001")
        self.assertEqual(identity.identifier, "sim-short_api-example-001")
        self.assertEqual(identity.traits, {"workload_profile": "short_api", "traffic": "simulated"})
        self.assertNotEqual(identity, lab_identity(TrafficProfile.LONG_REQUESTS, "example-001"))

    def test_invalid_run_ids_are_rejected_without_normalizing_into_collisions(self):
        for run_id in ("", "Example-001", "example/001", "example--001"):
            with self.subTest(run_id=run_id), self.assertRaises(ValueError):
                lab_identity(TrafficProfile.SHORT_API, run_id)
