import json
import unittest

import httpx

from runner.sample_service import build_work_request, collect_service_evidence
from runner.workload import PlannedRequest


class SampleContractTests(unittest.TestCase):
    def test_work_request_matches_the_service_route(self):
        with httpx.Client() as client:
            request = build_work_request(client, "http://sample.test/", PlannedRequest("r1", 0, 250))
        self.assertEqual(request.url.path, "/work")
        self.assertEqual(request.url.params["duration_ms"], "250")
        self.assertEqual(request.headers["X-Request-ID"], "r1")

    def test_preserves_first_capture_and_excludes_failed_and_foreign_completions(self):
        def event(kind, **fields):
            return json.dumps(dict(schema_version=1, run_id="run-1", pod_uid="old",
                                   event=kind) | fields)

        mode = event("shutdown_mode_applied", applied_mode="sleep_then_drain", offset_ms=1000)
        success = event("request_completed", request_id="ok", http_status=200, aborted=False)
        conflict = event("request_completed", request_id="conflict", http_status=200, aborted=False)
        aborted = event("request_completed", request_id="conflict", http_status=0, aborted=True)
        foreign = event("request_completed", request_id="foreign", http_status=200,
                        aborted=False, run_id="run-2")
        evidence = collect_service_evidence(
            [(15, "\n".join((mode, success, conflict, foreign))), (25, "\n".join((mode, aborted)))],
            run_id="run-1", original_pod_uids=frozenset({"old"}),
        )
        self.assertEqual(evidence.completed_request_ids, {"ok"})
        self.assertEqual(len(evidence.shutdown_events), 1)
        self.assertEqual(evidence.shutdown_events[0].offset_ms, 15)


    def test_keeps_timing_warning_even_after_an_earlier_clean_snapshot(self):
        clean = dict(schema_version=1, run_id="run", pod_uid="old",
                     event="shutdown_mode_applied", applied_mode="prestop_sleep")
        for note in ("sleep_missing", "drain_disabled", "prestop_sleep_seconds:clamped(99->15)"):
            with self.subTest(note=note):
                warned = clean | {"clamp_notes": [note]}
                unrelated = warned | {"pod_uid": "new"}
                snapshots = [(1, json.dumps(clean)), (2, json.dumps(warned)),
                             (3, json.dumps(warned)), (4, json.dumps(unrelated))]
                evidence = collect_service_evidence(
                    snapshots, run_id="run", original_pod_uids=frozenset({"old"}),
                )
                self.assertEqual([(event.kind, event.offset_ms) for event in evidence.shutdown_events],
                                 [("shutdown_mode_applied", 1), ("shutdown_timing_warning", 2)])


class PodLogCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_keeps_observed_old_pod_evidence_after_log_endpoint_disappears(self):
        from time import monotonic
        from unittest.mock import Mock

        from kubernetes.client.exceptions import ApiException
        from runner.sample_service import PodLogCapture

        core = Mock()
        line = json.dumps(dict(schema_version=1, run_id="run", pod_uid="old",
                               event="shutdown_mode_applied", applied_mode="sleep_then_drain"))
        core.read_namespaced_pod_log.side_effect = [line, ApiException(status=404)]
        capture = PodLogCapture(core, "lane-1", monotonic())
        await capture.capture(("sample-old",))
        await capture.capture(("sample-old",))
        evidence = capture.evidence("run", frozenset({"old"}))
        self.assertEqual([event.applied_mode for event in evidence.shutdown_events],
                         ["sleep_then_drain"])

    async def test_preserves_fallback_even_when_it_serves_the_assigned_mode(self):
        decision = dict(schema_version=1, run_id="run", pod_uid="old",
                        event="shutdown_mode_applied", applied_mode="prestop_sleep")
        snapshots = [(1, json.dumps(decision)),
                     (2, json.dumps(decision | {"fallback_reason": "no_flagsmith_configuration"}))]
        evidence = collect_service_evidence(
            snapshots, run_id="run", original_pod_uids=frozenset({"old"}),
        )
        self.assertEqual([event.kind for event in evidence.shutdown_events],
                         ["shutdown_mode_applied", "shutdown_mode_fallback"])
