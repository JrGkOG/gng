import unittest

from runner.evidence import RequestObservation, RequestOutcome, reconcile_requests


class RequestEvidenceTests(unittest.TestCase):
    def test_missing_requests_stay_visible_and_identical_observations_are_idempotent(self):
        ok = RequestObservation("r2", RequestOutcome.COMPLETED, 200)
        observations = reconcile_requests(["r1", "r2"], [ok, ok])
        self.assertEqual(observations[0].outcome, RequestOutcome.UNOBSERVED)
        self.assertEqual(observations[0].error_kind, "missing_observation")
        self.assertEqual(observations[1], ok)

    def test_rejects_conflicting_and_unplanned_observations(self):
        ok = RequestObservation("r1", RequestOutcome.COMPLETED, 200)
        failed = RequestObservation("r1", RequestOutcome.FAILED, 503, "server_error")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            reconcile_requests(["r1"], [ok, failed])
        with self.assertRaisesRegex(ValueError, "unplanned"):
            reconcile_requests(["r2"], [ok])

    def test_server_error_cannot_be_marked_completed(self):
        with self.assertRaises(ValueError):
            RequestObservation("r1", RequestOutcome.COMPLETED, 503)
