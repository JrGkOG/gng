"""C05 durable outbox: the record of every conversion and its delivery state.

An append-only JSONL file. Each line is one record:
- ``queued``: a conversion was accepted for delivery;
- ``attempt``: one send and how it went;
- ``final``: ``delivered`` or ``rejected``.

Every append is flushed and fsynced before returning, so a crash loses at most
the line being written. State is rebuilt by replaying the file. A truncated
last line (crash mid-write) is skipped with a warning, and the next append
starts on a fresh line. The file never holds the environment key.

Single writer per file: run one publisher process per outbox path.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PENDING = "pending"
DELIVERED = "delivered"
REJECTED = "rejected"
FINAL_STATUSES = frozenset({DELIVERED, REJECTED})


def event_id_for(identifier: str, event: str) -> str:
    """One run is one identity, so (identifier, event) names one conversion."""
    return hashlib.sha256(f"{identifier}\n{event}".encode()).hexdigest()


@dataclass(frozen=True)
class OutboxEntry:
    event_id: str
    identifier: str
    event: str
    traits: dict[str, Any]
    queued_at_ms: int
    status: str = PENDING
    attempts: int = 0
    last_error: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Outbox:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._entries: dict[str, OutboxEntry] = {}
        self._needs_newline = False
        self._replay()

    @property
    def path(self) -> Path:
        return self._path

    def get(self, event_id: str) -> OutboxEntry | None:
        return self._entries.get(event_id)

    def entries(self) -> tuple[OutboxEntry, ...]:
        return tuple(self._entries.values())

    def append_queued(
        self, identifier: str, event: str, traits: dict[str, Any], queued_at_ms: int
    ) -> OutboxEntry:
        event_id = event_id_for(identifier, event)
        if existing := self._entries.get(event_id):
            return existing
        record = {
            "kind": "queued", "event_id": event_id, "identifier": identifier,
            "event": event, "traits": traits, "queued_at_ms": queued_at_ms,
        }
        self._write(record)
        return self._apply(record)

    def append_attempt(self, event_id: str, outcome: str, detail: str | None) -> OutboxEntry:
        record = {"kind": "attempt", "event_id": event_id, "outcome": outcome, "detail": detail}
        self._write(record)
        return self._apply(record)

    def append_final(self, event_id: str, status: str, detail: str | None) -> OutboxEntry:
        if status not in FINAL_STATUSES:
            raise ValueError(f"final status must be one of {sorted(FINAL_STATUSES)}")
        record = {"kind": "final", "event_id": event_id, "status": status, "detail": detail}
        self._write(record)
        return self._apply(record)

    def _write(self, record: dict[str, Any]) -> None:
        line = json.dumps({**record, "at": _now()}, sort_keys=True)  # raises on unserialisable traits
        self._path.parent.mkdir(parents=True, exist_ok=True)
        prefix = "\n" if self._needs_newline else ""
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(f"{prefix}{line}\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._needs_newline = False

    def _apply(self, record: dict[str, Any]) -> OutboxEntry:
        kind, event_id = record["kind"], record["event_id"]
        if kind == "queued":
            entry = OutboxEntry(
                event_id=event_id, identifier=record["identifier"], event=record["event"],
                traits=record["traits"], queued_at_ms=record["queued_at_ms"],
            )
        elif kind == "attempt":
            current = self._entries[event_id]
            entry = replace(current, attempts=current.attempts + 1, last_error=record.get("detail"))
        elif kind == "final":
            entry = replace(self._entries[event_id], status=record["status"], last_error=record.get("detail"))
        else:
            raise ValueError(f"unknown outbox record kind: {kind!r}")
        self._entries = {**self._entries, event_id: entry}
        return entry

    def _replay(self) -> None:
        if not self._path.exists():
            return
        text = self._path.read_text(encoding="utf-8")
        lines = text.split("\n")
        complete, tail = lines[:-1], lines[-1]
        if tail:
            logger.warning("Outbox %s ends with a truncated record (crash mid-write); skipping it", self._path)
            self._needs_newline = True
        for number, line in enumerate(complete, start=1):
            if not line.strip():
                continue
            try:
                self._apply(json.loads(line))
            except (json.JSONDecodeError, KeyError, ValueError) as error:
                logger.warning("Outbox %s line %d unreadable (%s); skipping it", self._path, number, error)
