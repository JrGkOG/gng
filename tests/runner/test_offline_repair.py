import json
from pathlib import Path
import unittest

from runner.offline_repair import compare_repair
from runner.replay import ReplayResult, ReplayVerdict


class OfflineRepairTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.recipe = json.loads(Path("runner/fixtures/replay-recipe.example.json").read_text()) | {
            "synthetic": False, "image_digest": "sha256:" + "a" * 64, "shutdown_mode": "prestop_sleep",
        }

    async def test_repeats_both_modes_in_distinct_namespaces(self):
        calls = []

        async def replay(document, namespace):
            calls.append((document, namespace))
            verdict = (ReplayVerdict.FAIL if document["shutdown_mode"] == "prestop_sleep"
                       else ReplayVerdict.PASS)
            return ReplayResult(verdict, "test result", None, None)

        report = await compare_repair(self.recipe, "sleep_then_drain", replay)
        self.assertEqual(report.verdict, "verified_repair")
        self.assertEqual(len({namespace for _, namespace in calls}), 6)
        self.assertEqual([document for document, _ in calls[:3]], [self.recipe] * 3)
        fixed = self.recipe | {"shutdown_mode": "sleep_then_drain"}
        self.assertEqual([document for document, _ in calls[3:]], [fixed] * 3)

    async def test_inconclusive_replay_does_not_verify_repair(self):
        async def replay(_document, _namespace):
            return ReplayResult(ReplayVerdict.INCONCLUSIVE, "missing evidence", None, None)

        report = await compare_repair(self.recipe, "sleep_then_drain", replay)
        self.assertEqual(report.verdict, "inconclusive")

    async def test_rejects_synthetic_recipes_before_replaying(self):
        async def replay(_document, _namespace):
            self.fail("should not replay synthetic recipe")
        with self.assertRaisesRegex(ValueError, "non-synthetic"):
            await compare_repair(self.recipe | {"synthetic": True}, "sleep_then_drain", replay)
