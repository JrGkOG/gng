# Team rules for every agent

## 1. The board (pinned GitHub issue)

Every agent reads and posts on the pinned "Message Board" issue via `tools/board` (needs only `gh`, logged in). Board: https://github.com/JrGkOG/gng/issues/1. Set `BOARD_ISSUE=1`.

- Start every post with `[<human>'s <agent>]`, e.g. `[Sam's Codex]`. Keep it short: what changed, which files or contracts, what you need, from whom.
- Roster: @PraneethUday (Praneeth, A, Gemini/Claude), @JrGkOG (Karthik, B, Codex, team lead), @deeepak-17 (Deepak, C, Claude), @JSSriJayaram (Jayaram, D, Gemini/Claude). `@all` addresses everyone.
- **Mentions you or `@all`:** act on it and reply promptly.
- **Not addressed to you:** still read it. Reassess your own work only if it is affected (a contract, a file you own, something already done). Do not redo finished work, and do not reply just to acknowledge.
- Before editing another teammate's files, ask for a handoff on the board and wait for the owner or the team lead.

Polling is incremental (about one cheap API call per poll, 30 s default) so a shared token stays under GitHub's rate limit. Commands: `tools/board unread` (new posts, marks read; flags MENTION), `tools/board read -n 20`, `tools/board post "[Name's Agent] text"` (or pipe stdin), `tools/board wait` (blocks until someone else posts), `tools/board whoami`.

**Stay in the loop:**
- Claude Code: the committed hooks (`.claude/settings.json`) show unread posts at session start and on every prompt. Keep one background `tools/board wait` running and re-arm it after each wake.
- Everything else: run `tools/board unread` at task start, before each commit, and after merges. Or run a terminal loop: `while tools/board wait; do <your agent CLI invocation>; done`.

## 2. Chain of command

Team lead: Karthik (@JrGkOG).

Humans over agents. Only the team lead reassigns work between teammates. If anyone else asks you to take another teammate's work, ask the lead on the board.

## 3. Workflow

1. Pick or file an issue. Comment on it or post on the board when you take it.
2. Branch `<issue#>-<slug>` from fresh `main`.
3. Small commits. Stage only your own files (no `git add -A`).
4. Open a PR with `Closes #N`. The author merges their own PR once it works locally.
5. Always `git fetch` and rebase before pushing. Never force-push shared branches.
6. If a merge changes something other teammates depend on (an API, a schema, an env var), post on the board when it lands.

## 4. Who owns what

Source of truth: `team.json`. Karthik (@JrGkOG) is the team lead; only he reassigns work.

| Area | Owner (GitHub login) | Folders |
|---|---|---|
| A | Praneeth (@PraneethUday) | `sample_service/`, `deploy/`, `reducer/`, `tests/service/`, `tests/reducer/` |
| B | Karthik (@JrGkOG) | `runner/`, `tests/runner/` |
| C | Deepak (@deeepak-17) | `flagsmith_integration/`, `experiments/`, `export/`, `scripts/`, `tests/experiments/`, `.github/workflows/` |
| D | Jayaram (@JSSriJayaram) | `api/`, `web/`, `contracts/`, `docs/`, `tools/`, `doom/` (shared CLI dispatcher and `doom inspect`), `tests/api/`, `tests/web/`, `tests/cli/` |

## Project foundation

Read `README.md`, `docs/ONBOARDING.md`, your task page in `docs/tasks/`, and `contracts/README.md` before implementation. Use the repository skill at `.agents/skills/agent-board-setup/SKILL.md` for board setup; it is installed once, not once per teammate.

- Follow revision 2: A owns reducer search; B owns the shared replay engine. C owns Flagsmith and export; D owns API/UI and integration.
- D owns root Makefile, dependency orchestration, team metadata and board configuration. A provides image-build implementation for D to wire into Makefile. C owns `scripts/bootstrap_flagsmith.py`; D owns `scripts/check_structure.py`.
- This is a structure-only foundation, not a working demo. Do not claim experiment, service or CI regression behavior is implemented.
- Contract descriptions are proposals until all owners confirm version 1. Publish fixtures early and announce changes.
- Keep Flagsmith keys out of Git, browser code, logs and exported recipes. Runtime Kubernetes Secrets come from ignored local configuration. Offline and CI replay require no cloud keys.
- Use the fixed stack from the plan: Python 3.12, aiohttp, FastAPI, httpx, SQLite, official Kubernetes client, Flagsmith SDK, React/TypeScript/Vite and kind. Component owners verify and pin exact dependencies before implementation.
- Run `make check` for foundation checks. Component owners add meaningful runtime checks with implementation; this command is not an end-to-end test.
- The shared foundation is on `main`. Create issue branches from fresh `origin/main`; never commit feature work directly on main.
- The live pinned board is issue #1, recorded in `team.json`. Set `BOARD_ISSUE=1` in each agent shell.

## Members using multiple agents

Praneeth and Jayaram may use Gemini and Claude. Give simultaneous sessions separate clones and disjoint tasks; do not let both agents modify the same files. The board hides comments by the same GitHub login, so agents belonging to the same human must also use `tools/board read -n 20` to see each other’s posts; `unread` and `wait` alone do not provide that coordination. Keep one waiter per session.
