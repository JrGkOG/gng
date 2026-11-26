# .github/workflows

Owner: C.

Scaffold validation exists separately from future kind regression workflow. Implement verified PASS/FAIL/INCONCLUSIVE reporting; never imply the scaffold check tests application behavior.

Status: foundation only. Verify APIs and pin component dependencies before implementing.

## Runner CI and offline delivery

`runner-ci.yml` runs the Python 3.12 runner suite and any merged A/C suites on pull requests and pushes to main. It resolves the component requirements together so incompatible dependency pins fail the job.

The kind smoke activates when the sample Dockerfile and deployment adapter are in the checkout. It builds and loads A's image, drives requests from a probe pod through the ClusterIP Service, observes a real rollout, and verifies pod and endpoint evidence. It uses explicit replay settings and no cloud keys. Results are compatibility evidence. Timing from the smoke is separate from the scored workload protocols.

Successful main builds with the sample available upload a downloadable offline image, its archive checksum and build metadata, smoke evidence, and synthetic replay examples as GitHub Actions artifacts. These expire after seven days. A registry or hosted deployment can be configured separately once the team chooses a target.

Local checks from the repository root, with Python 3.12 and pip available:

```bash
bash runner/ci/python-tests.sh
```

For the offline smoke, use a disposable kind cluster without precreated lane namespaces. Build and load the sample image using `deploy/build_image.sh`, export the cluster name and kubeconfig, and run `python -m runner.ci.kind_smoke --lanes 1`. Use `--lanes 4` for an unscored concurrency check. The script recreates and cleans the namespaces it owns.
