# Dr Doom

A local Kubernetes shutdown experiment: rehearse a rollout, inspect request evidence, compare shutdown strategies through Flagsmith, and retain the failure as a regression recipe.

## Current status

Shared repository foundation only. The service, runner, UI, native experiments and demo commands have not been implemented. `make check` validates the scaffold; it does not run a rehearsal.

## Team

| Role | Person and GitHub | Agent | Responsibility |
|---|---|---|---|
| A | Praneeth (@PraneethUday) | Gemini / Claude | Service, Kubernetes, image and reducer |
| B | Karthik (@JrGkOG) | Codex | Runner, traffic, evidence, replay and experiments execution |
| C | Deepak (@deeepak-17) | Claude | Flagsmith, analysis, bootstrap and CI export |
| D | Jayaram (@JSSriJayaram) | Gemini / Claude | API, UI, packaging, documentation and coordination |

Team lead: **Karthik (@JrGkOG)**. The roster is confirmed in `team.json`; the live board issue is still pending GitHub authentication. Jayaram’s invitation was pending in the supplied access screenshot and must be accepted before he can use collaborator permissions.

## Start here

1. Read `AGENTS.md` and `docs/ONBOARDING.md`.
2. Read your assignment in `docs/tasks/` and the revision 2 source in `docs/reference/`.
3. Run `make check` (Python 3 and Bash required).
4. Set up your own GitHub login and read the pinned board before claiming work.
5. Confirm `contracts/INTERFACES.md`, then develop in your owned paths against fixtures.

See component README files for boundaries. D owns root orchestration; use component-local dependency files to reduce merge conflicts. Exact library versions will be verified/pinned by component owners, not guessed in this foundation.

## Intended stack and scope

Python 3.12, aiohttp sample, FastAPI API, async httpx traffic, SQLite ledger, official Kubernetes client, Flagsmith SDK; React/TypeScript/Vite UI; local kind and GitHub Actions. Hosted accounts, private feedback forms, user-cluster operation and UI A/B testing are outside revision 2.

`make demo`, `make demo-offline` and `make image` are future implementation deliverables, not available commands. The optional own-image adapter and Discord notification are deferred until core gates pass.

## Board provenance

Board script, issue template and Claude hooks are from https://github.com/azizu06/hackathon-agent-board at `91a9f0120c05c0efaf7b0e52bc96c28de8b4486c`. The attached setup reference is available as the repository skill in `.agents/skills/agent-board-setup/SKILL.md`. Setup runs once; all four members use the board thereafter.
