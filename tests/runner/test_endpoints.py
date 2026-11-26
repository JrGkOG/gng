from types import SimpleNamespace as Object
import unittest
from unittest.mock import Mock

from runner.endpoints import EndpointObserver


class EndpointObserverTests(unittest.TestCase):
    def test_emits_terminating_and_removal_transitions_without_repeating_snapshots(self):
        def observed(*entries):
            return Object(items=[Object(endpoints=[
                Object(target_ref=Object(kind="Pod", uid=uid),
                       conditions=Object(ready=not terminating, terminating=terminating))
                for uid, terminating in entries
            ])])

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
