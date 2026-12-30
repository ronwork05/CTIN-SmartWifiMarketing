.PHONY: help up down config lint typecheck test invariants pre-commit

COMPOSE ?= docker compose -f infra/docker-compose.yml
PYTHON ?= python
RUFF ?= ruff
MYPY ?= mypy
PYTEST ?= pytest

help: ## Show available CTIN SWM targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

up: ## Build and start the Lab Docker Compose stack in detached mode
	$(COMPOSE) up -d --build

down: ## Stop and remove Lab Docker Compose containers and networks
	$(COMPOSE) down --remove-orphans

config: ## Validate infra/docker-compose.yml configuration
	$(COMPOSE) config -q

lint: ## Run Ruff, Yamllint, ShellCheck, and Markdownlint checks
	$(RUFF) check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
	$(RUFF) format --check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
	yamllint -c .yamllint.yml .
	shellcheck --severity=warning infra/scripts/*.sh infra/freeradius/*.sh infra/host-network/*.sh.template
	markdownlint-cli2 --config .markdownlint.json "*.md" "Planning/00-index.md" "Planning/00-workflow-guide.md" "_ai/live/*.md" ".github/*.md"

typecheck: ## Run strict Mypy typecheck across backend, alembic, scripts, and tests
	$(MYPY) --config-file backend/pyproject.toml backend/src/swm backend/alembic infra/scripts tests

test: ## Run offline unit, contract, and fail-closed integration tests
	$(PYTEST) -c backend/pyproject.toml tests/unit tests/contract tests/integration/test_portal_flow_fail_closed.py tests/integration/test_capability_truth_and_static_checks.py

invariants: ## Run INV-4 redaction and INV-5 zero-vendor-branching checks
	$(PYTHON) infra/scripts/check_zero_vendor_branching.py backend/src/swm --format text
	$(PYTHON) infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --format text

pre-commit: ## Run all pre-commit hooks across repository
	pre-commit run --all-files
