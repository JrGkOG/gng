"""Request evidence shared by the observer, ledger, and replay logic."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


class RequestOutcome(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    UNOBSERVED = "unobserved"


@dataclass(frozen=True)
class RequestObservation:
    request_id: str
    outcome: RequestOutcome
    http_status: int | None = None
    error_kind: str | None = None
    sent_offset_ms: int | None = None
    finished_offset_ms: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id:
            raise ValueError("request_id must be nonempty")
        if not isinstance(self.outcome, RequestOutcome):
            raise ValueError("outcome must be a RequestOutcome")
        if self.http_status is not None and (
            type(self.http_status) is not int or not 100 <= self.http_status <= 599
        ):
            raise ValueError("http_status must be an integer from 100 to 599")
        if any(type(value) is not int or value < 0 for value in
               (self.sent_offset_ms, self.finished_offset_ms) if value is not None):
            raise ValueError("request offsets must be nonnegative integers")
        if self.finished_offset_ms is not None and (
            self.sent_offset_ms is None or self.finished_offset_ms < self.sent_offset_ms
        ):
            raise ValueError("request completion must follow dispatch")
        if self.outcome is RequestOutcome.COMPLETED and (
            self.error_kind or self.http_status is None or not 200 <= self.http_status < 300
        ):
            raise ValueError("a completed request needs a 2xx response and no error")
        if self.outcome is not RequestOutcome.COMPLETED and not self.error_kind:
            raise ValueError("a failed or unobserved request needs a reason")


@dataclass(frozen=True)
class PodObservation:
    pod_uid: str
    kind: str
    offset_ms: int
    applied_mode: str | None = None

    def __post_init__(self) -> None:
        if not self.pod_uid or not self.kind:
            raise ValueError("pod_uid and observation kind are required")
        if type(self.offset_ms) is not int or self.offset_ms < 0:
            raise ValueError("observation offset must be a nonnegative integer")


def reconcile_requests(
    expected_ids: Iterable[str], observations: Iterable[RequestObservation]
) -> tuple[RequestObservation, ...]:
    """Produce one terminal observation per offered request, in schedule order."""
    expected = tuple(expected_ids)
    expected_set = set(expected)
    if len(expected) != len(expected_set):
        raise ValueError("the request schedule has duplicate IDs")

    observed: dict[str, RequestObservation] = {}
    for observation in observations:
        request_id = observation.request_id
        if request_id not in expected_set:
            raise ValueError(f"observation for an unplanned request: {request_id}")
        if request_id in observed and observed[request_id] != observation:
            raise ValueError(f"conflicting observations for request: {request_id}")
        observed[request_id] = observation

    return tuple(
        observed[request_id] if request_id in observed else
        RequestObservation(request_id, RequestOutcome.UNOBSERVED, error_kind="missing_observation")
        for request_id in expected
    )
