# Structure — mercant-backend

```text
app/
  main.py                 # app factory, middleware, /healthz, /readyz
  api/deps.py             # DB unit of work, auth, authorize(permission, module), paging
  api/v1/*.py             # thin route handlers (parse -> call one service -> return schema)
  core/                   # config, database + tenant context, errors (problem+json), logging,
                          # middleware, pagination, money, idempotency, storage/queue/aws adapters,
                          # security/ (identity adapter, roles & permissions, Actor)
  domains/<domain>/       # models.py, schemas.py, services.py, repositories.py
    tenants users entitlements subscriptions catalog inventory sales
    imports_exports notifications reports platform_admin audit
  events/                 # DomainEvent envelope + publisher (EventBridge / log / memory)
  scheduled.py            # cross-tenant scheduled jobs (rollups, cleanup)
  cli.py                  # create-platform-admin, seed-demo, rollup, cleanup
workers/import_export_worker/   # SQS long-polling worker (ECS task) + message handler
lambdas/<name>/handler.py       # image_resize, notifications, nightly_rollup, scheduled_cleanup
migrations/                     # Alembic (runs as schema owner)
tests/unit, tests/integration   # integration = real Postgres
```

## Dependency direction
`api` → `domains` → `core`. `workers`/`lambdas` → `domains` → `core`. Never the reverse.
- Domains may call another domain's **services/repositories**, never its route handlers.
- Cross-domain views (e.g. product + stock) are composed in the **API layer** (`api/v1/catalog.py`).
- `core` knows nothing about domains (except `app/models.py`, the metadata registry for Alembic).

## Where things belong
| Concern | Location |
|---|---|
| Business rules, validation of state transitions | `domains/*/services.py` |
| Queries (always tenant-filtered) | `domains/*/repositories.py` (or the service for one-off queries) |
| HTTP concerns (status codes, headers, query params) | `api/v1/*` |
| Permission + module checks | `authorize(...)` dependency; fine-grained rules in services |
| Transactions | one per request (`get_db`, committed before the response); `session_scope()` in workers/Lambdas |
| Side effects after commit (events, queue messages) | `record_event()` / `enqueue_after_commit()` |
| AWS SDK calls | adapters in `core/` (`aws_client`) — never in route handlers |

## Adding a feature
1. Model + migration (`uv run alembic revision --autogenerate`), add RLS policy for tenant tables.
2. Schemas (`extra="forbid"` on inputs) → repository → service (takes `Actor`) → route.
3. Tests: unit for pure rules; integration for tenant isolation, permissions and transactions.
