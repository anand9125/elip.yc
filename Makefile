# One command per job. `make check` is the local gate; hosted CI runs the same checks
# (.github/workflows/ci.yml).
# DB_NAME, API_PORT and WEB_PORT come from the environment, then .env.session,
# then the defaults (elip_dev, 8100, 3100). See scripts/dev-env.sh.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

ENV := source scripts/dev-env.sh
COMPOSE := ./scripts/compose.sh

.PHONY: help infra infra-embeddings infra-embeddings-down infra-down db api worker web \
        seed lint test eval api-client check install dev e2e budget \
        mail jobs job demo demo-reset doctor

help:
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-18s %s\n", $$1, $$2}'

install: ## Install backend and web dependencies
	cd backend && uv sync
	cd web && pnpm install --frozen-lockfile

infra: ## Start Postgres and the local mail inbox (safe when they are already running)
	$(COMPOSE) up -d --wait postgres mailpit

infra-embeddings: ## Also start the TEI embedding server (capped at 5 GB of memory)
	$(COMPOSE) --profile embeddings up -d --wait postgres tei

infra-embeddings-down: ## Stop the TEI embedding server
	$(COMPOSE) --profile embeddings rm -sf tei

infra-down: ## Stop the infrastructure (data is kept)
	$(COMPOSE) --profile embeddings down

db: ## Create this session's database if missing and migrate it
	$(ENV) && cd backend && uv run python -m app.core.db_admin migrate

api: ## Run the API on API_PORT with reload
	$(ENV) && cd backend && uv run uvicorn app.main:app --host 0.0.0.0 --port $$API_PORT --reload

worker: ## Run the queue worker
	$(ENV) && cd backend && uv run python -m app.core.worker

dev: ## Run the API, the worker and the web app together (Ctrl-C stops all three)
	./scripts/dev.sh

e2e: ## Playwright: the whole flow on the fake provider, on the <DB_NAME>_e2e database
	$(ENV) && cd web && pnpm install --frozen-lockfile && pnpm e2e

mail: ## Print and open the local mail inbox (every email sent in development lands there)
	./scripts/mail.sh

jobs: ## List the scheduled jobs and their next run time
	$(ENV) && cd backend && uv run python -m scripts.jobs list

job: ## Run one scheduled job now: make job id=<job> [force=1 for jobs.refresh]
	@test -n "$(id)" || { echo "usage: make job id=<job>   (make jobs lists them)"; exit 2; }
	$(ENV) && cd backend && uv run python -m scripts.jobs run $(id) $(if $(force),--force)

demo: ## Build the demo world (idempotent, no paid calls) and print who to sign in as
	$(ENV) && cd backend && uv run python -m scripts.demo build

demo-reset: ## Remove the demo world only (rows of the demo email domain and demo ids)
	$(ENV) && cd backend && uv run python -m scripts.demo reset

doctor: ## Check the local setup and say what is wrong in plain words
	./scripts/doctor.sh

budget: ## The shared OpenAI spend ledger, by session and purpose (hard budget A18, B31)
	$(ENV) && cd backend && uv run python -m scripts.budget report

web: ## Run the web app on WEB_PORT
	$(ENV) && cd web && pnpm install --frozen-lockfile && pnpm dev --port $$WEB_PORT

seed: ## Load the fixtures and print row counts per table
	$(ENV) && cd backend && uv run python -m scripts.seed

lint: ## ruff check, ruff format --check, mypy, eslint, tsc
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy
	cd web && pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck

test: ## Backend pytest and the web unit tests
	$(ENV) && cd backend && uv run pytest
	cd web && pnpm install --frozen-lockfile && pnpm test

eval: ## Run an eval suite: make eval suite=<name|all> [version=v1] [args="--fake --limit 5 ..."] (compare: suite=<name> compare=1)
	@test -n "$(suite)" || { echo "usage: make eval suite=<name|all> [args=...] [compare=1]"; $(ENV) && cd backend && uv run python -m app.evals list; exit 2; }
	$(ENV) && cd backend && if [ -n "$(compare)" ]; then uv run python -m app.evals compare --last $(suite); else uv run python -m app.evals run $(suite) $(if $(version),--dataset-version $(version)) $(args); fi

api-client: ## Regenerate the web API client from the running API's OpenAPI document
	$(ENV) && cd web && pnpm install --frozen-lockfile && pnpm api-client

check: lint test ## lint, then test
