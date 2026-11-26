from random import Random
from statistics import median
import unittest

from runner.profiles import ClientSettings, TrafficProfile, sample_duration_ms


class TrafficProfileTests(unittest.TestCase):
    def test_profiles_are_repeatable_and_stay_in_range(self):
        for profile, minimum, maximum in (
            (TrafficProfile.SHORT_API, 50, 500),
            (TrafficProfile.LONG_REQUESTS, 2_000, 30_000),
        ):
            with self.subTest(profile=profile):
                first, second = Random(42), Random(42)
                samples = [sample_duration_ms(profile, first) for _ in range(1_000)]
                self.assertEqual(samples, [sample_duration_ms(profile, second) for _ in samples])
                self.assertGreaterEqual(min(samples), minimum)
                self.assertLessEqual(max(samples), maximum)
                if profile is TrafficProfile.LONG_REQUESTS:
                    self.assertTrue(9_000 <= median(samples) <= 11_000)

    def test_client_limits_allow_disabled_keepalive_and_reject_invalid_settings(self):
        self.assertEqual(ClientSettings(8, 8, 0, 2_000).max_keepalive_connections, 0)
        for settings in ((0, 8, 0, 2_000), (9, 8, 0, 2_000), (8, 8, 9, 2_000),
                         (8, 8, -1, 2_000), (8, 8, 0, 0), (True, 8, 0, 2_000)):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                ClientSettings(*settings)
