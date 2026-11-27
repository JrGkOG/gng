"""Give a rehearsal an owned namespace and clean it up before lane reuse."""

import asyncio
from contextlib import asynccontextmanager
import re
from time import monotonic

from kubernetes.client import CoreV1Api, V1DeleteOptions, V1Namespace, V1ObjectMeta, V1Preconditions
from kubernetes.client.exceptions import ApiException


LANE_NAMES = frozenset(f"lane-{index}" for index in range(1, 5))


@asynccontextmanager
async def rehearsal_namespace(
    core: CoreV1Api, name: str, *, cleanup_timeout_seconds: float = 20,
):
    """Create a fresh rehearsal namespace and delete only the UID created here."""
    owned_rehearsal = re.fullmatch(r"rehearse-[0-9a-f]{12}", name)
    if (name not in LANE_NAMES and not owned_rehearsal) or cleanup_timeout_seconds <= 0:
        raise ValueError("invalid lane name or cleanup timeout")
    creation = asyncio.create_task(asyncio.to_thread(
        core.create_namespace, V1Namespace(metadata=V1ObjectMeta(name=name)), _request_timeout=3,
    ))
    created = None
    try:
        created = await asyncio.shield(creation)
        yield name
    finally:
        # If cancellation arrived during create, receive the UID before cleanup.
        if created is None and not creation.cancelled():
            created = await creation
        if created is not None:
            uid = created.metadata.uid
            if not uid:
                raise RuntimeError("Kubernetes did not return a namespace UID")
            try:
                await asyncio.to_thread(
                    core.delete_namespace, name,
                    body=V1DeleteOptions(preconditions=V1Preconditions(uid=uid)), _request_timeout=3,
                )
            except ApiException as error:
                if error.status != 404:
                    raise
            deadline = monotonic() + cleanup_timeout_seconds
            while monotonic() < deadline:
                try:
                    current = await asyncio.to_thread(core.read_namespace, name, _request_timeout=3)
                except ApiException as error:
                    if error.status != 404:
                        raise
                    break
                if current.metadata.uid != uid:
                    break
                await asyncio.sleep(min(0.2, max(0, deadline - monotonic())))
            else:
                raise TimeoutError(f"namespace cleanup did not complete: {name}")
