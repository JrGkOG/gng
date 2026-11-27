from io import BytesIO
import json
import unittest
from unittest.mock import Mock

from urllib3.response import HTTPResponse

from runner.endpoints import EndpointObserver


class EndpointObserverTests(unittest.TestCase):
    def test_emits_terminating_and_removal_transitions_without_repeating_snapshots(self):
        def observed(*entries):
            return HTTPResponse(body=BytesIO(json.dumps({"items": [{"endpoints": [
                {"targetRef": {"kind": "Pod", "uid": uid},
                 "conditions": {"ready": not terminating, "terminating": terminating}}
                for uid, terminating in entries
            ]}]}).encode()), preload_content=False)

        api = Mock()
        api.list_namespaced_endpoint_slice.side_effect = [
            observed(("old", False)), observed(("old", True), ("new", False)),
            observed(("new", False)), observed(("new", False)),
        ]
        observer = EndpointObserver(api, "lane-1", "sample")
        self.assertEqual([e.kind for e in observer.sample(0)], ["endpoint_ready"])
        self.assertEqual([e.kind for e in observer.sample(10)], ["endpoint_ready", "endpoint_terminating"])
        self.assertEqual([e.kind for e in observer.sample(20)], ["endpoint_removed"])
        self.assertEqual(observer.sample(30), ())
        self.assertEqual(api.list_namespaced_endpoint_slice.call_args.kwargs["label_selector"],
                         "kubernetes.io/service-name=sample")

    def test_empty_slices_emit_removal_and_allow_recovery(self):
        api = Mock()
        endpoint = {"targetRef": {"kind": "Pod", "uid": "old"}, "conditions": {"ready": True}}
        api.list_namespaced_endpoint_slice.side_effect = [
            HTTPResponse(body=BytesIO(json.dumps({"items": items}).encode()), preload_content=False)
            for items in ([{"endpoints": [endpoint]}], [{"endpoints": None}, {}], [], [{"endpoints": [endpoint]}])
        ]
        observer = EndpointObserver(api, "lane-1", "sample")
        self.assertEqual([event.kind for event in observer.sample(0)], ["endpoint_ready"])
        self.assertEqual([event.kind for event in observer.sample(10)], ["endpoint_removed"])
        self.assertEqual(observer.sample(20), ())
        self.assertEqual([event.kind for event in observer.sample(30)], ["endpoint_ready"])
        self.assertFalse(api.list_namespaced_endpoint_slice.call_args.kwargs["_preload_content"])

    def test_non_pod_endpoints_still_count_as_service_endpoints(self):
        api = Mock()
        api.list_namespaced_endpoint_slice.return_value = HTTPResponse(
            body=BytesIO(b'{"items":[{"endpoints":[{"addresses":["192.0.2.1"]}]}]}'),
            preload_content=False,
        )
        snapshot = EndpointObserver(api, "lane-1", "sample").read()
        self.assertTrue(snapshot.has_endpoints)
        self.assertEqual(snapshot.pods, {})
