import json
from pathlib import Path
import unittest

from runner.evidence import RequestObservation, RequestOutcome
from runner.rehearsal import RehearsalEvidence, RolloutEvidence
from runner.replay import ReplayVerdict, load_recipe, replay
from runner.rollout import RolloutTiming
from runner.traffic import TimedObservation


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.document = json.loads(Path("runner/fixtures/replay-recipe.example.json").read_text())
        self.recipe = load_recipe(self.document)
        self.good = tuple(TimedObservation(
            RequestObservation(row.request_id, RequestOutcome.COMPLETED, 200), 0, 10,
        ) for row in self.recipe.plan.requests)
        self.bad = self.good[:1] + (TimedObservation(
            RequestObservation(self.good[1].result.request_id, RequestOutcome.FAILED, 503, "server_error"),
            2, 10,
        ),)

    async def test_dirty_baseline_prevents_rollout(self):
        async def run_phase(_recipe, roll):
            self.assertFalse(roll)
            return RehearsalEvidence(self.bad, None)
        result = await replay(self.recipe, run_phase)
        self.assertEqual(result.verdict, ReplayVerdict.INCONCLUSIVE)
        self.assertIsNone(result.rollout)

    async def test_clean_baseline_can_produce_all_three_verdicts(self):
        for requests, closed_at, expected in (
            (self.good, 15, ReplayVerdict.PASS),
            (self.bad, 15, ReplayVerdict.FAIL),
            (self.good[:1], 15, ReplayVerdict.INCONCLUSIVE),
            (self.good, None, ReplayVerdict.INCONCLUSIVE),
        ):
            async def run_phase(_recipe, roll):
                if not roll:
                    return RehearsalEvidence(self.good, None)
                return RehearsalEvidence(requests, RolloutEvidence((), RolloutTiming(5, 10, closed_at)))

            with self.subTest(expected=expected, closed_at=closed_at):
                self.assertEqual((await replay(self.recipe, run_phase)).verdict, expected)

    def test_invalid_recipe_rejects_duplicate_requests_and_unsupported_predicate(self):
        for fields in (
            {"requests": self.document["requests"] * 2},
            {"failure_predicate": "arbitrary"},
            {"synthetic": False},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                load_recipe(self.document | fields)
