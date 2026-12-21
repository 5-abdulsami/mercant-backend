# mercant-backend

**Mercant — Run Your Retail.** API, background worker and Lambda functions for the Mercant
multi-tenant retail management platform (POS, products, inventory, sales, reports).

- FastAPI modular monolith · PostgreSQL 17 with Row-Level Security · SQLAlchemy 2.1 · Alembic
- Async jobs on SQS → ECS worker · domain events on EventBridge → Lambda · nightly rollups
- Python 3.12 managed with [uv](https://docs.astral.sh/uv/)

## Quick start (local)

Prerequisites: Docker, uv.

```bash
# 1. Dependencies: PostgreSQL + Moto (local S3/SQS/EventBridge/SES)
docker compose up -d postgres moto
cp .env.example .env
uv sync
uv run python -m scripts.local_aws_init       # bucket, queue + DLQ, event bus (emulator only)

# 2. Schema + demo data
uv run alembic upgrade head
uv run python -m app.cli seed-demo            # "Demo Electronics": products, stock, sales
uv run python -m app.cli create-platform-admin --email admin@example.com
uv run python -m app.cli rollup --days 30

# 3. Run
uv run uvicorn app.main:app --reload --port 8000      # API docs: http://localhost:8000/api/docs
uv run python -m workers.import_export_worker.main     # job worker (separate terminal)
```

Or run everything in containers: `docker compose up -d --build` (API on :8000), then seed with
`docker compose exec api python -m app.cli seed-demo`.

Demo logins (mock identity provider, local only): `owner@example.com`, `cashier@example.com`,
`admin@example.com` — get a token via `POST /api/v1/dev/token {"email": "..."}` or use the frontend.

## Checks

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy app workers lambdas scripts
uv run pytest            # unit + integration against real PostgreSQL (mercant_test)
```

## Layout

| Path | What |
|---|---|
| `app/api/v1` | thin REST handlers under `/api/v1` (OpenAPI at `/api/openapi.json`) |
| `app/domains/*` | tenants, users, entitlements, subscriptions, catalog, inventory, sales, imports_exports, notifications, reports, platform_admin, audit |
| `app/core` | config, DB + tenant context, errors, logging, money, idempotency, AWS adapters, security |
| `workers/import_export_worker` | SQS consumer (ECS task) |
| `lambdas/*` | image_resize, notifications, nightly_rollup, scheduled_cleanup |
| `migrations/` | Alembic migrations (schema, RLS policies, grants, seed plans) |
| `docs/` | steering rules, ADRs, architecture, data model, async processing |

## Contract with infrastructure

This repository never creates AWS resources. [`mercant-infra`](../mercant-infra) provisions them
and publishes names to SSM `/mercant/{env}/...`; CI builds the image and Lambda zips, pushes them
via GitHub OIDC and deploys. See [docs/steering/operations.md](docs/steering/operations.md).

## Documentation

[Steering](docs/steering/) · [ADRs](docs/adr/) · [Architecture](docs/architecture.md) ·
[Data model](docs/data-model.md) · [Async processing](docs/async-processing.md) ·
[Master spec](docs/master-spec.md)
