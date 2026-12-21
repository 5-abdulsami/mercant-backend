# AGENTS.md — mercant-backend (portable agent entry point; same rules as CLAUDE.md)

**Mercant — Run Your Retail.** FastAPI modular monolith, worker and Lambdas.

## Read before any change
1. `docs/steering/product.md`, `tech.md`, `structure.md`, `coding-standards.md`, `security.md`,
   `testing.md`, `operations.md` — the day-to-day rules (Approved / Provisional / Deferred).
2. `docs/master-spec.md` — full project context. `docs/adr/` — decisions; never silently change an Approved one.

## Non-negotiables
- Tenant from the server-side `Actor` only; filter every query by `tenant_id`; keep RLS policies for new tables.
- Money = integer minor units. No floats. Sale rules live in `app/domains/sales/calculations.py`.
- Business rules in `app/domains/*/services.py`; route handlers stay thin.
- Side effects after commit only (`record_event`, `enqueue_after_commit`); consumers idempotent.
- Never create AWS infrastructure from this repo; never run commands that create billable AWS resources.
- No secrets in code, logs or docs.

## Commands
```bash
docker compose up -d postgres moto && uv run python -m scripts.local_aws_init
uv run alembic upgrade head && make seed
make api / make worker          # or: docker compose up -d --build
make check                      # ruff + mypy + pytest (real Postgres)
```
Before finishing a task: `make check` passes; new tenant endpoints have isolation + permission tests.
