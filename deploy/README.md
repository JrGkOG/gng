# deploy

Owner: **Person A — Praneeth (`@PraneethUday`)**

Kubernetes manifests, local `kind` cluster setup (lane namespaces are created per rehearsal by B's runner), runtime Flagsmith Secret injection, local Docker image builder (`kind load docker-image`), A → B deployment adapter, and optional user-image adapter (`A01`, `A05`, `A11`, `A12`, `A13`).

See [PERSON_A_COMPLETE_GUIDE.md](PERSON_A_COMPLETE_GUIDE.md) for the complete reference, contracts, and Gate 1 / Gate 1b commands.

## Key Invariants (`A05`, `A11`)

- **Pinned kind node image:** `kindest/node:v1.31.2` ([kind-config.yaml](kind-config.yaml)).
- **Scored Deployment strategy:** `replicas: 1`, `maxSurge: 1`, `maxUnavailable: 0`, `terminationGracePeriodSeconds: 50`, `imagePullPolicy: Never`.
- **No mode override in scored labs:** `DeploymentRequest(run_context="lab", force_mode=...)` raises `ValueError`.
- **Secret hygiene:** `FLAGSMITH_ENVIRONMENT_KEY` is read at runtime from local git-ignored `.env` via [secrets.py](secrets.py) / [kind_setup.sh](kind_setup.sh) and never written to manifests, recipes, logs, or Git. `offline` and `replay` runs require no cloud key.
  - Both [secrets.py](secrets.py) and [kind_setup.sh](kind_setup.sh) reject keys that do not start with `ser.` (without echoing the key) so client-side or management API keys can never be injected into pods, and both support optional `export FLAGSMITH_ENVIRONMENT_KEY=...` syntax in `.env`.
  - Team Flagsmith decision (Issue #1 comments #45/#46/#48): **Jayaram's (`@JSSriJayaram`) Flagsmith org is the final main team account** (`lab-short`, `lab-long`, `demo`); Deepak's org is backup only and must not be used for runs. Obtain the `lab-short` server-side key privately from Jayaram for your local git-ignored `.env`.
  - `kind_setup.sh` passes the key to `kubectl` through a private `0600` temp file (`--from-env-file`), never as a command-line argument, which any local user could see with `ps`.
  - `sample_service/Dockerfile.dockerignore` keeps `.env` out of the Docker build context, and `sample_service/Dockerfile` installs `sample_service/requirements.txt` and `flagsmith_integration/requirements.txt` in one atomic `pip install` pass.
- **Evidence for B:** old pods' logs are deleted with the pod, so B must follow them live with `KubernetesDeploymentAdapter.follow_pod_evidence(namespace, pod_name)`; `pod_names_by_uid()` maps the contract's pod UIDs to names.
- **Cleanup:** `deploy/kind_cleanup.sh` removes labeled `deployment,service,configmap,pod` objects (or tears down the entire kind cluster with `--all`).
- **Root `Makefile` hook for D:** `deploy/build_image.sh` builds `dr-doom-sample:local`, records `artifacts/image-digest.json`, and loads into `kind`.

## Fixtures (`deploy/fixtures/`)

- [deployment-request.example.json](fixtures/deployment-request.example.json) — Synthetic A → B input (`synthetic: true`).
- [deployment-target.example.json](fixtures/deployment-target.example.json) — Synthetic A → B output (`synthetic: true`).
