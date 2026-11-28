.PHONY: help setup simpleUI dev build test api

PORT ?= 5174
API_URL ?= http://127.0.0.1:8000
ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
VENV ?= $(ROOT_DIR)/.venv
DEMO_RUNS := $(ROOT_DIR)/artifacts/demo/runs

help:
	@echo "Dr Doom — Simple Web Testing UI (Neo-Brutalism, development/testing use)"
	@echo ""
	@echo "  make -C simple_web_testing setup      Install npm dependencies"
	@echo "  make -C simple_web_testing simpleUI   Start the Neo-Brutalist testing UI on :$(PORT) (proxies /api & /health -> $(API_URL))"
	@echo "  make -C simple_web_testing dev        Alias for simpleUI"
	@echo "  make -C simple_web_testing test       Run Vitest unit tests"
	@echo "  make -C simple_web_testing build      Type-check (tsc) and build production bundle"
	@echo "  make -C simple_web_testing api        Start the shared FastAPI backend on :8000"

setup:
	@if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi

simpleUI:
	@if [ ! -d node_modules ]; then $(MAKE) setup; fi
	DR_DOOM_API=$(API_URL) npm run dev -- --port $(PORT)

dev: simpleUI

test:
	npm test

build:
	npm run build

api:
	@if [ -z "$$DR_DOOM_RUNS_DIR" ] && ls $(DEMO_RUNS)/run-record-*.json >/dev/null 2>&1; then \
	  echo "Serving runs from $(DEMO_RUNS)"; export DR_DOOM_RUNS_DIR=$(DEMO_RUNS); fi; \
	cd $(ROOT_DIR) && $(VENV)/bin/uvicorn api.dr_doom_api.app:app --port 8000
