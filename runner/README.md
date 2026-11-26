# runner

Owner: B.

Identity-driven rehearsals, async traffic, observers, SQLite evidence, rollout clocks, four lanes and shared replay engine. Never select the scored shutdown arm.

Install the runner dependencies with `python3.12 -m pip install -r runner/requirements.txt`. Run tests from the repository root with `python3.12 -m unittest discover -s tests/runner`.

The runner implements deterministic traffic, SQLite evidence, baseline-first replay, Kubernetes rollout observation, four-lane scheduling, and scored runs through injected adapters. `run_scored_batch` accepts an explicit schedule from C's frozen protocol. The live service preparation and evidence adapter belongs to the A handoff. It provides the request builder, rollout callback, old pod UIDs, applied shutdown modes, and completed request IDs. C provides identity assignment, the stop flag, and conversion delivery. D owns the shared schema review.

Live kind timing, native conversion delivery, and verified replay against the selected settings require the team handoffs. Synthetic status and fixture measurements must be kept out of experiment results.

See [PLAN.md](PLAN.md) for the 34-slice review checklist.

### Offline repair comparison

With A's kind replay adapter available, build and load the recorded sample image into your disposable kind cluster. Run the same recipe against its losing mode and the proposed repair:

```bash
python -m runner.offline_repair artifacts/recipe.yaml \
  --image dr-doom-sample:local --context kind-dr-doom \
  --repair-mode sleep_then_drain --out artifacts/repair-report.json
```

The command checks the local image ID against the recipe, allocates fresh namespaces, and records every baseline and rollout verdict. Exit 0 means the comparison verified the repair. Exit 1 means verification failed, and exit 2 means the comparison was inconclusive or the command rejected its inputs. No cloud key is needed.
