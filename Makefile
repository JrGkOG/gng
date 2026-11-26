.PHONY: help check board-read
PYTHON ?= python3
help:
	@echo "check       Validate the shared foundation (not runtime behavior)"
	@echo "board-read  Read the configured GitHub board (gh login required)"
check:
	$(PYTHON) scripts/check_structure.py
	bash -n tools/board
	bash -n .claude/hooks/board-session-start.sh
	bash -n .claude/hooks/board-prompt.sh
board-read:
	@test -n "$$BOARD_ISSUE" || (echo "Set BOARD_ISSUE to the actual pinned issue number"; exit 1)
	tools/board read -n 5
