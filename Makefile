# hugging-raid: developer commands. `make` lists them.
# AGENTS.md, "Commands", describes the same targets. Change both together.

SHELL := /bin/sh

PYTHON       ?= python3.12
PYTHON_IMAGE ?= python:3.12-slim-trixie
NODE_IMAGE   ?= node:24-alpine
IMAGE        ?= hugging-raid:dev
PYTEST_ARGS  ?=

VENV := .venv
BIN  := $(VENV)/bin

.DEFAULT_GOAL := help
.PHONY: help venv lock test test-backend test-frontend test-integration test-image test-e2e \
	lint lint-backend lint-frontend \
	fmt dev dev-backend dev-frontend openapi client client-check build clean

help: ## List the targets
	@awk 'BEGIN { FS = ":.*##" } /^[a-zA-Z0-9_-]+:.*##/ \
		{ printf "  \033[1m%-18s\033[0m %s\n", $$1, $$2 }' $(firstword $(MAKEFILE_LIST))

venv: $(VENV)/.installed ## Create the Python environment with the locked packages

# A stamp file, not bin/python: that one is a symlink whose time is not ours.
$(VENV)/.installed: backend/requirements-dev.txt backend/pyproject.toml
	rm -rf $(VENV)
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --disable-pip-version-check --require-virtual -r backend/requirements-dev.txt
	$(BIN)/pip install --disable-pip-version-check --require-virtual --no-deps --editable backend
	$(BIN)/pip check
	@touch $@

lock: ## Regenerate backend/requirements*.txt inside the Linux Python image
ifdef LOCK_ON_HOST
	PY=$(PYTHON) sh scripts/lock.sh
else
	docker run --rm --user "$(shell id -u):$(shell id -g)" -e HOME=/tmp \
		-v "$(CURDIR):/work" -w /work "$(PYTHON_IMAGE)" sh scripts/lock.sh
endif

openapi: venv ## Export the backend's OpenAPI schema to backend/openapi.json
	$(BIN)/python scripts/export_openapi.py

client: openapi frontend/node_modules ## Export the schema and generate the typed frontend API client
	cd frontend && npm run gen:api

client-check: client ## Fail when the exported schema or generated client is not what is committed
	git diff --exit-code -- backend/openapi.json frontend/src/api/schema.d.ts

test: test-backend test-frontend ## Unit tests: offline and fast, backend and frontend

test-backend: venv ## The backend unit tests
	cd backend && ../$(BIN)/python -m pytest $(PYTEST_ARGS)

test-frontend: frontend/node_modules ## The frontend unit tests (Vitest)
	cd frontend && npm run test

test-integration: venv ## The opt-in test that contacts the Hub: HFRAID_INTEGRATION=1 make test-integration
	@test "$${HFRAID_INTEGRATION:-}" = "1" || { echo "Refusing: set HFRAID_INTEGRATION=1 to run it."; exit 1; }
	cd backend && ../$(BIN)/python -m pytest -m integration $(PYTEST_ARGS)

test-image: build ## Checks against the built image. Needs Docker
	@docker info >/dev/null 2>&1 || { echo "Docker is not running."; exit 1; }
	cd backend && HFRAID_IMAGE="$(IMAGE)" ../$(BIN)/python -m pytest -m image $(PYTEST_ARGS)

test-e2e: venv ## The opt-in end-to-end suite: deploys the image and archives from the Hub
	cd backend && HFRAID_E2E=1 HFRAID_IMAGE="$(IMAGE)" ../$(BIN)/python -m pytest -m e2e $(PYTEST_ARGS)

lint: lint-backend lint-frontend ## Lint, format check and type check: backend and frontend

lint-backend: venv
	cd backend && ../$(BIN)/ruff check . && ../$(BIN)/ruff format --check . && ../$(BIN)/mypy

lint-frontend: frontend/node_modules
	cd frontend && npm run lint && npm run format:check && npm run typecheck

frontend/node_modules: frontend/package.json frontend/package-lock.json
	cd frontend && npm ci

fmt: venv frontend/node_modules ## Apply the formatters and the fixes the linters are sure about
	cd backend && ../$(BIN)/ruff format . && ../$(BIN)/ruff check --fix .
	cd frontend && npm run format && npm run lint:fix

dev: venv frontend/node_modules ## Backend with reload on :8000, and the Vite dev server on :5173
	+@$(MAKE) --no-print-directory -j 2 dev-backend dev-frontend

dev-backend: venv
	cd backend && ../$(BIN)/python -m uvicorn hugging_raid.main:app --reload --port 8000

dev-frontend: frontend/node_modules
	cd frontend && npm run dev

build: ## Production image
	docker build --build-arg PYTHON_IMAGE="$(PYTHON_IMAGE)" --build-arg NODE_IMAGE="$(NODE_IMAGE)" \
		--tag "$(IMAGE)" .

clean: ## Remove the Python environment, the caches and the frontend build
	rm -rf $(VENV) backend/.mypy_cache backend/.pytest_cache backend/.ruff_cache frontend/dist
