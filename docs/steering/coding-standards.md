# Coding standards — mercant-backend

## Formatting, typing, naming
- Ruff (lint + format, line length 100) and mypy must pass (`make check`). Strict mypy on
  `app.core`, `app.domains`, `app.events`. No `Any` leaks from domain services.
- `from __future__ import annotations` in every module. Python 3.12 syntax (PEP 695 generics).
- Names: modules `snake_case`, classes `PascalCase`; money fields end with `_minor`;
  timestamps end with `_at` (UTC), calendar days with `_on`/`_date`.

## Money
- Integer minor units everywhere (DB `BIGINT`, API integers). **Never `float`.**
- One rounding rule: round half up, applied once (tax) — `app/core/money.py`.
- Parse human input with `parse_major_to_minor` (string based); format only for display/exports.
- Sale totals: `app/domains/sales/calculations.py` (pure, mirrored by the frontend).

## API conventions
- REST under `/api/v1`; nouns, plural collections; `PATCH` for partial updates; `PUT` for
  idempotent replace of a sub-resource (e.g. product image, tenant status).
- Input schemas use `ConfigDict(extra="forbid")` (mass-assignment protection).
- Lists: cursor pagination (`?cursor=&limit=`, max 100) returning `{items, next_cursor}`.
- Errors: `application/problem+json` with `type`, `title`, `status`, `code`, `detail`,
  `request_id` (+ extensions such as `errors`, `products`). Raise `DomainError` subclasses from
  services; never return error dicts.
- Mutations that a client may retry (sales, job creation) accept `Idempotency-Key`.
- Every endpoint declares `response_model`; OpenAPI is the frontend contract (`make openapi`).

## Errors and validation
- Validate shape in Pydantic; validate business rules in services (with clear messages).
- Map `IntegrityError` to `ConflictError` inside `session.begin_nested()` savepoints.
- Never swallow exceptions silently; log with context and re-raise or convert.

## Data access
- Every query on tenant data filters by `tenant_id` from the `Actor`. RLS is a backstop, not a filter.
- Lock rows in a consistent order (`ORDER BY id ... FOR UPDATE`) to avoid deadlocks.
- No ORM lazy loading across requests; return Pydantic schemas from services/routes.

## Logging
- `logging.getLogger(__name__)`; structured `extra={...}`. Correlation/tenant/user ids are added
  automatically. Never log tokens, passwords, emails lists or request bodies.
