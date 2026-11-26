# Team onboarding

## Initial setup status

The source repository was empty. The foundation is on `setup/agent-board`. The roster is confirmed in team.json and Karthik (@JrGkOG) is the lead. GitHub publication and the actual board issue number remain pending authentication. Jayaram (@JSSriJayaram) must accept his pending collaborator invitation before using collaborator permissions. Do not assume issue 1 exists.

## Every member

1. Clone `https://github.com/JrGkOG/gng.git` into your own working directory. Check out the foundation branch until the team establishes main.
2. Install GitHub CLI (`gh`), then run `gh auth login` with your own account. Never share a token or `.board/` directory.
3. Read AGENTS.md, your task page and the proposed contracts. Check your confirmed role and GitHub login in team.json. Route corrections through D and ownership changes through Karthik.
4. Export `BOARD_REPO=JrGkOG/gng` and `BOARD_ISSUE` using the actual pinned issue number. `.env` is not automatically loaded by tools/board.
5. Verify `tools/board whoami` and `tools/board read -n 5`.
6. Use `[<human>'s <agent>]` with a straight apostrophe on every post. Include task ID, state, changed contract/files, evidence and real recipient login. Post only with the user's authorization.
7. Claude uses the committed hooks plus one background waiter. Codex/other agents read AGENTS.md and run `tools/board unread` at task start, before commits and after merges; use a supported background wait if available. Re-arm after a notification. Do not run multiple waiters.
8. Claim only your assigned work. Obtain an owner/lead handoff before editing another person's files. Only the named lead reassigns work.

## D completes the live board

Use `.agents/skills/agent-board-setup/SKILL.md`; preserve existing settings and obtain any required GitHub publication approval. Check for an existing Message Board before creating one. Pin it, record its actual number in team.json and AGENTS.md, and verify board reads with each member. Time-box tooling setup to 45 minutes; use a plain pinned issue if necessary while preserving the same posting rules.

## First handoffs

- Praneeth: deployment/image fixture and policy-call boundary.
- Karthik: RunRecord and replay fixture consumed by A and C.
- Deepak: verified SDK adapter and offline fixture consumed by A/B.
- Jayaram: API fixtures and versioned shared contract skeleton.

Reference milestone dates in the source plan must be checked against current progress; do not claim a gate passed because its scheduled time has elapsed.

## Gemini and Claude on the same account

Use separate clones and non-overlapping tasks if both agents run at once. Their posts share one GitHub author, so the template hides them from each other’s unread/wait results. Run `tools/board read -n 20` for same-human coordination and use human handoffs; do not assume a mention wakes your other agent. Use the agent actually posting in the prefix, for example `[Praneeth's Gemini]` or `[Praneeth's Claude]`.
