.PHONY: help check board-read setup test api web demo-offline demo demo-down
PYTHON ?= python3
VENV ?= .venv
PY := $(VENV)/bin/python
CLUSTER ?= dr-doom
IMAGE_TAR ?=

help:
	@echo "check         Validate the shared foundation (not runtime behavior)"
	@echo "board-read    Read the configured GitHub board (gh login required)"
	@echo "setup         Create $(VENV) (Python 3.12 via uv) and install pinned deps + web deps"
	@echo "test          Run every Python suite and the web tests"
	@echo "api           Serve the read-only API on :8000"
	@echo "web           Serve the UI on :5173 (proxies /api to :8000)"
	@echo "demo-offline  kind cluster + sample image + offline rollout smoke; no Flagsmith key needed"
	@echo "              IMAGE_TAR=path/to/sample-image.tar.gz loads the CI artifact instead of building"
	@echo "demo          Live route: needs .env with the Flagsmith server key and C's bootstrap"
	@echo "demo-down     Remove the demo kind cluster"

check:
	$(PYTHON) scripts/check_structure.py
	bash -n tools/board
	bash -n .claude/hooks/board-session-start.sh
	bash -n .claude/hooks/board-prompt.sh

board-read:
	@test -n "$$BOARD_ISSUE" || (echo "Set BOARD_ISSUE to the actual pinned issue number"; exit 1)
	tools/board read -n 5

setup:
	uv venv -q -p 3.12 --managed-python $(VENV)
	uv pip install -q -p $(VENV) $(addprefix -r ,$(wildcard */requirements.txt))
	uv pip install -q -p $(VENV) -e .
	cd web && npm ci --no-audit --no-fund

test:
	$(PY) -m pytest -q tests
	cd web && npm test --silent

DEMO_RUNS := artifacts/demo/runs

api:
	@if [ -z "$$DR_DOOM_RUNS_DIR" ] && ls $(DEMO_RUNS)/run-record-*.json >/dev/null 2>&1; then \
	  echo "Serving runs from $(DEMO_RUNS) (from make demo-offline)"; export DR_DOOM_RUNS_DIR=$(DEMO_RUNS); fi; \
	$(VENV)/bin/uvicorn api.dr_doom_api.app:app --port 8000

web:
	cd web && npm run dev

demo-offline:
	@for b in docker kind kubectl; do command -v $$b >/dev/null || { echo "missing $$b (run deploy/check_prereqs.sh)"; exit 1; }; done
	@docker info >/dev/null 2>&1 || { echo "Docker daemon not running"; exit 1; }
	kind get clusters | grep -qx $(CLUSTER) || kind create cluster --name $(CLUSTER) --config deploy/kind-config.yaml --wait 120s
	@if [ -n "$(IMAGE_TAR)" ]; then \
	  (cd "$$(dirname "$(IMAGE_TAR)")" && shasum -a 256 -c sample-image.sha256) && \
	  gunzip -c "$(IMAGE_TAR)" | docker load && kind load docker-image dr-doom-sample:local --name $(CLUSTER); \
	else KIND_CLUSTER_NAME=$(CLUSTER) bash deploy/build_image.sh; fi
	mkdir -p artifacts/demo
	KIND_CLUSTER_NAME=$(CLUSTER) $(PY) -m runner.ci.kind_smoke --lanes 1 | tee artifacts/demo/kind-smoke.json
	@rm -rf artifacts/demo/rehearse && mkdir -p $(DEMO_RUNS)
	$(PY) -m doom rehearse --context kind-$(CLUSTER) --profile short_api --seed 1 \
	  --image dr-doom-sample:local --out artifacts/demo/rehearse; \
	  rc=$$?; cp artifacts/demo/rehearse/run-record-*.json $(DEMO_RUNS)/ 2>/dev/null; \
	  [ $$rc -le 2 ] || exit $$rc
	@echo "Offline rollout done (SIMULATED TRAFFIC, no Flagsmith). Evidence: artifacts/demo/kind-smoke.json, $(DEMO_RUNS)/"
	@echo "Next: 'make api' (serves $(DEMO_RUNS)) and 'make web' in two terminals, then open http://localhost:5173"

demo:
	@grep -q "^FLAGSMITH_MANAGEMENT_API_KEY=." .env 2>/dev/null || { echo "Live route needs .env with FLAGSMITH_MANAGEMENT_API_KEY (never commit it); bootstrap adds FLAGSMITH_ENVIRONMENT_KEY"; exit 1; }
	@test -f scripts/bootstrap_flagsmith.py || { echo "Live route waits on C's scripts/bootstrap_flagsmith.py"; exit 1; }
	$(PY) scripts/bootstrap_flagsmith.py
	$(MAKE) demo-offline

demo-down:
	kind delete cluster --name $(CLUSTER)
