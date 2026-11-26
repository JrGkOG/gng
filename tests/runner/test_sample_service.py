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
