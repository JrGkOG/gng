"""Record changes in the sample Service's EndpointSlice membership."""

from kubernetes.client import DiscoveryV1Api

from runner.evidence import PodObservation


class EndpointObserver:
    def __init__(self, api: DiscoveryV1Api, namespace: str, service: str) -> None:
        self.api = api
        self.namespace = namespace
        self.service = service
        self.previous: dict[str, str] = {}

    def sample(self, offset_ms: int) -> tuple[PodObservation, ...]:
        return self.record(self.read(), offset_ms)

    def read(self) -> dict[str, str]:
        slices = self.api.list_namespaced_endpoint_slice(
            self.namespace, label_selector=f"kubernetes.io/service-name={self.service}",
            _request_timeout=3,
        )
        current: dict[str, str] = {}
        for item in slices.items:
            for endpoint in item.endpoints:
                target = endpoint.target_ref
                if target is None or target.kind != "Pod" or not target.uid:
                    continue
                conditions = endpoint.conditions
                if conditions is not None and conditions.terminating is True:
                    kind = "endpoint_terminating"
                elif conditions is not None and conditions.ready is True:
                    kind = "endpoint_ready"
                else:
                    kind = "endpoint_not_ready"
                current[target.uid] = kind
        return current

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
