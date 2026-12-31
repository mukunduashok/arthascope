# ArthaScope tasks: `make help` lists them. CI, the release workflow and the docs call these targets, so a command
# is written down here once. Needs Docker (Compose v2), uv and Node 22+ (see docs/development.md).

.DEFAULT_GOAL := help
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

BACKEND := uv --directory backend
FRONTEND := npm --prefix frontend
# docker-compose.yml needs these set to be read; the values are never used.
COMPOSE_ENV := POSTGRES_PASSWORD=x ARTHASCOPE_APP_DB_PASSWORD=x ARTHASCOPE_ENCRYPTION_KEY=x
# A file that runs on its own names published images only: no build, no host mounts.
NOT_STANDALONE := ^\s+build:|\./tools|\./backend

.PHONY: help setup setup-backend setup-frontend key \
	dev dev-db dev-frontend stop logs ps migrate \
	format format-backend format-frontend lint lint-backend lint-frontend \
	test test-backend test-frontend test-db api-types api-types-check \
	build build-frontend build-tools compose-check audit audit-backend audit-frontend check \
	release-compose release backup restore-drive clean

help: ## Show this list
	@awk 'BEGIN {FS = ":.*## "} /^##@/ {printf "\n%s\n", substr($$0, 5)} \
		/^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

##@ Setup

setup: setup-backend setup-frontend ## Install the backend and frontend dependencies

setup-backend: ## Install the backend dependencies from the lock file
	$(BACKEND) sync --frozen

setup-frontend: ## Install the frontend dependencies from the lock file
	$(FRONTEND) ci --no-audit --no-fund

key: ## Print a new ARTHASCOPE_ENCRYPTION_KEY for .env
	@$(BACKEND) run python -c "from app.core.crypto import generate_key; print(generate_key())"

##@ Run (development)

dev: ## Build and start the whole stack from the source (http://localhost:8000)
	docker compose up -d --build

dev-db: ## Start only PostgreSQL (127.0.0.1:5432), for running the backend or tests from the host
	docker compose up -d --wait db

dev-frontend: ## Run the dashboard with hot reload (http://localhost:5173, proxies /api to :8000)
	$(FRONTEND) run dev

stop: ## Stop the stack (the data stays in its volumes)
	docker compose down

logs: ## Follow the logs of all services
	docker compose logs -f --tail=100

ps: ## Show the services and their health
	docker compose ps

migrate: ## Apply database migrations to the running stack's database
	docker compose run --rm migrate

##@ Code quality

format: format-backend format-frontend ## Fix formatting and lint findings that can be fixed automatically

format-backend: ## ruff: fix and format
	$(BACKEND) run ruff check --fix .
	$(BACKEND) run ruff format .

format-frontend: ## biome: fix and format
	$(FRONTEND) run format

lint: lint-backend lint-frontend ## Check formatting, lint and types (changes nothing)

lint-backend: ## ruff check, ruff format --check, mypy
	$(BACKEND) run ruff check .
	$(BACKEND) run ruff format --check .
	$(BACKEND) run mypy app tests

lint-frontend: ## biome check and tsc
	$(FRONTEND) run check

##@ Tests

test: test-backend test-frontend ## Run all tests

# Without ARTHASCOPE_TEST_DATABASE_URL (CI sets it) the URL is built from POSTGRES_PASSWORD in .env and the test
# database is created in the compose `db` container. Pass pytest arguments with ARGS="tests/test_x.py -k name".
test-backend: $(if $(ARTHASCOPE_TEST_DATABASE_URL),,test-db) ## Run the backend tests against PostgreSQL (ARGS=...)
	@url='$(ARTHASCOPE_TEST_DATABASE_URL)'; \
	if [ -z "$$url" ]; then \
		[ -f .env ] || { echo "No .env: create it (README) or set ARTHASCOPE_TEST_DATABASE_URL" >&2; exit 1; }; \
		pw=$$(grep -E '^POSTGRES_PASSWORD=' .env | cut -d= -f2- | tr -d '"'); \
		url="postgresql+psycopg://arthascope:$$(printf %s "$$pw" | $(BACKEND) run python -c 'import sys, urllib.parse as u; print(u.quote(sys.stdin.read(), safe=""))')@localhost:5432/arthascope_test"; \
	fi; \
	ARTHASCOPE_TEST_DATABASE_URL="$$url" ARTHASCOPE_DATABASE_URL="$$url" $(BACKEND) run pytest -q -rs $(ARGS)

test-frontend: ## Run the frontend tests
	$(FRONTEND) test

test-db: dev-db ## Create the arthascope_test database in the compose db container (once)
	@docker compose exec -T db psql -U arthascope -d arthascope -tAc "SELECT 1 FROM pg_database WHERE datname = 'arthascope_test'" | grep -q 1 \
		|| docker compose exec -T db psql -U arthascope -d arthascope -c "CREATE DATABASE arthascope_test"

##@ API types

api-types: ## Regenerate frontend/src/api/schema.ts from the backend (after changing an API model or response)
	$(FRONTEND) run gen:api

api-types-check: api-types ## Fail if the committed API types are stale
	git diff --exit-code -- frontend/src/api/schema.ts

##@ Build

build: ## Build the app and tools images from the source
	docker compose build

build-frontend: ## Build the dashboard alone (frontend/dist)
	$(FRONTEND) run build

build-tools: ## Build the backup/restore helper image alone
	docker build -t arthascope-tools:dev tools

##@ Verification

compose-check: ## Check docker-compose.yml is valid, with and without the dev override, and runs on its own
	$(COMPOSE_ENV) docker compose config --quiet
	$(COMPOSE_ENV) docker compose -f docker-compose.yml config --quiet
	@if grep -nE '$(NOT_STANDALONE)' docker-compose.yml; then echo "docker-compose.yml must not build or mount repository files" >&2; exit 1; fi

audit: audit-backend audit-frontend ## Scan the locked runtime dependencies for known vulnerabilities

# GHSA-rr9w-vmjp-9cg9 (Pillow ImageMath divide by -1 crash): no patched Pillow exists yet. Pillow is only a
# dependency of pdfplumber and fpdf2, and ImageMath is never used here. Remove the ignore once Pillow > 13.0.0
# is released.
audit-backend: ## pip-audit on the locked backend runtime dependencies
	@file=$$(mktemp); trap 'rm -f "$$file"' EXIT; \
	$(BACKEND) export --frozen --no-dev --no-hashes --no-emit-project -o "$$file" && \
	uvx pip-audit -r "$$file" --disable-pip --no-deps \
		--ignore-vuln GHSA-rr9w-vmjp-9cg9

audit-frontend: ## npm audit on the frontend runtime dependencies
	$(FRONTEND) audit --omit=dev

check: lint test api-types-check compose-check ## Everything CI checks, except the audits (make audit)

##@ Release

# `make release-compose VERSION=1.2.3` writes dist/docker-compose.yml: the repository's compose file with that
# version as the default, which is what a release publishes for people who do not clone the repository.
release-compose: ## Write dist/docker-compose.yml pinned to VERSION=x.y.z
	@[[ "$(VERSION)" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$$ ]] || { echo "usage: make $@ VERSION=x.y.z" >&2; exit 1; }
	mkdir -p dist
	sed 's/ARTHASCOPE_VERSION:-latest/ARTHASCOPE_VERSION:-$(VERSION)/' docker-compose.yml > dist/docker-compose.yml
	@if grep -q 'ARTHASCOPE_VERSION:-latest' dist/docker-compose.yml; then echo "The version was not pinned" >&2; exit 1; fi
	@if grep -nE '$(NOT_STANDALONE)' dist/docker-compose.yml; then echo "The release compose file must not build or mount repository files" >&2; exit 1; fi
	$(COMPOSE_ENV) docker compose -f dist/docker-compose.yml config --quiet

# Pushing the tag starts .github/workflows/release.yml, which publishes the images and the GitHub release.
release: ## Tag VERSION=x.y.z (or x.y.z-rc1) on an up-to-date main and push it, which starts the release workflow
	@[[ "$(VERSION)" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$$ ]] || { echo "usage: make $@ VERSION=x.y.z" >&2; exit 1; }
	@[ "$$(git branch --show-current)" = main ] || { echo "Release from the main branch" >&2; exit 1; }
	@git diff --quiet HEAD || { echo "Commit or stash your changes first" >&2; exit 1; }
	@git fetch -q origin main
	@[ "$$(git rev-parse HEAD)" = "$$(git rev-parse origin/main)" ] || { echo "main differs from origin/main: pull or push first" >&2; exit 1; }
	@if git rev-parse -q --verify "refs/tags/v$(VERSION)" >/dev/null; then echo "v$(VERSION) already exists" >&2; exit 1; fi
	git tag -a "v$(VERSION)" -m "ArthaScope $(VERSION)"
	git push origin "v$(VERSION)"
	@echo "Pushed v$(VERSION). Watch it: gh run watch --exit-status \$$(gh run list --workflow Release --limit 1 --json databaseId -q '.[0].databaseId')"

##@ Backup and restore

backup: ## Encrypted manual backup (PASSPHRASE_FILE=~/.arthascope-backup-passphrase BACKUP_DIR=~/arthascope-backups)
	tools/backup.sh backup "$${PASSPHRASE_FILE:-$$HOME/.arthascope-backup-passphrase}" "$${BACKUP_DIR:-$$HOME/arthascope-backups}"

restore-drive: ## Apply the backup chosen on the first-run screen ("Restore from Google Drive")
	tools/restore-from-drive.sh

##@ Cleanup

clean: ## Remove build output and tool caches (not dependencies, not data)
	rm -rf dist frontend/dist backend/.ruff_cache backend/.mypy_cache backend/.pytest_cache
