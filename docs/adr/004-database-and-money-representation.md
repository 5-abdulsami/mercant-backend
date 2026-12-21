# ADR-004: Database, tenancy and money representation

- **Status:** Approved · **Date:** 2026-12-15

## Decision
- PostgreSQL is the system of record; schema changes only through Alembic migrations.
- Shared schema, `tenant_id` on every business row; explicit tenant filters in repositories
  **plus RLS** policies (`app.tenant_id` set per transaction with `set_config(..., true)`).
  The API uses a non-owner role (`mercant_app`) so RLS applies; migrations use the owner role.
- Money is `BIGINT` minor units end to end; currency per tenant (ISO 4217, minor digits table);
  formatting only at display time. Single rounding rule: **round half up**, applied once, to tax
  (`tax = round_half_up(taxable × bp / 10000)`). Discounts are explicit amounts.
- Quantities are integers (units). Weighed goods are out of scope for the MVP.
- Tables beyond the spec list: `stock_levels` (current quantity cache, changed only with a
  movement), `processed_events` (consumer dedupe). Roles/permissions are code-defined, not tables.
- `memberships` is many-to-many (user ↔ tenant ↔ role), as in the spec. A person may own or work
  for several businesses. The business for a request is chosen **server-side**: the user's saved
  `users.active_tenant_id` if they are still an active member there, else their oldest active
  membership; switching (`PUT /api/v1/me/active-business`) is validated against memberships.
  (An interim one-business-per-user unique index was removed in migration 0003 before any real data existed.)

## Consequences
Strong integrity (constraints, CHECKs for totals) and defense in depth. RLS requires disciplined
context handling — centralised in `app/core/database.py` and covered by tests.
