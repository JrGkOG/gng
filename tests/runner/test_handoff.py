"""handoff_within_60_seconds (#52): rollout evidence decides it, request outcomes don't."""

import unittest

from runner.evidence import PodObservation
from runner.identity import lab_identity
from runner.profiles import TrafficProfile
from runner.rehearsal import RehearsalEvidence, RolloutEvidence
from runner.rollout import RolloutTiming
from runner.scoring import HANDOFF, deliver_handoff, score_handoff

ACK = 1_000
MODE = "sleep_then_drain"


def evidence(guardrail_ms, events=None):
    timing = RolloutTiming(ACK, ACK + 10, None if guardrail_ms is None else ACK + guardrail_ms)
    applied = (PodObservation("old", "shutdown_mode_applied", ACK + 5, MODE),)
    return RehearsalEvidence((), RolloutEvidence(applied if events is None else events, timing))


def handoff(ev, mode=MODE, old=frozenset({"old"})):
    return score_handoff(ev, assigned_mode=mode, old_pod_uids=old)


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    def test_exactly_60_seconds_counts(self):
        score = handoff(evidence(60_000))
        self.assertTrue(score.eligible and score.converted)

    def test_one_millisecond_over_does_not_count_but_stays_eligible(self):
        score = handoff(evidence(60_001))
        self.assertTrue(score.eligible)
        self.assertFalse(score.converted)
        self.assertEqual(score.reason, "handoff_over_limit")

    def test_missing_or_invalid_evidence_never_counts(self):
        cases = {
            "rollout_not_observed": handoff(evidence(None)),
            "old_pods_not_observed": handoff(evidence(5_000), old=frozenset()),
            "applied_mode_missing": handoff(evidence(5_000, events=())),
            "mode_mismatch": handoff(evidence(5_000), mode="prestop_sleep"),
            "unscored_mode": handoff(evidence(5_000), mode="none"),
            "applied_policy_fallback": handoff(evidence(5_000, events=(
                PodObservation("old", "shutdown_mode_fallback", ACK + 5),))),
            "timing_warning": handoff(evidence(5_000, events=(
                PodObservation("old", "shutdown_mode_applied", ACK + 5, MODE),
                PodObservation("old", "shutdown_timing_warning", ACK + 6)))),
        }
        for reason, score in cases.items():
            with self.subTest(reason):
                self.assertEqual((score.eligible, score.converted, score.reason), (False, False, reason))

    def test_fast_handoff_counts_even_when_requests_dropped(self):
        # No request evidence is consulted: a dropped request can't hide a fast handoff.
        self.assertTrue(handoff(evidence(4_000)).converted)

    async def test_only_successful_handoffs_are_published(self):
        sent = []

        async def publish(who, event):
            sent.append(event)

        who = lab_identity(TrafficProfile.SHORT_API, "trial-001")
        self.assertTrue(await deliver_handoff(who, handoff(evidence(4_000)), publish))
        self.assertFalse(await deliver_handoff(who, handoff(evidence(60_001)), publish))
        self.assertFalse(await deliver_handoff(who, handoff(evidence(None)), publish))
        self.assertEqual(sent, [HANDOFF])
