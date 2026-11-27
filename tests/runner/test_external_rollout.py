import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import json
from types import SimpleNamespace as Object
import unittest
from unittest.mock import Mock, patch

from urllib3.response import HTTPResponse

from runner.external_rollout import WatchReport, observe_external_rollout
from runner.watch_cli import _positive_seconds


def owned(kind, uid):
    return [Object(controller=True, kind=kind, uid=uid)]


def template(name, *, replica_set=False):
    labels = {"app": "sample"}
    if replica_set:
        labels["pod-template-hash"] = name
    return {"metadata": {"labels": labels, "annotations": {"revision": name}}}


def deployment(name, generation, *, complete=True):
    return Object(
        metadata=Object(uid="deployment", generation=generation,
                        annotations={"deployment.kubernetes.io/revision": str(generation)}),
        spec=Object(template=template(name), replicas=1,
                    selector=Object(match_labels={"app": "sample"}, match_expressions=None)),
        status=Object(observed_generation=generation, updated_replicas=1,
                      replicas=1, available_replicas=int(complete)),
    )


def replica_set(name, revision, *, owner="deployment"):
    return Object(
        metadata=Object(uid=f"rs-{name}", owner_references=owned("Deployment", owner),
                        annotations={"deployment.kubernetes.io/revision": str(revision)}),
        spec=Object(template=template(name, replica_set=True)),
    )


def pod(name, *, ready=True):
    condition = Object(type="Ready", status="True" if ready else "False",
                       last_transition_time=datetime(2026, 1, 1, tzinfo=timezone.utc))
    return Object(
        metadata=Object(uid=f"pod-{name}", name=name, labels={},
                        owner_references=owned("ReplicaSet", f"rs-{name}"),
                        deletion_timestamp=None),
        status=Object(conditions=[condition]),
    )


def endpoint(name, *, ready=True):
    return {"targetRef": {"kind": "Pod", "uid": f"pod-{name}"},
            "conditions": {"terminating": False, "ready": ready}}


class ExternalRolloutTests(unittest.IsolatedAsyncioTestCase):
    async def watch(self, frames, *, timeout=0.12):
        apps, core, discovery, api = Mock(), Mock(), Mock(), Mock()
        api.sanitize_for_serialization.side_effect = deepcopy
        current = 0

        def read(*_args, **_kwargs):
            return frames[min(current, len(frames) - 1)][0]

        def objects(index):
            return frames[min(current, len(frames) - 1)][index]

        def pods(*_args, **_kwargs):
            return Object(items=objects(2))

        def slices(*_args, **_kwargs):
            return HTTPResponse(
                body=BytesIO(json.dumps({"items": [{"endpoints": objects(3)}]}).encode()),
                preload_content=False,
            )

        apps.read_namespaced_deployment.side_effect = read
        apps.list_namespaced_replica_set.side_effect = lambda *a, **k: Object(items=objects(1))
        core.list_namespaced_pod.side_effect = pods
        discovery.list_namespaced_endpoint_slice.side_effect = slices

        sleeper = asyncio.sleep
        async def move_to_next_frame(_seconds):
            nonlocal current
            current += 1
            await sleeper(0.003)

        report = WatchReport()
        module = "runner.external_rollout"
        with (
            patch(f"{module}.client.AppsV1Api", return_value=apps),
            patch(f"{module}.client.CoreV1Api", return_value=core),
            patch(f"{module}.client.DiscoveryV1Api", return_value=discovery),
            patch(f"{module}.asyncio.sleep", side_effect=move_to_next_frame),
        ):
            await observe_external_rollout(
                api, namespace="test", deployment="sample", service="sample",
                report=report, timeout_seconds=timeout,
            )
        apps.patch_namespaced_deployment.assert_not_called()
        core.create_namespaced_pod.assert_not_called()
        return report

    async def test_external_rollout_excludes_unrelated_pods_and_retains_both_clocks(self):
        frames = [
            (deployment("old", 1), [replica_set("old", 1)], [pod("old")], [endpoint("old")]),
            (deployment("new", 2), [replica_set("old", 1), replica_set("new", 2),
                                    replica_set("other", 2, owner="other-deployment")],
             [pod("old"), pod("new"), pod("other")],
             [endpoint("old"), endpoint("new"), endpoint("other")]),
            (deployment("new", 2), [replica_set("old", 1), replica_set("new", 2)],
             [pod("new")], [endpoint("new"), endpoint("other")]),
        ]
        result = await self.watch(frames, timeout=0.75)
        self.assertEqual((result.status, result.revision, result.replica_set_uid),
                         ("complete", "2", "rs-new"))
        self.assertLess(result.deployment_complete_offset_ms, result.handoff_complete_offset_ms)
        self.assertIn(("pod-old", "deleted"), [(event.pod_uid, event.kind) for event in result.events])
        self.assertNotIn("pod-other", {event.pod_uid for event in result.events})
        condition = next(event for event in result.events if event.kind == "ready")
        self.assertEqual(condition.kubernetes_timestamp, "2026-01-01T00:00:00+00:00")

    async def test_endpoint_is_reported_once_replacement_ownership_is_known(self):
        old, new = replica_set("old", 1), replica_set("new", 2)
        report = await self.watch([
            (deployment("old", 1), [old], [pod("old")], [endpoint("old")]),
            (deployment("new", 2, complete=False), [old], [pod("old")],
             [endpoint("old"), endpoint("new")]),
            (deployment("new", 2), [old, new], [pod("new")], [endpoint("new")]),
        ], timeout=0.75)
        self.assertEqual(report.status, "complete")
        self.assertIn(("pod-new", "endpoint_ready"), [(event.pod_uid, event.kind) for event in report.events])
        self.assertIn(("pod-old", "endpoint_removed"), [(event.pod_uid, event.kind) for event in report.events])

    async def test_late_attach_does_not_claim_unobserved_endpoint_removal(self):
        sets = [replica_set("old", 1), replica_set("new", 2)]
        result = await self.watch([
            (deployment("new", 2, complete=False), sets,
             [pod("old"), pod("new", ready=False)], []),
            (deployment("new", 2), sets, [pod("new")], [endpoint("new")]),
        ], timeout=0.75)
        self.assertEqual((result.status, result.reason), ("partial", "late_attach"))
        self.assertTrue(result.late_attach)
        self.assertIn("early_events_unobserved", result.gaps)
        self.assertIn("service_handoff_unobserved", result.gaps)
        self.assertNotIn("endpoint_removed", {event.kind for event in result.events})

    async def test_timeout_without_external_rollout_leaves_timing_unknown(self):
        result = await self.watch([
            (deployment("old", 1), [replica_set("old", 1)], [pod("old")], [endpoint("old")]),
        ])
        self.assertEqual(result.reason, "no_rollout_observed")
        self.assertIsNone(result.revision)
        self.assertIsNone(result.handoff_complete_offset_ms)

    async def test_null_endpoints_without_rollout_reports_gap_once(self):
        result = await self.watch([
            (deployment("old", 1), [replica_set("old", 1)], [pod("old")], None),
        ])
        self.assertEqual((result.status, result.reason), ("partial", "no_rollout_observed"))
        self.assertEqual(result.gaps, ["service_has_no_endpoints"])

    async def test_rollout_retains_empty_service_gap_after_endpoints_return(self):
        old, new = replica_set("old", 1), replica_set("new", 2)
        report = await self.watch([
            (deployment("old", 1), [old], [pod("old")], [endpoint("old")]),
            (deployment("new", 2, complete=False), [old, new], [pod("old"), pod("new")], None),
            (deployment("new", 2), [old, new], [pod("new")], [endpoint("new")]),
        ], timeout=0.75)
        self.assertEqual((report.status, report.reason), ("complete", "handoff_observed"))
        self.assertIn("service_has_no_endpoints", report.gaps)
        self.assertIn(("pod-old", "endpoint_removed"), [(event.pod_uid, event.kind) for event in report.events])

    async def test_timeout_during_rollout_preserves_observed_events(self):
        sets = [replica_set("old", 1), replica_set("new", 2)]
        result = await self.watch([
            (deployment("old", 1), [sets[0]], [pod("old")], [endpoint("old")]),
            (deployment("new", 2, complete=False), sets, [pod("old"), pod("new")],
             [endpoint("old"), endpoint("new")]),
        ], timeout=0.3)
        self.assertEqual((result.status, result.reason, result.revision),
                         ("partial", "observation_timeout", "2"))
        self.assertTrue(result.events)
        self.assertIsNone(result.deployment_complete_offset_ms)
        self.assertIsNone(result.handoff_complete_offset_ms)

    async def test_overlap_keeps_the_first_revision_and_does_not_mix_events(self):
        result = await self.watch([
            (deployment("old", 1), [replica_set("old", 1)], [pod("old")], [endpoint("old")]),
            (deployment("new", 2, complete=False), [replica_set("old", 1), replica_set("new", 2)],
             [pod("old"), pod("new", ready=False)], [endpoint("old")]),
            (deployment("newer", 3), [replica_set("newer", 3)],
             [pod("newer")], [endpoint("newer")]),
        ], timeout=0.75)
        self.assertEqual((result.status, result.reason, result.revision),
                         ("partial", "rollout_superseded", "2"))
        self.assertIsNone(result.handoff_complete_offset_ms)
        self.assertNotIn("pod-newer", {event.pod_uid for event in result.events})

    def test_timeout_rejects_non_finite_or_non_positive_values(self):
        from argparse import ArgumentTypeError
        for value in ("0", "-1", "inf", "nan", "nope"):
            with self.subTest(value=value), self.assertRaises(ArgumentTypeError):
                _positive_seconds(value)
