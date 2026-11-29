from dataclasses import replace
import unittest

from runner.evidence import PodObservation, RequestObservation, RequestOutcome
from runner.identity import lab_identity
from runner.profiles import TrafficProfile
from runner.rehearsal import RehearsalEvidence, RolloutEvidence
from runner.rollout import RolloutTiming
from runner.scoring import deliver_conversion, score_rehearsal
from runner.traffic import TimedObservation
from runner.workload import plan_workload


class ScoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_complete_matching_evidence_delivers_conversion(self):
        profile = TrafficProfile.SHORT_API
        plan = plan_workload(profile, seed=1, request_count=1, request_interval_ms=0,
                             rollout_window_ms=(4, 4))
        key = plan.requests[0].request_id
        timing = RolloutTiming(4, 10, 15)
        evidence = RehearsalEvidence(
            (TimedObservation(RequestObservation(key, RequestOutcome.COMPLETED, 200), 0, 15),),
            RolloutEvidence((PodObservation("old", "shutdown_mode_applied", 5, "sleep_then_drain"),), timing),
        )
        identity = lab_identity(profile, "trial-001")
        delivered = []

        async def publish(who, event):
            delivered.append((who, event))

        base = dict(assigned_mode="sleep_then_drain", old_pod_uids=frozenset({"old"}),
                    server_completed_ids=frozenset({key}))
        for override in ({"assigned_mode": "drain_then_exit"}, {"assigned_mode": "none"},
                         {"server_completed_ids": frozenset()}):
            excluded = score_rehearsal(plan, evidence, **(base | override))
            self.assertFalse(excluded.eligible)
            self.assertFalse(await deliver_conversion(identity, excluded, publish))

        for pod_uid in ("old", "new"):
            warning = PodObservation(pod_uid, "shutdown_timing_warning", 6, "sleep_then_drain")
            with_warning = replace(evidence, rollout=replace(
                evidence.rollout, events=evidence.rollout.events + (warning,),
            ))
            score = score_rehearsal(plan, with_warning, **base)
            self.assertEqual((score.eligible, score.reason),
                             (False, "timing_warning") if pod_uid == "old" else (True, "all_requests_completed"))
            if pod_uid == "old":
                self.assertFalse(await deliver_conversion(identity, score, publish))

        good = score_rehearsal(plan, evidence, **base)
        self.assertTrue(await deliver_conversion(identity, good, publish))
        self.assertEqual(delivered, [(identity, "zero_dropped_requests")])
