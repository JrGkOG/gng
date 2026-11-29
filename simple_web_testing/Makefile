.PHONY: help setup simpleUI dev dev-control build test api

PORT ?= 5174
DEV_API_PORT ?= 8001
API_URL ?= http://127.0.0.1:8000
DEV_API_URL ?= http://127.0.0.1:$(DEV_API_PORT)
ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
VENV ?= $(ROOT_DIR)/.venv
DEMO_RUNS := $(ROOT_DIR)/artifacts/demo/runs

help:
	@echo "Dr Doom — Simple Web Testing UI (Obsidian Telemetry, development/testing use)"
	@echo ""
	@echo "  make -C simple_web_testing setup        Install npm dependencies"
	@echo "  make -C simple_web_testing simpleUI     Start the Obsidian Telemetry UI on :$(PORT) + live feature-switch sandbox on :$(DEV_API_PORT)"
	@echo "  make -C simple_web_testing dev          Alias for simpleUI"
	@echo "  make -C simple_web_testing dev-control  Start only the local feature-switch sandbox bridge on :$(DEV_API_PORT)"
	@echo "  make -C simple_web_testing test         Run Vitest UI tests and Python dev-sandbox tests"
	@echo "  make -C simple_web_testing build        Type-check (tsc) and build production bundle"
	@echo "  make -C simple_web_testing api          Start the shared FastAPI backend on :8000"

setup:
	@if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi

dev-control:
	cd $(ROOT_DIR) && $(VENV)/bin/uvicorn simple_web_testing.dev_server:app --host 127.0.0.1 --port $(DEV_API_PORT)

simpleUI:
	@if [ ! -d node_modules ]; then $(MAKE) setup; fi
	@if [ -x "$(VENV)/bin/uvicorn" ]; then \
	  echo "Starting local feature-switch sandbox on $(DEV_API_URL) and UI on http://localhost:$(PORT)"; \
	  (cd $(ROOT_DIR) && $(VENV)/bin/uvicorn simple_web_testing.dev_server:app --host 127.0.0.1 --port $(DEV_API_PORT) --log-level warning) & \
	  DEV_PID=$$!; \
	  trap 'kill $$DEV_PID 2>/dev/null || true' EXIT INT TERM; \
	  DR_DOOM_API=$(API_URL) DR_DOOM_DEV_API=$(DEV_API_URL) npm run dev -- --port $(PORT); \
	else \
	  echo "Note: $(VENV)/bin/uvicorn not found; starting UI in preview mode without live switch bridge."; \
	  DR_DOOM_API=$(API_URL) DR_DOOM_DEV_API=$(DEV_API_URL) npm run dev -- --port $(PORT); \
	fi

dev: simpleUI

test:
	npm test
	@if [ -x "$(VENV)/bin/python" ]; then cd $(ROOT_DIR) && $(VENV)/bin/python -m pytest -q simple_web_testing/test_dev_server.py; fi

build:
	npm run build

api:
	@if [ -z "$$DR_DOOM_RUNS_DIR" ] && ls $(DEMO_RUNS)/run-record-*.json >/dev/null 2>&1; then \
	  echo "Serving runs from $(DEMO_RUNS)"; export DR_DOOM_RUNS_DIR=$(DEMO_RUNS); fi; \
	cd $(ROOT_DIR) && $(VENV)/bin/uvicorn api.dr_doom_api.app:app --port 8000
