"""Pinned cluster, lane, and rollout constants for Dr Doom (A05, A11)."""

PINNED_KIND_NODE_IMAGE: str = "kindest/node:v1.31.2"
DEFAULT_CLUSTER_NAME: str = "dr-doom"
DEFAULT_IMAGE_TAG: str = "dr-doom-sample:local"

SCORED_LANES: tuple[str, ...] = ("lane-1", "lane-2", "lane-3", "lane-4")
REDUCER_LANES: tuple[str, ...] = ("reduce-1", "reduce-2", "reduce-3")
DEMO_NAMESPACE: str = "demo"

DEFAULT_CONTAINER_PORT: int = 8080
DEFAULT_SERVICE_PORT: int = 80
DEFAULT_TERMINATION_GRACE_SECONDS: int = 50

# Frozen scored rollout strategy (A05, Page 2).
SCORED_REPLICAS: int = 1
SCORED_MAX_SURGE: int = 1
SCORED_MAX_UNAVAILABLE: int = 0

FLAGSMITH_SECRET_NAME: str = "flagsmith-runtime-secret"
FLAGSMITH_SECRET_KEY: str = "FLAGSMITH_ENVIRONMENT_KEY"
