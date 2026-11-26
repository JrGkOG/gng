"""C05 conversion publisher: B's ``publish(identity, event)`` hook.

    publisher = ConversionPublisher.from_env()          # once, at runner start
    disposition = await publisher(identity, "zero_dropped_requests")

Each conversion is written to the durable outbox before it is sent, marked
``delivered`` only when the events API accepts it, retried on transient failure
(also after a restart, via ``retry_pending``), and never sent twice once
delivered. Delivery is at-least-once: a lost reply can cause one resend, which
is harmless for a Flagsmith metric that counts identities with >= 1 occurrence.
The publisher never raises into the runner and never logs the key.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Protocol

from flagsmith_integration.conversion_outbox import (
    DELIVERED,
    PENDING,
    REJECTED,
    Outbox,
    OutboxEntry,
    event_id_for,
)
from flagsmith_integration.conversion_sender import DEFAULT_EVENTS_API_URL, TRANSIENT, EventSender

logger = logging.getLogger(__name__)

DEFAULT_OUTBOX = Path("artifacts/c05-outbox.jsonl")
MAX_ATTEMPTS_PER_CALL = 3
BACKOFF_SECONDS = (0.5, 1.0)
DUPLICATE_SUPPRESSED = "duplicate_suppressed"


class Identity(Protocol):
    identifier: str

    @property
    def traits(self) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class Disposition:
    event_id: str
    status: str  # delivered | rejected | pending | duplicate_suppressed
    attempts: int
    last_error: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _disposition(entry: OutboxEntry, status: str | None = None) -> Disposition:
    return Disposition(entry.event_id, status or entry.status, entry.attempts, entry.last_error)


def _log(disposition: Disposition) -> Disposition:
    level = logging.INFO if disposition.status in (DELIVERED, DUPLICATE_SUPPRESSED) else logging.WARNING
    logger.log(level, "conversion_disposition %s", json.dumps(disposition.to_dict(), sort_keys=True))
    return disposition


class ConversionPublisher:
    def __init__(
        self,
        outbox: Outbox,
        sender: EventSender,
        *,
        max_attempts: int = MAX_ATTEMPTS_PER_CALL,
        backoff_seconds: tuple[float, ...] = BACKOFF_SECONDS,
    ) -> None:
        self._outbox = outbox
        self._sender = sender
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds or (0.0,)
        self._lock = asyncio.Lock()

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] = os.environ, outbox_path: Path | str = DEFAULT_OUTBOX
    ) -> ConversionPublisher:
        """Fails fast at runner start when the key is missing, not during a scored run."""
        key = environ.get("FLAGSMITH_ENVIRONMENT_KEY", "").strip()
        if not key:
            raise ValueError("FLAGSMITH_ENVIRONMENT_KEY is required to publish conversions")
        url = environ.get("FLAGSMITH_EVENTS_API_URL") or DEFAULT_EVENTS_API_URL
        return cls(Outbox(outbox_path), EventSender(key, events_api_url=url))

    async def __call__(self, identity: Identity, event: str) -> Disposition:
        try:
            async with self._lock:
                return _log(await self._publish(identity, event))
        except Exception:  # the runner must never be broken by delivery problems
            event_id = event_id_for(getattr(identity, "identifier", "?"), event)
            logger.exception("Conversion publish failed for event_id %s", event_id)
            return _log(Disposition(event_id, PENDING, 0, "publisher_error"))

    async def retry_pending(self) -> tuple[Disposition, ...]:
        async with self._lock:
            pending = [e for e in self._outbox.entries() if e.status == PENDING]
            return tuple([_log(await self._deliver(entry)) for entry in pending])

    def reconcile(self) -> dict[str, Any]:
        return _reconcile_outbox(self._outbox.path)

    async def _publish(self, identity: Identity, event: str) -> Disposition:
        existing = self._outbox.get(event_id_for(identity.identifier, event))
        if existing and existing.status == DELIVERED:
            return _disposition(existing, DUPLICATE_SUPPRESSED)
        if existing and existing.status == REJECTED:
            return _disposition(existing)
        entry = existing or self._queue(identity, event)
        if entry.status == REJECTED:
            return _disposition(entry)
        return await self._deliver(entry)

    def _queue(self, identity: Identity, event: str) -> OutboxEntry:
        now_ms = int(datetime.now().timestamp() * 1000)
        traits = dict(identity.traits)
        try:
            json.dumps(traits)
        except (TypeError, ValueError):
            entry = self._outbox.append_queued(identity.identifier, event, {"_unserialisable": True}, now_ms)
            return self._outbox.append_final(entry.event_id, REJECTED, "invalid_traits")
        return self._outbox.append_queued(identity.identifier, event, traits, now_ms)

    async def _deliver(self, entry: OutboxEntry) -> Disposition:
        for attempt in range(self._max_attempts):
            result = await asyncio.to_thread(self._sender.send, entry)
            entry = self._outbox.append_attempt(entry.event_id, result.outcome, result.detail)
            if result.outcome != TRANSIENT:
                entry = self._outbox.append_final(entry.event_id, result.outcome, result.detail)
                return _disposition(entry)
            if attempt + 1 < self._max_attempts:
                await asyncio.sleep(self._backoff[min(attempt, len(self._backoff) - 1)])
        return _disposition(entry)


def _reconcile_outbox(path: Path) -> dict[str, Any]:
    entries = Outbox(path).entries()
    ids = {status: [e.event_id for e in entries if e.status == status] for status in (DELIVERED, PENDING, REJECTED)}
    return {
        "delivered": len(ids[DELIVERED]),
        "pending": len(ids[PENDING]),
        "rejected": len(ids[REJECTED]),
        "pending_ids": ids[PENDING],
        "rejected_ids": ids[REJECTED],
    }


def main(argv: list[str] | None = None) -> int:
    """``reconcile`` (no key needed) exits 1 if anything is pending or rejected;
    ``retry`` resends pending conversions and exits 1 if any remain pending."""
    import argparse

    parser = argparse.ArgumentParser(prog="python -m flagsmith_integration.conversions")
    parser.add_argument("command", choices=["reconcile", "retry"])
    parser.add_argument("--outbox", default=str(DEFAULT_OUTBOX))
    args = parser.parse_args(argv)
    if args.command == "reconcile":
        report = _reconcile_outbox(Path(args.outbox))
        print(json.dumps(report, indent=2))
        return 1 if report["pending"] or report["rejected"] else 0
    publisher = ConversionPublisher.from_env(outbox_path=args.outbox)
    asyncio.run(publisher.retry_pending())
    report = publisher.reconcile()
    print(json.dumps(report, indent=2))
    return 1 if report["pending"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
