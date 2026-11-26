from time import monotonic
from types import SimpleNamespace as Object
import unittest
from unittest.mock import Mock

from runner.kube_rollout import RUN_MARKER, observe_rollout


class KubernetesRolloutTests(unittest.IsolatedAsyncioTestCase):
    async def test_tracks_real_replacement_marker_and_both_clock_endpoints(self):
        apps, core = Mock(), Mock()
        old = Object(metadata=Object(uid="old"))
        marker = None

        def patch(_name, _namespace, body, **_kwargs):
            nonlocal marker
            marker = body["spec"]["template"]["metadata"]["annotations"][RUN_MARKER]
            return Object(spec=Object(replicas=1), metadata=Object(generation=2))

        def pods(*_args, **_kwargs):
            if core.list_namespaced_pod.call_count == 1:
                return Object(items=[old])
            new = Object(
                metadata=Object(uid="new", deletion_timestamp=None, annotations={RUN_MARKER: marker}),
                status=Object(conditions=[Object(type="Ready", status="True")]),
            )
            return Object(items=[old, new] if core.list_namespaced_pod.call_count == 2 else [new])

        apps.patch_namespaced_deployment.side_effect = patch
        apps.read_namespaced_deployment.return_value = Object(
            status=Object(observed_generation=2, updated_replicas=1, replicas=1, available_replicas=1)
        )
        core.list_namespaced_pod.side_effect = pods
        result = await observe_rollout(
            apps, core, namespace="lane-1", deployment="sample", pod_selector="app=sample",
            started_at=monotonic(), observation_timeout_seconds=1, poll_seconds=0.01,
        )
        self.assertEqual([(event.pod_uid, event.kind) for event in result.events],
                         [("new", "ready"), ("old", "deleted")])
        self.assertLess(result.timing.deployment_complete_offset_ms,
                        result.timing.guardrail_complete_offset_ms)
