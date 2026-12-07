# claudecode-telegram Makefile
#
# Deterministic test commands — no manual env vars needed.
# Token loaded from ~/.config/claudecode-telegram/test.env
# TEST_CHAT_ID is NEVER set (defaults to fake 123456789 in test.sh).

SHELL := /bin/bash
TEST_ENV := $(HOME)/.config/claudecode-telegram/test.env
PROD_ENV := $(HOME)/.config/claudecode-telegram/prod.env
NODE ?= prod
TRIASSIC4_HOST := dedicated-ubuntu-triassic-4
TRIASSIC4_USER := bridge-test
TRIASSIC4_PYTHON := python3.12

# Load token from test.env (extract TELEGRAM_BOT_TOKEN only, never ADMIN_CHAT_ID)
TOKEN = $(shell grep '^TELEGRAM_BOT_TOKEN=' $(TEST_ENV) 2>/dev/null | cut -d= -f2)

.PHONY: test test-fast test-full test-remote test-pytest lint check cd help \
        start stop restart status health logs deploy dev \
        mesh-status mesh-health mesh-logs mesh-verify mesh-verify-live mesh-restart mesh-deploy

help: ## Show available targets
	@grep -E '^[a-z].*:.*## ' $(MAKEFILE_LIST) | sort | awk -F ':.*## ' '{printf "  %-20s %s\n", $$1, $$2}'

test: ## Run default mode tests (unit + integration, ~2-3 min)
	@test -n "$(TOKEN)" || { echo "ERROR: No token in $(TEST_ENV)"; exit 1; }
	TEST_BOT_TOKEN="$(TOKEN)" ./test.sh

test-fast: ## Run FAST mode tests (unit + CLI only, ~15s)
	@test -n "$(TOKEN)" || { echo "ERROR: No token in $(TEST_ENV)"; exit 1; }
	FAST=1 TEST_BOT_TOKEN="$(TOKEN)" ./test.sh

test-full: ## Run FULL mode tests (unit + integration + tunnel, ~5 min)
	@test -n "$(TOKEN)" || { echo "ERROR: No token in $(TEST_ENV)"; exit 1; }
	FULL=1 TEST_BOT_TOKEN="$(TOKEN)" ./test.sh

test-pytest: ## Run pytest only (no bash e2e)
	python3 -m pytest tests/ -q --tb=short

test-remote: ## Run FAST tests on triassic-4 via beast host (cross-platform validation)
	@test -n "$(TOKEN)" || { echo "ERROR: No token in $(TEST_ENV)"; exit 1; }
	rsync -az --exclude='.git' --exclude='__pycache__' --exclude='node_modules' \
		--exclude='.pytest_cache' --exclude='.venv' \
		. $(TRIASSIC4_HOST):/data/beast/home-store/$(TRIASSIC4_USER)/claudecode-telegram/
	ssh $(TRIASSIC4_HOST) "chown -R $(TRIASSIC4_USER):agents /data/beast/home-store/$(TRIASSIC4_USER)/claudecode-telegram/ && \
		chmod +x /data/beast/home-store/$(TRIASSIC4_USER)/claudecode-telegram/test.sh \
		         /data/beast/home-store/$(TRIASSIC4_USER)/claudecode-telegram/bridge.sh \
		         /data/beast/home-store/$(TRIASSIC4_USER)/claudecode-telegram/claudecode.sh"
	ssh $(TRIASSIC4_HOST) "beast host exec $(TRIASSIC4_USER) -- bash -c '\
		export PATH=/opt/beast/shared/bin:\$$PATH && \
		cd ~/claudecode-telegram && \
		PYTHON=$(TRIASSIC4_PYTHON) FAST=1 TEST_BOT_TOKEN=\"$(TOKEN)\" ./test.sh'"

test-remote-pytest: ## Run pytest only on triassic-4
	ssh $(TRIASSIC4_HOST) "beast host exec $(TRIASSIC4_USER) -- bash -c '\
		cd ~/claudecode-telegram && \
		/opt/beast/shared/bin/$(TRIASSIC4_PYTHON) -m pytest tests/ -q --tb=short'"

check: ## Pre-commit lint: Python lint + test.sh hygiene (run before every commit)
	@echo "── Python lint (ruff) ──"
	@ruff check bridge.py claudecode.py telegram.py shared.py || { echo "❌ ruff failed"; exit 1; }
	@echo "── Python format (black --check) ──"
	@black --check --line-length 120 bridge.py claudecode.py telegram.py shared.py 2>&1 || { echo "❌ black failed"; exit 1; }
	@echo "── test.sh hygiene ──"
	@# Catch hardcoded python3 -c commands (must use "$$PYTHON" -c for cross-platform)
	@# Only match actual command invocations, not string literals in test assertions
	@if grep -En '^\s*python3 -c|[`$$\(]python3 -c' test.sh | grep -v '^\s*#' | head -5 | grep -q .; then \
		echo "❌ test.sh: found hardcoded 'python3 -c' — use \"\$$PYTHON\" -c"; \
		grep -En '^\s*python3 -c|[`$$\(]python3 -c' test.sh | grep -v '^\s*#' | head -3; exit 1; fi
	@# Catch deleted module imports
	@if grep -q 'from connectors import' test.sh 2>/dev/null; then \
		echo "❌ test.sh: 'from connectors import' — connectors.py was deleted, use 'from bridge import'"; \
		grep -n 'from connectors import' test.sh | head -3; exit 1; fi
	@# Catch real chat ID in test commands (check test.sh only — Makefile self-references are fine)
	@if grep -qE 'TEST_CHAT_ID.*(ADMIN_CHAT_ID|121604706)' test.sh 2>/dev/null; then \
		echo "❌ Real chat ID in test config — TEST_CHAT_ID must never use ADMIN_CHAT_ID"; \
		grep -nE 'TEST_CHAT_ID.*(ADMIN_CHAT_ID|121604706)' test.sh | head -3; exit 1; fi
	@echo "✓ All checks passed"

cd: ## Full CD pipeline: lint → local FAST → triassic-4 cross-platform
	@echo "═══ Stage 1/3: Lint + hygiene ═══"
	@$(MAKE) check
	@echo ""
	@echo "═══ Stage 2/3: Local FAST tests ═══"
	@$(MAKE) test-fast
	@echo ""
	@echo "═══ Stage 3/3: triassic-4 cross-platform (beast host) ═══"
	@$(MAKE) test-remote
	@echo ""
	@echo "✅ CD pipeline passed — all stages green"

lint: ## Run mypy type checking
	python3 -m mypy bridge.py claudecode.py telegram.py shared.py --ignore-missing-imports

# ── Bridge Lifecycle ──────────────────────────────────────────────────

start: ## Start bridge (NODE=prod by default)
	@test -f "$(PROD_ENV)" || { echo "ERROR: No $(PROD_ENV)"; exit 1; }
	@source "$(PROD_ENV)" && TELEGRAM_BOT_TOKEN="$$TELEGRAM_BOT_TOKEN" \
		./bridge.sh --node $(NODE) run &
	@sleep 15
	@$(MAKE) status NODE=$(NODE)

stop: ## Stop bridge
	./bridge.sh --node $(NODE) stop
	@sleep 2
	@./bridge.sh --node $(NODE) status | head -3

restart: ## Restart bridge (stop + start, the ONLY correct way)
	@echo "═══ Stopping $(NODE) ═══"
	@$(MAKE) stop NODE=$(NODE) || true
	@sleep 3
	@echo "═══ Starting $(NODE) ═══"
	@$(MAKE) start NODE=$(NODE)

status: ## Show bridge status
	./bridge.sh --node $(NODE) status | head -15

health: ## Show bridge health (requires running bridge)
	@curl -sf --max-time 5 http://127.0.0.1:8271/health | python3 -c "import sys,json;d=json.load(sys.stdin);s=d.get('signals',{});print('uptime:',d.get('uptime_seconds','?'),'s');print('active:',d.get('state',{}).get('active','none'));print('watchdog:',s.get('watchdog',{}).get('ok','?'));print('poll:',s.get('poll',{}).get('ok','?'));print('dispatch:',s.get('dispatch',{}).get('last_ok_ago_s','none'),'s ago')" || echo "ERROR: bridge not responding on :8271"

logs: ## Tail bridge log (Ctrl-C to stop)
	@PID=$$(cat $$HOME/.claude/telegram/nodes/$(NODE)/pid 2>/dev/null); \
	if [ -n "$$PID" ] && [ -d /proc/$$PID ]; then \
		LOGFILE=$$(readlink /proc/$$PID/fd/1 2>/dev/null); \
		if [ -n "$$LOGFILE" ] && [ -f "$$LOGFILE" ]; then \
			tail -f "$$LOGFILE"; \
		else \
			echo "Bridge PID $$PID running but stdout not a file — check bridge.sh run output"; \
		fi \
	else \
		echo "No running bridge for node $(NODE)"; \
	fi

# ── Deploy ────────────────────────────────────────────────────────────

deploy: ## Deploy code change: test → restart → verify (safe workflow)
	@echo "═══ Step 1/4: Lint ═══"
	@$(MAKE) check
	@echo ""
	@echo "═══ Step 2/4: Fast tests ═══"
	@$(MAKE) test-fast
	@echo ""
	@echo "═══ Step 3/4: Restart bridge ═══"
	@$(MAKE) restart NODE=$(NODE)
	@echo ""
	@echo "═══ Step 4/4: Health check ═══"
	@sleep 5
	@$(MAKE) health
	@echo ""
	@echo "✅ Deploy complete — bridge $(NODE) running with latest code"

dev: ## Dev loop: lint + fast tests (no restart)
	@$(MAKE) check
	@echo ""
	@$(MAKE) test-fast

# ── Mesh Daemon ──────────────────────────────────────────────────────

MESH_ENV := $(HOME)/.config/claudecode-telegram/mesh.env
MESH_BIN := $(HOME)/bin/beast-mesh
MESH_SRC := $(HOME)/claudecode-telegram/.local/beast

mesh-status: ## Show mesh daemon status + worker count
	@source "$(MESH_ENV)" && export MESH_SECRET && \
		$(MESH_BIN) mesh daemon status && echo "" && \
		$(MESH_BIN) mesh status 2>&1 | head -15

mesh-health: ## Show mesh daemon health (HTTP API)
	@source "$(MESH_ENV)" && \
		curl -sf -H "X-Mesh-Secret: $$MESH_SECRET" http://127.0.0.1:10051/health | \
		python3 -I -c "import sys,json; d=json.load(sys.stdin); \
		print(f'status: {d[\"status\"]}'); \
		print(f'local:  {d[\"local_workers\"]} workers'); \
		print(f'peers:  {d[\"peer_workers\"]} workers'); \
		print(f'queue:  {d[\"queue_depth\"]}'); \
		print(f'uptime: {d[\"uptime\"]}s')" \
		|| echo "ERROR: mesh HTTP API not responding on :10051"

mesh-logs: ## Tail mesh daemon logs
	@source "$(MESH_ENV)" && export MESH_SECRET && $(MESH_BIN) mesh daemon logs 2>&1 | tail -30

mesh-verify: ## Run offline mesh e2e verification (18 tests)
	@source "$(MESH_ENV)" && export MESH_SECRET && bash tests/verify_mesh_e2e.sh

mesh-verify-live: ## Run LIVE mesh e2e verification — sends to Telegram (13 tests)
	@bash tests/verify_mesh_e2e_live.sh

mesh-restart: ## Restart mesh daemon with current binary
	@source "$(MESH_ENV)" && export MESH_SECRET && \
		$(MESH_BIN) mesh daemon stop && sleep 2 && \
		export MESH_INBOUND=1 TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID && \
		$(MESH_BIN) mesh daemon start && sleep 3 && \
		$(MESH_BIN) mesh daemon status

mesh-build: ## Build mesh binary from riku/mesh-grpc
	@cd $(MESH_SRC) && TAGS=mesh make build && \
		echo "Built $$(ls -lh beast | awk '{print $$5}') binary"

mesh-deploy: ## Build → install → restart → verify mesh daemon
	@echo "═══ Step 1/4: Build ═══"
	@$(MAKE) mesh-build
	@echo ""
	@echo "═══ Step 2/4: Stop daemon ═══"
	@source "$(MESH_ENV)" && export MESH_SECRET && $(MESH_BIN) mesh daemon stop || true
	@sleep 2
	@echo ""
	@echo "═══ Step 3/4: Install + start ═══"
	@cp $(MESH_SRC)/beast $(MESH_BIN)
	@source "$(MESH_ENV)" && export MESH_SECRET MESH_INBOUND=1 TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID && \
		$(MESH_BIN) mesh daemon start
	@sleep 3
	@echo ""
	@echo "═══ Step 4/4: Verify ═══"
	@$(MAKE) mesh-verify
	@echo ""
	@echo "✅ Mesh deploy complete"
