import asyncio
import errno
from time import monotonic
import unittest

import httpx

from runner.evidence import RequestOutcome
from runner.traffic import send_workload, transport_error_kind
from runner.workload import PlannedRequest


class TrafficTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounds_concurrency_and_keeps_results_in_plan_order(self):
        active = peak = 0

        async def handler(request):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.01)
                return httpx.Response(503 if request.url.path == "/b" else 200)
            finally:
                active -= 1

        requests = tuple(PlannedRequest(key, 10, 60) for key in "abcd")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            results = await send_workload(
                client, requests, concurrency=2, started_at=monotonic(),
                build_request=lambda c, r: c.build_request("GET", f"http://example.test/{r.request_id}"),
            )
        self.assertEqual(peak, 2)
        self.assertEqual([row.result.request_id for row in results], list("abcd"))
        self.assertEqual(results[1].result.outcome, RequestOutcome.FAILED)
        self.assertEqual(results[1].result.error_kind, "server_error")
        self.assertTrue(all(row.sent_offset_ms >= 9 for row in results))
        self.assertTrue(all(row.finished_offset_ms >= row.sent_offset_ms for row in results))

    def test_transport_error_distinguishes_refusal_reset_and_timeout(self):
        for number, expected in ((errno.ECONNREFUSED, "connection_refused"),
                                 (errno.ECONNRESET, "connection_reset")):
            error = httpx.ConnectError("connection failed")
            error.__cause__ = OSError(number, expected)
            self.assertEqual(transport_error_kind(error), expected)
        self.assertEqual(transport_error_kind(httpx.ReadTimeout("timeout")), "timeout")
