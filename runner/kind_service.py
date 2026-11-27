"""Run traffic against a kind Service without pinning it to a workload pod."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit

from kubernetes import client
import yaml


RELAY_PORT = 18080
RELAY = """
import asyncio
import sys

async def copy(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()

async def relay(incoming, outgoing):
    upstream = None
    try:
        reader, upstream = await asyncio.open_connection(sys.argv[1], int(sys.argv[2]))
        async with asyncio.TaskGroup() as group:
            group.create_task(copy(incoming, upstream))
            group.create_task(copy(reader, outgoing))
    finally:
        outgoing.close()
        if upstream is not None:
            upstream.close()

async def main():
    async with await asyncio.start_server(relay, "0.0.0.0", int(sys.argv[3])) as server:
        await server.serve_forever()

asyncio.run(main())
"""


def _checked_output(*command: str, timeout: int) -> str:
    # Keep tool stderr out of exported evidence. Some tools print kubeconfig details.
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise ValueError(f"{command[0]} {command[1]} failed (exit {result.returncode})")
    return result.stdout


@contextmanager
def local_kind_config(context: str):
    """Build a private kubeconfig from kind itself, independent of the current context."""
    if not re.fullmatch(r"kind-[a-z0-9][a-z0-9-]*", context):
        raise ValueError("an explicit local kind context is required")
    cluster = context.removeprefix("kind-")
    clusters = _checked_output("kind", "get", "clusters", timeout=15)
    if cluster not in clusters.splitlines():
        raise ValueError("the selected kind cluster is not registered locally")

    kubeconfig = _checked_output("kind", "get", "kubeconfig", "--name", cluster, timeout=15)
    document = yaml.safe_load(kubeconfig)
    clusters = document.get("clusters", [])
    if document.get("current-context") != context or len(clusters) != 1:
        raise ValueError("kind returned an unexpected kubeconfig")
    server = urlsplit(clusters[0]["cluster"]["server"])
    if server.scheme != "https" or not server.hostname or not (
        server.hostname == "localhost" or ipaddress.ip_address(server.hostname).is_loopback
    ):
        raise ValueError("the kind API endpoint must be HTTPS on loopback")
    with tempfile.TemporaryDirectory(prefix="doom-kubeconfig-") as directory:
        path = Path(directory) / "config"
        path.touch(mode=0o600)
        path.write_text(kubeconfig)
        yield path


def load_sample_image(context: str, image: str) -> str:
    metadata = json.loads(_checked_output("docker", "image", "inspect", "--", image, timeout=15))[0]
    digest = metadata.get("Id", "")
    if (metadata.get("Config", {}).get("Entrypoint") != ["python", "-m", "sample_service"]
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)):
        raise ValueError("image must be a locally built Dr Doom sample image")
    _checked_output(
        "kind", "load", "docker-image", "--name", context.removeprefix("kind-"), "--", image,
        timeout=180,
    )
    return digest


@asynccontextmanager
async def service_via_relay(core, *, kubeconfig: Path, context: str, namespace: str,
                            image: str, service_url: str, service_port: int):
    """Forward to a stable relay pod, whose TCP connections still hit the ClusterIP."""
    relay = client.V1Pod(
        metadata=client.V1ObjectMeta(name="traffic-relay"),
        spec=client.V1PodSpec(
            restart_policy="Never",
            containers=[client.V1Container(
                name="relay",
                image=image,
                image_pull_policy="Never",
                command=["python", "-c", RELAY, urlsplit(service_url).hostname,
                         str(service_port), str(RELAY_PORT)],
                readiness_probe=client.V1Probe(
                    tcp_socket=client.V1TCPSocketAction(port=RELAY_PORT), period_seconds=1,
                ),
            )],
        ),
    )
    await asyncio.to_thread(core.create_namespaced_pod, namespace, relay, _request_timeout=5)
    args = ("kubectl", "--kubeconfig", str(kubeconfig), "--context", context, "-n", namespace)
    await asyncio.to_thread(
        _checked_output, *args, "wait", "--for=condition=Ready", "pod/traffic-relay",
        "--timeout=60s", timeout=65,
    )
    forward = await asyncio.create_subprocess_exec(
        *args, "port-forward", "--address=127.0.0.1", "pod/traffic-relay", f":{RELAY_PORT}",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    drain = None
    try:
        async with asyncio.timeout(15):
            while line := await forward.stdout.readline():
                match = re.fullmatch(rb"Forwarding from 127\.0\.0\.1:(\d+) -> 18080\s*", line)
                if match:
                    break
            else:
                raise RuntimeError("kubectl could not forward to the traffic relay")

        async def discard_output():
            while await forward.stdout.read(4096):
                pass

        drain = asyncio.create_task(discard_output())
        yield f"http://127.0.0.1:{int(match[1])}"
        if forward.returncode is not None:
            raise RuntimeError("kubectl traffic relay stopped during the rehearsal")
    finally:
        if forward.returncode is None:
            try:
                forward.terminate()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(forward.wait(), timeout=5)
        except TimeoutError:
            try:
                forward.kill()
            except ProcessLookupError:
                pass
            await forward.wait()
        if drain is not None:
            await drain
