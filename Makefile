# YantraStack. Run "make" to see the targets.
PY := .venv/bin/python
export PATH := $(CURDIR)/.venv/bin:$(PATH)
export YANTRA_HOME ?= $(CURDIR)/.yantra
JOBS ?= 4

.PHONY: help setup build dev studio-dev simulate test test-native test-python test-studio test-starter test-ros lint package firmware firmware-tools studio clean

help: ## Show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-15s %s\n", $$1, $$2}'

setup: ## Create the Python environment and install everything needed to develop
	@command -v uv >/dev/null && { [ -x $(PY) ] || uv venv --python 3.13 .venv; uv pip install --python $(PY) -e '.[api,sim,ai,dev]'; } \
	  || { [ -x $(PY) ] || python3 -m venv .venv; $(PY) -m pip install -e '.[api,sim,ai,dev]'; }
	npm ci --no-audit --no-fund
	$(MAKE) build studio

build: ## Compile the runtime, the C++ SDK and the virtual board firmware
	scripts/build.sh release

studio: ## Build Yantra Studio and the TypeScript SDK
	npm run build --workspaces

dev: ## Start the runtime and open Studio
	$(PY) -m yantrastack.cli.main start
	$(PY) -m yantrastack.cli.main studio

studio-dev: ## Edit Studio with live reload on port 3111 (stop a running service first)
	YANTRA_DEV_ORIGIN=http://127.0.0.1:3111 $(PY) -m yantrastack.cli.main studio --no-browser
	@echo "For the page with live reload, use port 3111 in the link above."
	npm run dev --workspace @yantrastack/studio

simulate: ## Open the simulated six-axis arm in Studio
	$(PY) -m yantrastack.cli.main simulate sim-arm-01

test: ## Run every test that works on this computer
	scripts/test.sh

lint: ## Check style and types
	ruff check .
	mypy sdk/python/yantrastack services/api/yantra_api simulation/mujoco/yantra_sim ai/yantra_ai
	shellcheck $$(git ls-files -co --exclude-standard '*.sh')

package: ## Build a release archive in dist/
	scripts/package.sh

firmware-tools: ## Install PlatformIO into .tools
	scripts/firmware-tools.sh

firmware: ## Compile firmware for every supported board
	scripts/firmware.sh

clean: ## Delete build output (keeps .venv and .yantra)
	rm -rf build dist sdk/typescript/dist apps/studio/out apps/studio/.next
