"""Test-only stand-in for the Flagsmith edge API and events API on localhost.

Serves an environment document (swappable, or failing with a status code) and
records every request so tests can assert exactly what the pinned SDK sent.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ENV_DOCUMENT_PATH = "/api/v1/environment-document/"
EVENTS_PATH = "/v1/events"


@dataclass
class Recorded:
    method: str
    path: str
    headers: dict[str, str]
    body: Any


@dataclass
class FakeFlagsmith:
    document: dict[str, Any]
    document_status: int = 200
    events_delay_seconds: float = 0.0
    # Scripted (status, body) replies for POST /v1/events, consumed in order; a str body is sent raw.
    events_responses: list[tuple[int, Any]] = field(default_factory=list)
    requests: list[Recorded] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def start(self) -> FakeFlagsmith:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:  # keep test output quiet
                return

            def _record(self, body: Any) -> None:
                with fake._lock:
                    fake.requests.append(Recorded(self.command, self.path, dict(self.headers), body))

            def _reply(self, status: int, payload: Any) -> None:
                data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._record(None)
                if self.path == ENV_DOCUMENT_PATH and fake.document_status == 200:
                    self._reply(200, fake.document)
                else:
                    self._reply(fake.document_status if self.path == ENV_DOCUMENT_PATH else 404, {})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"null")
                self._record(body)
                if self.path != EVENTS_PATH:
                    self._reply(404, {})
                    return
                if fake.events_delay_seconds:
                    time.sleep(fake.events_delay_seconds)  # simulate a hung events API
                self._reply(*fake._next_events_reply(len(body["events"])))

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def _next_events_reply(self, count: int) -> tuple[int, Any]:
        with self._lock:
            if self.events_responses:
                return self.events_responses.pop(0)
        return 202, {"accepted": count, "rejected": []}  # live API shape, verified 2026-11-26

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/api/v1/"

    def paths(self, method: str) -> list[str]:
        with self._lock:
            return [r.path for r in self.requests if r.method == method]

    def events(self) -> list[dict[str, Any]]:
        with self._lock:
            batches = [r.body for r in self.requests if r.method == "POST" and r.path == EVENTS_PATH]
        return [event for batch in batches for event in batch["events"]]
