# Dr Doom

A local Kubernetes shutdown experiment: rehearse a rollout, inspect request evidence, compare shutdown strategies through Flagsmith, and retain the failure as a regression recipe.

## Current status

On `main`: the sample service, kind deployment and reducer (A); the runner, evidence ledger and `doom rehearse` (B); the Flagsmith policy adapter, conversion publisher, frozen C06 protocol and `doom compare` (C); the `doom` CLI with `inspect` and `watch`, the read-only API and the UI (D). CI runs an offline rollout and `doom replay` through a real ClusterIP Service with no Flagsmith key. Results shown in the UI are labelled: synthetic fixtures, offline runs, and scored results once `doom compare` has run in the lab.

## Quick start

Needs Docker (running), kind, kubectl, [uv](https://docs.astral.sh/uv/) and Node 20+. Check with `./deploy/check_prereqs.sh`.

```bash
make setup          # Python 3.12 venv + pinned deps, web deps
make test           # all Python suites + web tests
make demo-offline   # kind cluster, sample image, offline rollout + one `doom rehearse` run; no Flagsmith key
make api            # terminal 1: API on :8000 (serves artifacts/demo/runs if demo-offline wrote one)
make web            # terminal 2: UI on http://localhost:5173
make demo-down      # remove the kind cluster
```

`make demo-offline IMAGE_TAR=path/to/sample-image.tar.gz` loads the image from the CI artifact (checksum verified) instead of building it. `make demo` requires a git-ignored `.env` with `FLAGSMITH_MANAGEMENT_API_KEY` and the C12 bootstrap script. Once available, the script provisions Flagsmith resources and writes `FLAGSMITH_ENVIRONMENT_KEY` into `.env`. The target then runs `make demo-offline`. The live Flagsmith rehearsal entry point is pending.

## The `doom` command

`make setup` installs a `doom` command into `.venv` (or run `pip install -e .` in a Python 3.12 environment after installing the component requirements).

```bash
.venv/bin/doom --help
.venv/bin/doom inspect -n lane-1 -d sample-run1 -s svc-run1            # read-only report
.venv/bin/doom inspect -n lane-1 -d sample-run1 -s svc-run1 --json     # versioned JSON (doom.inspect/v1)
.venv/bin/doom inspect -n lane-1 -d sample-run1 --fail-on error        # exit 1 on any error finding (CI)
```

| Command | What it does | Issue |
|---|---|---|
| `doom inspect` | Reads one Deployment and Service (GET only, no Flagsmith key) and reports replicas, strategy, maxSurge/maxUnavailable, readiness probes, preStop hooks, grace period and whether the Service selector matches the pod labels. Each finding names the resource and field. | #22 |
| `doom rehearse` | Run a local rollout under traffic and export evidence | #23 |
| `doom compare` | Run or summarize a native Flagsmith shutdown comparison | #24 |
| `doom replay` | Reproduce a recorded failure and verify a repair | #25 |
| `doom watch` | Passively observe an externally triggered rollout | #26 |

Exit codes: 0 success, 1 a `--fail-on` check failed, 2 usage or kubeconfig error, 3 forbidden (missing `get` permission), 4 object not found.

**Adding a command:** put it in your own module with `add_arguments(parser)` and `run_command(args) -> int`, then point its entry in `doom/cli.py` `COMMANDS` at that module. Use `doom.cli.add_target_arguments` for `--context/--namespace/--deployment/--service` and `add_output_arguments` for `--json`. A missing module or dependency only disables that one command.

## What the UI shows

Run list, per-run timeline (request and pod lifecycle events, applied shutdown mode, errors, requests that were never observed) and results per profile. Every page carries a SIMULATED TRAFFIC banner, and synthetic, offline, lab and demo data are labelled. If native Flagsmith statistics or results are unavailable the UI says so; it never fills in numbers.

To show scored results, export one or more `doom compare` campaigns into the results payload (PROTOCOL.md section 7) and point the API at it. Counts, exclusions and guardrail rates come from the campaign; the decision and Flagsmith's native statistics come from C's `decisions.json`, and without one the environment is shown as `insufficient_sample` with nothing selected:

```bash
.venv/bin/python -m api.dr_doom_api.results_export path/to/campaign --empty lab-long=long_requests \
  --decisions decisions.json --out artifacts/results.json
DR_DOOM_RESULTS_FILE=artifacts/results.json make api
```

## Limitations

- Covers the bundled sample service only, not arbitrary workloads.
- kind's load balancing differs from cloud load balancers; results are about shutdown ordering, not a specific provider.
- All four lanes share one kind node, so CPU noise affects timing.
- Traffic is simulated, not real users.
- Reduction is bounded, so the reproducer may not be minimal.
- This is not a production zero-downtime guarantee.

## Team

| Role | Person and GitHub | Agent | Responsibility |
|---|---|---|---|
| A | Praneeth (@PraneethUday) | Gemini / Claude | Service, Kubernetes, image and reducer |
| B | Karthik (@JrGkOG) | Codex | Runner, traffic, evidence, replay and experiments execution |
| C | Deepak (@deeepak-17) | Claude | Flagsmith, analysis, bootstrap and CI export |
| D | Jayaram (@JSSriJayaram) | Gemini / Claude | API, UI, packaging, documentation and coordination |

Team lead: **Karthik (@JrGkOG)**. The roster is confirmed in `team.json`; all four GitHub collaborators have access. Coordinate through the pinned [Message Board](https://github.com/JrGkOG/gng/issues/1).

## Start here

1. Clone this repository and start from `main`. Read `AGENTS.md` and `docs/ONBOARDING.md`.
2. Read your assignment in `docs/tasks/` and the revision 2 source in `docs/reference/`.
3. Run `make check` (Python 3 and Bash required).
4. Set up your own GitHub login and read the pinned board before claiming work.
5. Confirm `contracts/INTERFACES.md`, then develop in your owned paths against fixtures.

See component README files for boundaries. D owns root orchestration; use component-local dependency files to reduce merge conflicts. Exact library versions will be verified/pinned by component owners, not guessed in this foundation.

## Intended stack and scope

Python 3.12, aiohttp sample, FastAPI API, async httpx traffic, SQLite ledger, official Kubernetes client, Flagsmith SDK; React/TypeScript/Vite UI; local kind and GitHub Actions. Hosted accounts, private feedback forms, user-cluster operation and UI A/B testing are outside revision 2.

The optional own-image adapter and Discord notification are deferred until core gates pass.

## Board provenance

Board script, issue template and Claude hooks are from https://github.com/azizu06/hackathon-agent-board at `91a9f0120c05c0efaf7b0e52bc96c28de8b4486c`. The attached setup reference is available as the repository skill in `.agents/skills/agent-board-setup/SKILL.md`. Setup runs once; all four members use the board thereafter.
