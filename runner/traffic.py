"""Send the recorded HTTP workload and collect client-side evidence."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
import errno
from time import monotonic

import httpx

from runner.evidence import RequestObservation, RequestOutcome
from runner.profiles import ClientSettings
from runner.workload import PlannedRequest


@dataclass(frozen=True)
class TimedObservation:
    result: RequestObservation
    sent_offset_ms: int
    finished_offset_ms: int | None
    pod_uid: str | None = None
    request_id_matches: bool = False


def open_client(settings: ClientSettings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        http1=True,
        http2=False,
        follow_redirects=False,
        trust_env=False,
        limits=httpx.Limits(
            max_connections=settings.max_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
        timeout=httpx.Timeout(settings.timeout_ms / 1_000),
    )


def transport_error_kind(error: httpx.RequestError) -> str:
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, OSError):
            if cause.errno == errno.ECONNREFUSED:
                return "connection_refused"
            if cause.errno == errno.ECONNRESET:
                return "connection_reset"
        cause = cause.__cause__
    if isinstance(error, httpx.RemoteProtocolError):
        return "protocol_error"
    return "transport_error"


async def send_workload(
    client: httpx.AsyncClient,
    requests: tuple[PlannedRequest, ...],
    *,
    concurrency: int,
    started_at: float,
    build_request: Callable[[httpx.AsyncClient, PlannedRequest], httpx.Request],
    observe: Callable[[TimedObservation], None] | None = None,
) -> tuple[TimedObservation, ...]:
    """Apply offered offsets relative to the same clock as the rollout."""
    if type(concurrency) is not int or concurrency < 1:
        raise ValueError("concurrency must be a positive integer")
    slots = asyncio.Semaphore(concurrency)
    results: list[TimedObservation | None] = [None] * len(requests)

    async def send_one(index: int, planned: PlannedRequest) -> None:
        await asyncio.sleep(max(0, started_at + planned.offered_offset_ms / 1_000 - monotonic()))
        async with slots:
            request = build_request(client, planned)
            sent = round((monotonic() - started_at) * 1_000)
            if observe is not None:
                observe(TimedObservation(RequestObservation(
                    planned.request_id, RequestOutcome.UNOBSERVED,
                    error_kind="response_not_observed", sent_offset_ms=sent,
                ), sent, None))
            pod_uid = None
            request_id_matches = False
            try:
                response = await client.send(request)
            except httpx.RequestError as error:
                outcome = RequestObservation(
                    planned.request_id, RequestOutcome.FAILED,
                    error_kind=transport_error_kind(error),
                )
            else:
                pod_uid = response.headers.get("X-Pod-UID")
                request_id_matches = response.headers.get("X-Request-ID") == planned.request_id
                status = response.status_code
                outcome = RequestObservation(
                    planned.request_id,
                    RequestOutcome.COMPLETED if 200 <= status < 300 else RequestOutcome.FAILED,
                    status,
                    None if 200 <= status < 300 else "server_error" if status >= 500 else "http_error",
                )
            finished = round((monotonic() - started_at) * 1_000)
            observed = TimedObservation(
                replace(outcome, sent_offset_ms=sent, finished_offset_ms=finished),
                sent, finished, pod_uid, request_id_matches,
            )

            results[index] = observed
            if observe is not None:
                observe(observed)

    async with asyncio.TaskGroup() as group:
        for index, request in enumerate(requests):
            group.create_task(send_one(index, request))

    return tuple(result for result in results if result is not None)
