# runner

Owner: B.

Identity-driven rehearsals, async traffic, observers, SQLite evidence, rollout clocks, four lanes and shared replay engine. Never select the scored shutdown arm.

Install the runner dependencies with `python3.12 -m pip install -r runner/requirements.txt`. Run tests from the repository root with `python3.12 -m unittest discover -s tests/runner`.

The runner implements deterministic traffic, SQLite evidence, baseline-first replay, Kubernetes rollout observation, four-lane scheduling, and scored runs through injected adapters. `run_scored_batch` accepts an explicit schedule from C's frozen protocol. The live service preparation and evidence adapter belongs to the A handoff. It provides the request builder, rollout callback, old pod UIDs, applied shutdown modes, and completed request IDs. C provides identity assignment, the stop flag, and conversion delivery. D owns the shared schema review.

Live kind timing, native conversion delivery, and verified replay against the selected settings require the team handoffs. Synthetic status and fixture measurements must be kept out of experiment results.

See [PLAN.md](PLAN.md) for the 34-slice review checklist.

## Watch an external rollout

Start the read-only observer before another terminal or deployment tool
changes the Deployment's pod template. The command needs the Deployment and
its Service in the same namespace.

```sh
python -m runner.watch_cli --context kind-dr-doom --namespace demo \
  --deployment sample --service sample --timeout 60 --json
```

The shared dispatcher exposes the same options as `doom watch`. The
observer needs `get` on Deployments and Services, and `list` on Pods,
ReplicaSets and EndpointSlices. It can also use `get` on `pods/log` to read
shutdown decisions from Doom sample pods. No write permissions are needed.

The versioned report follows one Deployment and one replacement ReplicaSet
by UID. Start it before the rollout to measure the handoff from known
original pods. An in-progress rollout on the first sample is a late attach.
If the rollout already finished before attachment, the command waits for
the next pod-template change. A later Deployment generation supersedes the
target while the watcher is running.

Report offsets are milliseconds since observation began. A Ready
condition's Kubernetes timestamp is separate from the observation offset.
The rollout's actual start and patch acknowledgement are unknown. The
watcher reports transitions visible when it polls and may miss changes
between samples. Partial reports retain the observed events and leave
unobserved timing fields null. Exit codes are 0 for a complete handoff, 2
for partial evidence or setup errors, 3 for forbidden access, 4 for a
missing target, and 130 for an interrupted watch.

### Offline repair comparison

With A's kind replay adapter available, build and load the recorded sample image into your disposable kind cluster. Run the same recipe against its losing mode and the proposed repair:

```bash
python -m runner.offline_repair artifacts/recipe.yaml \
  --image dr-doom-sample:local --context kind-dr-doom \
  --repair-mode sleep_then_drain --out artifacts/repair-report.json
```

The command checks the local image ID against the recipe, allocates fresh namespaces, and records every baseline and rollout verdict. Exit 0 means the comparison verified the repair. Exit 1 means verification failed, and exit 2 means the comparison was inconclusive or the command rejected its inputs. No cloud key is needed.

## Offline rollout rehearsal

From the repository root, run `make setup`, activate `.venv`, and add the
branch-local launcher to your PATH. The launcher is scoped to rehearse until
the shared CLI entry point is available.

```sh
. .venv/bin/activate
export PATH="$PWD/runner:$PATH"
kind create cluster --name dr-doom
docker build -t dr-doom-sample:local -f sample_service/Dockerfile .
doom rehearse --context kind-dr-doom --profile short_api --seed 42 \
  --image dr-doom-sample:local --out artifacts/rehearse-clean
doom rehearse --context kind-dr-doom --profile long_requests --seed 108 \
  --image dr-doom-sample:local --mode prestop_sleep --out artifacts/rehearse-drop
```

Reuse an existing local kind cluster when one is available. Each output
directory must be new. The command verifies the cluster through kind and
loads the local sample image. It creates an isolated namespace and deletes
only that namespace using its Kubernetes UID. Requests travel through the
ClusterIP Service. The loopback port-forward targets a dedicated relay pod,
which creates the Service connections from inside the cluster.

Both profiles use repeatable schedules with a non-pooled HTTP/1.1 client.
The default offline preset is `sleep_then_drain`. Exit 0 means complete
evidence and zero failed requests, 1 means a measured request failure, and
2 means invalid input or an inconclusive run. A supported failure observed
during the rollout also writes `recipe.yaml`. The replay runner can use it
to check a no-rollout baseline and determine whether the failure reproduces.

The output includes `evidence.json` and a version 1 `run-record-*.json`.
Start the read-only dashboard API with
`DR_DOOM_RUNS_DIR="$PWD/artifacts/rehearse-clean" make api`, and run
`make web` in another terminal. Open the run with the `offline-` prefix.
Offsets share the runner's monotonic clock. Pod and endpoint timestamps
are first observations. Unavailable request acceptance timestamps stay
unknown. No Flagsmith key is needed for these commands.
