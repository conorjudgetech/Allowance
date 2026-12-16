.PHONY: help setup test test-rules test-api test-web test-pi test-infra dev dev-api

help:
	@echo "make setup    install every part's dependencies (uv, npm)"
	@echo "make test     every part's lint and tests"
	@echo "make dev      the web app on its mock API at http://localhost:5173 (no database needed)"
	@echo "make dev-api  the API at http://localhost:8000 with DEVELOPMENT=true and the fake provisioner (needs a migrated database)"

setup:
	cd rules && uv sync --locked
	cd api && uv sync --locked
	cd pi && uv sync
	cd web && npm ci

test: test-rules test-api test-web test-pi test-infra

test-rules:
	cd rules && uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest --cov

test-api:
	cd api && uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest

test-web:
	cd web && npm run check

test-pi:
	cd pi && uv run ruff check && uv run ruff format --check && uv run pytest -q

test-infra:
	cd infra && scripts/check-allowlist.sh
	@if command -v terraform >/dev/null 2>&1; then cd infra && terraform fmt -check -recursive -diff; \
	else echo "terraform is not installed: fmt skipped here (infra.yml runs it)"; fi

dev:
	cd web && npm run dev:mock

dev-api:
	cd api && DEVELOPMENT=true PROVISIONER=fake uv run uvicorn app.main:create_app --factory --reload --port 8000
