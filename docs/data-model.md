# Data model

All timestamps are UTC (`timestamptz`); money is `BIGINT` minor units; ids are UUIDs.
RLS column = the column the `tenant_isolation` policy checks.

| Table | Purpose | Key constraints | RLS |
|---|---|---|---|
| `tenants` | one customer business; currency, timezone, locale, typed `settings` JSONB | status ∈ active/suspended | `id` (read also allowed for the user's active memberships) |
| `users` | login identities (global), `external_subject` = IdP `sub`; `active_tenant_id` = business currently in use | unique subject, unique lowercase email | — |
| `memberships` | user ↔ tenant ↔ role (**many-to-many**) | unique (tenant, user) | `tenant_id` or own `user_id` |
| `branches` / `registers` | modeled now, one of each exposed; `registers.receipt_seq` | one default branch per tenant; unique (tenant, register code) | `tenant_id` |
| `plans` / `subscriptions` | manual plans with limits; one subscription per tenant | status CHECK | subs: `tenant_id` |
| `tenant_modules` | module entitlements | PK (tenant, module) | `tenant_id` |
| `categories` | product categories | unique (tenant, lower(name)) | `tenant_id` |
| `products` | catalog; price, cost, threshold, image key | partial unique (tenant, sku), (tenant, barcode); non-negative CHECKs | `tenant_id` |
| `stock_levels` | current quantity per branch/product | PK (branch, product) | `tenant_id` |
| `stock_movements` | append-only stock changes with reason, actor, reference, balance | delta ≠ 0; reason CHECK | `tenant_id` |
| `sales` | completed sale; client UUID id; totals; payment; business_date | unique (tenant, receipt_number); totals & tender CHECKs | `tenant_id` |
| `sale_items` | lines with name/sku/barcode/price snapshots | line total CHECK | `tenant_id` |
| `import_jobs` / `export_jobs` | async job state, counts, errors, S3 keys | status/kind CHECKs | `tenant_id` |
| `idempotency_records` | stored responses per (tenant, scope, key), 48 h TTL | unique (tenant, scope, key) | `tenant_id` |
| `processed_events` | consumer dedupe | PK (consumer, event_id) | — |
| `audit_logs` | append-only audit trail | UPDATE/DELETE revoked for app role | `tenant_id` |
| `daily_sales_rollups` | per tenant/branch/business day totals + by payment method | PK (tenant, branch, date) | `tenant_id` |

## Invariants
- `stock_levels.quantity` changes only together with a `stock_movements` row (same transaction).
- `sales.total = subtotal − discount + tax` and `change = tendered − total` (DB CHECKs).
- Receipt numbers `R{register}-{seq:06}` are gap-free for committed sales (register row lock).
- `business_date` = sale moment in the tenant's timezone (reports and rollups use it).

## Retention (initial)
Idempotency records 48 h · processed events 30 days · export files 7 days (then `expired`) ·
business data kept while the tenant is active. Tenant deletion/export-on-request procedure is
manual for the MVP (documented in mercant-infra runbooks before the first paying customer).
