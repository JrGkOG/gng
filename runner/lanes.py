"""Schedule isolated rehearsals and stop the batch at a policy boundary."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

Job = TypeVar("Job")
Result = TypeVar("Result")
LaneJob = Callable[[Job, str, Callable[[], Awaitable[None]]], Awaitable[Result]]


class RehearsalsDisabled(Exception):
    pass


@dataclass(frozen=True)
class LaneResult(Generic[Result]):
    namespace: str | None
    result: Result | None = None
    canceled: bool = False
    error: str | None = None


async def run_lanes(
    jobs: Sequence[Job],
    *,
    execute: LaneJob[Job, Result],
    enabled: Callable[[], Awaitable[bool]],
    deadline_seconds: float,
    lane_count: int = 4,
) -> tuple[LaneResult[Result], ...]:
    """Execute each job in one lane, preserving order in the returned report.

    The adapter must call the supplied checkpoint immediately before it patches
    the Deployment, as policy may change between setup and rollout.
    """
    if type(lane_count) is not int or not 1 <= lane_count <= 4 or deadline_seconds <= 0:
        raise ValueError("invalid lane count or deadline")

    stopped = False
    check_lock = asyncio.Lock()
    waiting = iter(enumerate(jobs))
    outcomes: list[LaneResult[Result] | None] = [None] * len(jobs)

    async def checkpoint() -> None:
        nonlocal stopped
        async with check_lock:
            if stopped or not await enabled():
                stopped = True
                raise RehearsalsDisabled

    async def worker(namespace: str) -> None:
        for position, job in waiting:
            try:
                async with asyncio.timeout(deadline_seconds):
                    await checkpoint()
                    result = await execute(job, namespace, checkpoint)
            except RehearsalsDisabled:
                outcomes[position] = LaneResult(namespace, canceled=True)
                return
            except ExceptionGroup as errors:
                if errors.subgroup(lambda error: not isinstance(
                    error, (BaseExceptionGroup, RehearsalsDisabled),
                )) is None:
                    outcomes[position] = LaneResult(namespace, canceled=True)
                    return
                outcomes[position] = LaneResult(namespace, error="rehearsal_failed")
            except TimeoutError:
                outcomes[position] = LaneResult(namespace, error="deadline_exceeded")
            except Exception as error:
                # Keep other lanes running, and report a category without credentials or URLs.
                outcomes[position] = LaneResult(namespace, error=type(error).__name__)
            else:
                outcomes[position] = LaneResult(namespace, result=result)

    async with asyncio.TaskGroup() as group:
        for lane in range(min(lane_count, len(jobs))):
            group.create_task(worker(f"lane-{lane + 1}"))
    return tuple(item if item is not None else LaneResult(None, canceled=True) for item in outcomes)
