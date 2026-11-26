"""Runtime Kubernetes Secret injection from local git-ignored .env (A05).

Security invariants:
- Never write Flagsmith keys into YAML manifests, recipes, logs, or versioned files.
- Offline mode (`offline`) and CI/reducer replays (`replay`) require NO cloud keys.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from deploy.constants import FLAGSMITH_SECRET_KEY, FLAGSMITH_SECRET_NAME


@dataclass(frozen=True)
class SecretSyncResult:
    """Redacted audit summary of runtime Secret provisioning."""

    namespace: str
    secret_name: str
    required: bool
    synced: bool
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "namespace": self.namespace,
            "secret_name": self.secret_name,
            "required": self.required,
            "synced": self.synced,
            "source": self.source,
        }


def parse_dotenv_file(env_path: str | Path) -> dict[str, str]:
    """Read key=value entries from a local git-ignored .env file without mutating os.environ."""
    path = Path(env_path)
    if not path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        parsed[key] = value
    return parsed


def load_flagsmith_environment_key(
    env_file: str | Path | None = ".env",
    environ: Mapping[str, str] | None = None,
) -> tuple[str | None, str]:
    """Load server-side FLAGSMITH_ENVIRONMENT_KEY from env or git-ignored .env file.

    Explicitly rejects FLAGSMITH_MANAGEMENT_API_KEY injection into sample pods.
    """
    env = os.environ if environ is None else environ
    from_env = (env.get(FLAGSMITH_SECRET_KEY) or "").strip()
    if from_env:
        return from_env, "process_env"

    if env_file is not None:
        file_vars = parse_dotenv_file(env_file)
        from_file = (file_vars.get(FLAGSMITH_SECRET_KEY) or "").strip()
        if from_file:
            return from_file, f"dotenv:{Path(env_file).name}"

    return None, "missing"


def sync_runtime_secret(
    core_v1_api: Any,
    namespace: str,
    *,
    run_context: str = "lab",
    env_file: str | Path | None = ".env",
    environ: Mapping[str, str] | None = None,
    secret_name: str = FLAGSMITH_SECRET_NAME,
) -> SecretSyncResult:
    """Create or update the Flagsmith runtime Kubernetes Secret in memory via CoreV1Api (A05).

    Offline and replay contexts require no cloud key and skip Secret creation cleanly.
    """
    normalized_ctx = run_context.strip().lower()
    if normalized_ctx in {"offline", "replay"}:
        return SecretSyncResult(
            namespace=namespace,
            secret_name=secret_name,
            required=False,
            synced=False,
            source=f"not_required_for_{normalized_ctx}",
        )

    key_value, source = load_flagsmith_environment_key(env_file=env_file, environ=environ)
    if not key_value:
        raise RuntimeError(
            f"{FLAGSMITH_SECRET_KEY} is required for run_context={normalized_ctx!r} "
            "but was not found in environment or local .env file."
        )
    if not key_value.startswith("ser."):
        raise ValueError(
            f"{FLAGSMITH_SECRET_KEY} must be a Flagsmith server-side environment key starting with 'ser.' "
            "(never use a client-side key or management API key)."
        )

    from kubernetes import client
    from kubernetes.client.rest import ApiException

    secret_body = client.V1Secret(
        api_version="v1",
        kind="Secret",
        metadata=client.V1ObjectMeta(
            name=secret_name,
            namespace=namespace,
            labels={
                "app.kubernetes.io/part-of": "dr-doom",
                "dr-doom.io/managed-by": "deploy-secrets",
            },
        ),
        type="Opaque",
        string_data={FLAGSMITH_SECRET_KEY: key_value},
    )

    try:
        core_v1_api.read_namespaced_secret(name=secret_name, namespace=namespace)
        core_v1_api.replace_namespaced_secret(name=secret_name, namespace=namespace, body=secret_body)
    except ApiException as exc:
        if exc.status == 404:
            core_v1_api.create_namespaced_secret(namespace=namespace, body=secret_body)
        else:
            raise

    return SecretSyncResult(
        namespace=namespace,
        secret_name=secret_name,
        required=True,
        synced=True,
        source=source,
    )
