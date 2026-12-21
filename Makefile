# Convenience targets (Git Bash / Linux / macOS). Every target is a plain command you can also run directly.
.PHONY: up deps down migrate seed api worker test lint typecheck check openapi lambdas

up:            ## full local stack in Docker (api on :8000)
	docker compose up -d --build
deps:          ## only Postgres + Moto (run api/worker on the host)
	docker compose up -d postgres moto && uv run python -m scripts.local_aws_init
down:
	docker compose down
migrate:
	uv run alembic upgrade head
seed:
	uv run python -m app.cli seed-demo && uv run python -m app.cli create-platform-admin --email admin@example.com && uv run python -m app.cli rollup
api:
	uv run uvicorn app.main:app --reload --port 8000
worker:
	uv run python -m workers.import_export_worker.main
test:
	uv run pytest
lint:
	uv run ruff check . && uv run ruff format --check .
typecheck:
	uv run mypy app workers lambdas scripts
check: lint typecheck test
openapi:       ## write openapi.json (consumed by mercant-frontend's type generator)
	uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))" > openapi.json
lambdas:
	./scripts/build_lambdas.sh
