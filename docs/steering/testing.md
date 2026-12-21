# Testing — mercant-backend

## Layers
| Layer | Where | What |
|---|---|---|
| Unit | `tests/unit` | money/rounding, sale calculations, CSV parsing, module dependencies, key guards, thumbnails |
| Integration | `tests/integration` (`@pytest.mark.integration`) | API + real PostgreSQL: tenant isolation, RLS, roles, sales transactions, idempotency, concurrency, async jobs, notifications, rollups, cleanup |
| Migrations | session fixture | empty schema → upgrade → downgrade → upgrade on every run |
| E2E | `mercant-frontend/tests/e2e` | Playwright onboarding + checkout against the running stack |

## Rules
- **Never rely on mocks for transactions, locking or idempotency.** Use the real database.
- Adapters (storage, queue, events, email) use in-memory fakes in tests (`MERCANT_*_BACKEND=memory`);
  queued job messages are processed explicitly with the real worker handler.
- Every new tenant-owned endpoint gets an isolation test (other tenant → 404/empty).
- Every new permission rule gets a positive and a negative test.
- Every consumer gets a duplicate-delivery test.

## Running
```bash
docker compose up -d postgres     # creates mercant_test + mercant_app role on first start
uv run pytest                     # ~75 tests, ~45 s
uv run pytest tests/unit          # no database needed
```
CI uses a Postgres service container and the same init SQL (`docker/postgres/01-init.sql`).

## Fixtures (`tests/conftest.py`)
`client`, `login(email)`, `onboard(email, business)`, `make_product(headers, **fields)`,
`storage`, `queue`, `publisher`. Tables are truncated before every integration test.
