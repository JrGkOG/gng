"""Structured JSONL lifecycle and request evidence emitter (A01, A07, A10)."""

from __future__ import annotations

import json
import sys
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from sample_service.config import ServiceConfig

SCHEMA_VERSION = 1

# Never leak secrets into evidence logs (A05).
_REDACTED_KEYS = frozenset(
    {
        "flagsmith_environment_key",
        "flagsmith_management_api_key",
        "api_key",
        "environment_key",
        "authorization",
        "secret",
        "token",
    }
)


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).lower() in _REDACTED_KEYS:
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = _sanitize(v)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [_sanitize(v) for v in value]
    return value


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EvidenceLogger:
    """Emits single-line JSON events to stdout and retains an in-memory log for tests/reconciliation."""

    def __init__(
        self,
        config: ServiceConfig,
        stream: TextIO | None = None,
        max_buffer: int = 5000,
        sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._config = config
        self._stream = sys.stdout if stream is None else stream
        self._sink = sink
        self._start_monotonic = time.monotonic()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_buffer)

    @property
    def start_monotonic(self) -> float:
        return self._start_monotonic

    def offset_ms(self) -> float:
        return round((time.monotonic() - self._start_monotonic) * 1000.0, 3)

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        record: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "event": event,
            "timestamp_utc": utc_now_iso(),
            "offset_ms": self.offset_ms(),
            "pod_uid": self._config.pod_uid,
            "pod_name": self._config.pod_name,
            "namespace": self._config.namespace,
            "run_id": self._config.run_id,
            "identity": self._config.identity,
            "run_context": self._config.run_context.value,
        }
        record.update(_sanitize(fields))
        self._events.append(record)
        line = json.dumps(record, sort_keys=True, separators=(",", ":"))
        try:
            self._stream.write(line + "\n")
            self._stream.flush()
        except Exception:
            # Never crash shutdown handling because stdout closed early.
            pass
        if self._sink is not None:
            self._sink(record)
        return record

    def events(self) -> list[dict[str, Any]]:
        return list(self._events)

    def find_events(self, event_name: str) -> list[dict[str, Any]]:
        return [e for e in self._events if e.get("event") == event_name]


def parse_evidence_jsonl(log_text: str) -> list[dict[str, Any]]:
    """Parse structured JSONL evidence lines from pod logs for observer reconciliation (A01, A10)."""
    parsed: list[dict[str, Any]] = []
    for line in log_text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "event" in obj and "pod_uid" in obj:
            parsed.append(obj)
    return parsed
