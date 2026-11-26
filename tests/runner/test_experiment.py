import unittest

from runner.experiment import (ArmProgress, ScoredRun, estimate_batch_seconds, interleave_profiles,
                               summarize_progress, verified_repair)
from runner.identity import lab_identity
from runner.profiles import TrafficProfile as Profile
from runner.replay import ReplayResult, ReplayVerdict as Verdict
from runner.scoring import Score


class ExperimentTests(unittest.TestCase):
    def test_interleaves_profiles_and_keeps_every_seed(self):
        input_seeds = {Profile.SHORT_API: [1, 2], Profile.LONG_REQUESTS: [3, 4]}
        schedule = interleave_profiles(input_seeds, ordering_seed=11)
        self.assertEqual(schedule, interleave_profiles(input_seeds, ordering_seed=11))
        self.assertNotEqual(schedule[0][0], schedule[1][0])
        self.assertEqual({seed for _profile, seed in schedule}, {1, 2, 3, 4})

    def test_distinct_identity_counts_exclusions_and_no_baseline_arm(self):
        profile = Profile.SHORT_API
        good = ScoredRun(lab_identity(profile, "1"), "prestop_sleep", Score(True, True, "ok"))
        rows = [good, good,
                ScoredRun(lab_identity(profile, "2"), "prestop_sleep", Score(False, False, "mode_mismatch")),
                ScoredRun(lab_identity(profile, "3"), "none", Score(False, False, "unscored"))]
        progress = summarize_progress(rows)
        self.assertEqual(progress.arms[profile]["prestop_sleep"], ArmProgress(2, 1, 1))
        self.assertEqual(progress.exclusions, {"mode_mismatch": 1, "unscored_mode": 1})
        self.assertNotIn("none", progress.arms[profile])

    def test_forecast_and_repair_rule(self):
        self.assertEqual(estimate_batch_seconds(completed=4, wall_seconds=90, planned=20,
                                                fixed_overhead_seconds=30), 480)
        def results(*verdicts):
            return [ReplayResult(verdict, "example", None, None) for verdict in verdicts]
        losing = results(Verdict.FAIL, Verdict.PASS, Verdict.FAIL)
        self.assertTrue(verified_repair(losing, results(Verdict.PASS, Verdict.PASS, Verdict.PASS)))
        self.assertFalse(verified_repair(losing, results(Verdict.PASS, Verdict.INCONCLUSIVE, Verdict.PASS)))
