# Security — mercant-backend

## Tenant isolation (mandatory)
1. Tenant identity = verified token subject → `users` → the user's active membership, chosen
   server-side (`users.active_tenant_id`, else oldest active membership; memberships are
   many-to-many). Built server-side into an `Actor`. **Never** from bodies, query strings or headers.
2. Every repository query filters by `actor.tenant_id`; cross-tenant IDs return **404** (no inference).
3. **RLS (defense in depth):** all tenant tables have a `tenant_isolation` policy reading
   `app.tenant_id` (set via `set_config(..., true)` *inside each transaction*, re-applied on every
   new transaction by an `after_begin` hook). The API connects as `mercant_app` (not owner, not
   superuser) so policies always apply. Migrations run as the owner role.
4. `app.bypass_rls = on` is allowed only in: platform-admin dependency, cross-tenant scheduled jobs,
   CLI admin commands. Each is explicit in code and mutations are audited.
5. S3 keys always start with `tenants/{tenant_id}/`; client-sent keys are checked with
   `assert_tenant_key`. Queue messages and events carry `tenant_id` set by the server only.
6. Tests prove A cannot read/update/sell/export B's data and that RLS blocks unscoped queries.

## Identity and authorization
- Cognito ID tokens verified with JWKS (issuer, audience = app client, `token_use=id`,
  `email_verified`). The mock IdP is refused outside `local`/`test` by config validation.
- Permissions are code-defined per role (`core/security/permissions.py`); routes declare
  `authorize(permission, module=...)`; services enforce finer rules (managers manage cashiers only,
  single owner, no self-modification, cashier sees own sales, cost price hidden).
- Module entitlements and tenant status (`suspended`) are checked on every protected request.

## Inputs, uploads, limits
- Request body limit 1 MB (middleware); files never pass through the API.
- Uploads use **presigned POST** with `content-length-range` and fixed `Content-Type` (images
  ≤ 5 MB jpeg/png/webp; CSV ≤ 5 MB); the object size is re-checked before use.
- CSV exports neutralise formula injection (`=,+,-,@` prefixes). LIKE patterns are escaped.
- Pagination limits (≤ 100), import row limit (10 000), statement timeout (10 s).
- Rate limiting: AWS WAF on CloudFront (edge phase). No in-app limiter yet (Provisional).

## Secrets
- No secrets in code, logs, images or Terraform outputs. DB password from Secrets Manager
  (rotation) injected by ECS; config/resource names from SSM. `.env` is for local only (gitignored).

## Audit
`audit_logs` (append-only for the app role: UPDATE/DELETE revoked) records onboarding, member
changes, settings changes, price changes, stock adjustments, imports/exports and all platform
admin actions, with actor, request id and details.
