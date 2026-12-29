# YantraStack. Run "make" to see the targets.
PY := .venv/bin/python
export PATH := $(CURDIR)/.venv/bin:$(PATH)
export YANTRA_HOME ?= $(CURDIR)/.yantra
JOBS ?= 4

.PHONY: help setup build dev studio-dev simulate test lint package image test-image benchmark load containers firmware firmware-tools studio clean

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
	scripts/test.sh lint

package: ## Build a release in dist/ (for this computer, or TARGET=linux-arm64, linux-x86_64 or macos-arm64)
	scripts/package.sh $(TARGET)

image: ## Build a system image in dist/ (TARGET=rpi, amd64 or arm64)
	scripts/image.sh $(TARGET)

test-image: ## Boot the image from dist/ in virtual machines and try setup, updates, recovery and a power cut
	$(PY) tests/image/boot.py $(TARGET)

benchmark: ## Measure how fast this computer does the usual things (about a minute)
	$(PY) tests/benchmark.py

load: ## See how it answers when many people watch it at once (about a minute)
	$(PY) tests/load.py

containers: ## Build the container image and test it, with monitoring and a hub (needs Docker)
	scripts/test.sh containers

firmware-tools: ## Install PlatformIO into .tools
	scripts/firmware-tools.sh

firmware: ## Compile firmware for every supported board
	scripts/firmware.sh

clean: ## Delete build output (keeps .venv and .yantra)
	rm -rf build dist sdk/typescript/dist apps/studio/out apps/studio/.next
