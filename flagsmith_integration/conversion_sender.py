"""C05 sender: POST one conversion to the Flagsmith events API and classify the result.

The payload has the same shape the pinned SDK (flagsmith==6.7.0) sends, as pinned by
tests/experiments/test_flagsmith_sdk_events_contract.py. Unlike the SDK's worker, the
outcome is read per event from the response, which on the live API is
``202 {"accepted": N, "rejected": [...]}`` (verified 2026-11-26).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import requests

from flagsmith_integration.conversion_outbox import OutboxEntry

logger = logging.getLogger(__name__)

DEFAULT_EVENTS_API_URL = "https://events.api.flagsmith.com"
EVENTS_PATH = "/v1/events"
SEND_TIMEOUT_SECONDS = 3.0
SOURCE = "dr-doom-c05"
TRANSIENT_STATUSES = frozenset({408, 429})
AUTH_STATUSES = frozenset({401, 403})
DELIVERED, REJECTED, TRANSIENT = "delivered", "rejected", "transient"


@dataclass(frozen=True)
class SendResult:
    outcome: str  # delivered | rejected | transient
    detail: str | None


def build_payload(entry: OutboxEntry) -> dict[str, Any]:
    return {
        "event": entry.event,
        "feature_name": None,
        "identifier": entry.identifier,
        "value": None,
        "traits": entry.traits,
        "metadata": {"event_id": entry.event_id, "source": SOURCE},
        "timestamp": entry.queued_at_ms,  # original time; never refreshed on retry
    }


def _classify_accepted(body: Any) -> SendResult:
    if not isinstance(body, dict) or not isinstance(body.get("accepted"), int):
        return SendResult(TRANSIENT, "unconfirmed_response")
    rejected = body.get("rejected") or []
    if rejected:
        reason = rejected[0].get("reason") if isinstance(rejected[0], dict) else rejected[0]
        return SendResult(REJECTED, f"rejected_by_api:{str(reason)[:200]}")
    if body["accepted"] >= 1:
        return SendResult(DELIVERED, None)
    return SendResult(TRANSIENT, "unconfirmed_response")


def _classify(response: requests.Response) -> SendResult:
    status = response.status_code
    if 200 <= status < 300:
        try:
            return _classify_accepted(response.json())
        except ValueError:
            return SendResult(TRANSIENT, "unconfirmed_response")
    if status in AUTH_STATUSES:
        return SendResult(TRANSIENT, "auth_error")  # bad/revoked key: fix the key, then retry
    if status in TRANSIENT_STATUSES or status >= 500:
        return SendResult(TRANSIENT, f"http_{status}")
    return SendResult(REJECTED, f"http_{status}")


class EventSender:
    def __init__(
        self,
        environment_key: str,
        events_api_url: str = DEFAULT_EVENTS_API_URL,
        timeout_seconds: float = SEND_TIMEOUT_SECONDS,
    ) -> None:
        self._key = environment_key
        self._url = events_api_url.rstrip("/") + EVENTS_PATH
        self._timeout = timeout_seconds

    def send(self, entry: OutboxEntry) -> SendResult:
        """One attempt. Never raises; never puts the key into the result."""
        try:
            response = requests.post(
                self._url,
                data=json.dumps({"events": [build_payload(entry)]}),
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "X-Environment-Key": self._key,
                },
                timeout=self._timeout,
            )
        except requests.RequestException as error:
            return SendResult(TRANSIENT, type(error).__name__)
        result = _classify(response)
        if result.detail and self._key in result.detail:
            return SendResult(result.outcome, result.detail.replace(self._key, "<redacted>"))
        return result
