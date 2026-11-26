"""Validate repository metadata and ownership paths; no runtime claims."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
team = json.loads((root / "team.json").read_text())
assert {m["role"] for m in team["members"]} == set("ABCD")
assert len(team["members"]) == 4
for member in team["members"]:
    assert member["name"]
    for path in member["paths"]:
        assert (root / path).is_dir(), path
json.loads((root / ".claude/settings.json").read_text())
for path in ["AGENTS.md", "CLAUDE.md", ".agents/skills/agent-board-setup/SKILL.md", "contracts/INTERFACES.md"]:
    assert (root / path).is_file(), path
for path in ["tools/board", ".claude/hooks/board-session-start.sh", ".claude/hooks/board-prompt.sh"]:
    assert (root / path).stat().st_mode & 0o111, path
pending = [m["name"] for m in team["members"] if not m["github_login"] or not m["agent"]]
print("Foundation structure and JSON valid. Runtime components are not implemented.")
if pending:
    print("Roster details pending:", ", ".join(pending))
if not team["lead"]:
    print("Team lead pending confirmation.")
if not team["board_issue"]:
    print("Live board issue pending setup.")
