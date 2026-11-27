"""Record changes in the sample Service's EndpointSlice membership."""

from dataclasses import dataclass
import json

from kubernetes.client import DiscoveryV1Api

from runner.evidence import PodObservation


@dataclass(frozen=True)
class EndpointSnapshot:
    pods: dict[str, str]
    has_endpoints: bool


class EndpointObserver:
    def __init__(self, api: DiscoveryV1Api, namespace: str, service: str) -> None:
        self.api = api
        self.namespace = namespace
        self.service = service
        self.previous: dict[str, str] = {}

    def sample(self, offset_ms: int) -> tuple[PodObservation, ...]:
        return self.record(self.read().pods, offset_ms)

    def read(self) -> EndpointSnapshot:
        # The generated model rejects endpoints: null, which kind can return for an empty Service.
        with self.api.list_namespaced_endpoint_slice(
            self.namespace, label_selector=f"kubernetes.io/service-name={self.service}",
            _request_timeout=3, _preload_content=False,
        ) as response:
            slices = json.loads(response.data)["items"]

        current: dict[str, str] = {}
        has_endpoints = False
        for item in slices:
            entries = item.get("endpoints") or []
            has_endpoints |= bool(entries)
            for endpoint in entries:
                target = endpoint.get("targetRef") or {}
                uid = target.get("uid")
                if target.get("kind") != "Pod" or not uid:
                    continue
                conditions = endpoint.get("conditions") or {}
                if conditions.get("terminating") is True:
                    kind = "endpoint_terminating"
                elif conditions.get("ready") is True:
                    kind = "endpoint_ready"
                else:
                    kind = "endpoint_not_ready"
                current[uid] = kind
        return EndpointSnapshot(current, has_endpoints)

    def record(self, current: dict[str, str], offset_ms: int) -> tuple[PodObservation, ...]:
        changes = [
            PodObservation(uid, kind, offset_ms)
            for uid, kind in sorted(current.items())
            if self.previous.get(uid) != kind
        ]
        changes.extend(
            PodObservation(uid, "endpoint_removed", offset_ms)
            for uid in sorted(self.previous.keys() - current.keys())
        )
        self.previous = current
        return tuple(changes)
