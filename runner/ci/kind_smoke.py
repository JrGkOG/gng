"""Run an unscored rollout smoke through the sample's actual ClusterIP Service."""

import argparse
import asyncio
import json
import os
from time import monotonic

from kubernetes import client, config

from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter
from runner.kube_rollout import observe_rollout
from runner.endpoints import EndpointObserver
from runner.namespace import rehearsal_namespace
from runner.sample_service import PodLogCapture

IMAGE = os.environ.get("IMAGE_NAME", "dr-doom-sample:local")
PROBE = """
import json
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

url, name, count = sys.argv[1:]
for i in range(int(count)):
    request_id = f"{name}-{i}"
    request = Request(url + "/work?duration_ms=120", headers={"X-Request-ID": request_id})
    try:
        with urlopen(request, timeout=3) as response:
            print(json.dumps({"id": request_id, "status": response.status,
                              "pod_uid": response.headers.get("X-Pod-UID"),
                              "echoed_id": response.headers.get("X-Request-ID")}), flush=True)
    except (URLError, TimeoutError) as error:
        print(json.dumps({"id": request_id, "error": type(error).__name__}), flush=True)
    time.sleep(.1)
"""


async def kubectl(lane: str, *args: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "kubectl", "--context", context_name(), "-n", lane, *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(90):
            stdout, stderr = await process.communicate()
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(stderr.decode().strip())
    return stdout.decode()


def context_name() -> str:
    return f"kind-{os.environ.get('KIND_CLUSTER_NAME', 'doom-ci')}"


def validate_probe(row: dict, expected_pods: set[str]) -> None:
    if (row.get("status") != 200 or row.get("echoed_id") != row["id"]
            or row.get("pod_uid") not in expected_pods):
        raise RuntimeError(f"invalid Service response: {row}")


async def run_lane(index: int) -> dict:
    lane, run_id = f"lane-{index}", f"ci-smoke-{index}"
    started = monotonic()
    core = client.CoreV1Api()
    apps = client.AppsV1Api()
    deployer = KubernetesDeploymentAdapter(core_v1=core, apps_v1=apps, env_file=None)
    async with rehearsal_namespace(core, lane, cleanup_timeout_seconds=75):
        target = await asyncio.to_thread(deployer.deploy, DeploymentRequest(
            run_id=run_id, namespace=lane, identity=f"sim-short_api-{run_id}",
            traits={"workload_profile": "short_api", "traffic": "simulated"},
            pinned_image=IMAGE, run_context="replay", inject_flagsmith_secret=False,
            force_mode="sleep_then_drain", force_prestop_sleep_seconds=3,
            force_drain_timeout_seconds=2,
        ))
        await kubectl(lane, "run", "probe", f"--image={IMAGE}", "--image-pull-policy=Never",
                      "--restart=Never", "--command", "--", "sleep", "180")
        await kubectl(lane, "wait", "--for=condition=Ready", "pod/probe", "--timeout=60s")

        async def probe(name: str, count: int) -> list[dict]:
            output = await kubectl(lane, "exec", "probe", "--", "python", "-c", PROBE,
                                   target.service_target, name, str(count))
            return [json.loads(line) for line in output.splitlines()]

        before, = await probe("before", 1)
        old_uids = frozenset(target.pod_uids)
        validate_probe(before, set(old_uids))
        selector = f"dr-doom.io/run-id={run_id}"
        capture = PodLogCapture(core, lane, started)
        async with asyncio.TaskGroup() as group:
            requests = group.create_task(probe("during", 35))
            await asyncio.sleep(.5)
            rollout = await observe_rollout(
                apps, core, namespace=lane, deployment=target.deployment_name,
                pod_selector=selector, started_at=started, observation_timeout_seconds=45,
                capture_logs=capture.capture,
                endpoints=EndpointObserver(client.DiscoveryV1Api(), lane, target.service_name),
            )
        if rollout.timing.guardrail_duration_ms is None or rollout.timing.deployment_complete_offset_ms is None:
            raise RuntimeError("rollout timing is incomplete")
        after, = await probe("after", 1)
        ready_uids = {e.pod_uid for e in rollout.events if e.kind == "ready"}
        validate_probe(after, ready_uids - old_uids)
        pods = await asyncio.to_thread(core.list_namespaced_pod, lane, label_selector=selector)
        await capture.capture(pod.metadata.name for pod in pods.items)
        service = capture.evidence(run_id, old_uids)
        if not any(e.applied_mode == "sleep_then_drain" for e in service.shutdown_events):
            raise RuntimeError("the old pod's expected shutdown evidence was not captured")
        if not {before["id"], after["id"]} <= service.completed_request_ids:
            raise RuntimeError("successful probes are missing matching service evidence")
        events = sorted(rollout.events + service.shutdown_events, key=lambda event: event.offset_ms)
        kinds = {event.kind for event in events}
        if not {"endpoint_ready", "endpoint_removed", "deleted"} <= kinds:
            raise RuntimeError(f"missing endpoint/pod evidence: {sorted(kinds)}")
        result = {
            "lane": lane,
            "guardrail_ms": rollout.timing.guardrail_duration_ms,
            "deployment_complete_offset_ms": rollout.timing.deployment_complete_offset_ms,
            "probes": [before, *requests.result(), after],
            "events": [vars(event) for event in events],
            "observed_completions": sorted(service.completed_request_ids),
        }
    return result | {"wall_seconds_including_cleanup": round(monotonic() - started, 3)}


async def main(lanes: int) -> None:
    config.load_kube_config(context=context_name())
    start = monotonic()
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(run_lane(index)) for index in range(1, lanes + 1)]
    print(json.dumps({
        "classification": "unscored_kind_compatibility",
        "wall_seconds": round(monotonic() - start, 3),
        "lanes": [task.result() for task in tasks],
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lanes", type=int, choices=range(1, 5), default=1)
    asyncio.run(main(parser.parse_args().lanes))
