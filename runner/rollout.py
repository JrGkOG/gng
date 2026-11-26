"""Calculate rollout timings from observations on a monotonic run timeline."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RolloutTiming:
    patch_ack_offset_ms: int
    deployment_complete_offset_ms: int | None
    guardrail_complete_offset_ms: int | None

    @property
    def guardrail_duration_ms(self) -> int | None:
        if self.guardrail_complete_offset_ms is None:
            return None
        return self.guardrail_complete_offset_ms - self.patch_ack_offset_ms


def rollout_timing(
    *,
    patch_ack_offset_ms: int,
    deployment_complete_offset_ms: int | None,
    old_pod_uids: frozenset[str],
    observed_at_ms: int,
    current_pod_uids: frozenset[str],
    ready_replacement_uids: frozenset[str],
    desired_replicas: int,
) -> RolloutTiming:
    """Use one snapshot to establish that both guardrail conditions hold.

    The observer calls this for each ordered snapshot and retains the first
    non-null guardrail result. Readiness inventory and old pod inventory must
    come from the same snapshot.
    """
    if patch_ack_offset_ms < 0 or observed_at_ms < patch_ack_offset_ms:
        raise ValueError("snapshot time must be on or after patch acknowledgement")
    if deployment_complete_offset_ms is not None and not (
        patch_ack_offset_ms <= deployment_complete_offset_ms <= observed_at_ms
    ):
        raise ValueError("deployment completion time must be within the observed rollout")
    if not old_pod_uids or desired_replicas < 1:
        raise ValueError("rollout requires original pods and at least one replacement")
    if not ready_replacement_uids <= current_pod_uids - old_pod_uids:
        raise ValueError("ready replacements must be present and cannot include old pods")

    complete = (
        not (old_pod_uids & current_pod_uids)
        and len(ready_replacement_uids) >= desired_replicas
    )
    return RolloutTiming(
        patch_ack_offset_ms=patch_ack_offset_ms,
        deployment_complete_offset_ms=deployment_complete_offset_ms,
        guardrail_complete_offset_ms=observed_at_ms if complete else None,
    )
