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
