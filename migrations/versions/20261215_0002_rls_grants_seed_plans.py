"""Row-Level Security, app-role grants and seed plans.

RLS is defense in depth on top of explicit tenant filters in repositories. Policies read
transaction-local settings (set with set_config(..., true) inside every transaction):

* app.tenant_id   - the authenticated caller's tenant
* app.user_id     - the authenticated user (lets a user find their own membership at login)
* app.bypass_rls  - 'on' only for explicit, audited platform-level code paths

The API connects as the non-owner app role, so policies apply to it. Migrations run as owner.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-15
"""

import os
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = os.environ.get("MERCANT_DB_APP_ROLE", "mercant_app")

TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"
BYPASS = "coalesce(current_setting('app.bypass_rls', true), '') = 'on'"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"

# Tables whose rows belong to one tenant through a tenant_id column.
TENANT_TABLES = [
    "branches",
    "registers",
    "tenant_modules",
    "subscriptions",
    "categories",
    "products",
    "stock_levels",
    "stock_movements",
    "sales",
    "sale_items",
    "import_jobs",
    "export_jobs",
    "idempotency_records",
    "audit_logs",
    "daily_sales_rollups",
]


def upgrade() -> None:
    if not APP_ROLE.replace("_", "").isalnum():
        raise ValueError("Invalid MERCANT_DB_APP_ROLE")

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT} OR {BYPASS}) "
            f"WITH CHECK (tenant_id = {TENANT} OR {BYPASS})"
        )

    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON tenants "
        f"USING (id = {TENANT} OR {BYPASS}) WITH CHECK (id = {TENANT} OR {BYPASS})"
    )

    op.execute("ALTER TABLE memberships ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON memberships "
        f"USING (tenant_id = {TENANT} OR user_id = {USER} OR {BYPASS}) "
        f"WITH CHECK (tenant_id = {TENANT} OR {BYPASS})"
    )

    # Least privilege for the API role: DML only, no DDL, no TRUNCATE.
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {APP_ROLE}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    # Audit logs are append-only for the app.
    op.execute(f"REVOKE UPDATE, DELETE ON audit_logs FROM {APP_ROLE}")

    plans = sa.table(
        "plans",
        sa.column("id", sa.Uuid),
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("max_users", sa.Integer),
        sa.column("max_products", sa.Integer),
    )
    op.bulk_insert(
        plans,
        [
            {"id": uuid.uuid4(), "code": "starter", "name": "Starter", "max_users": 5,
             "max_products": 1000},
            {"id": uuid.uuid4(), "code": "standard", "name": "Standard", "max_users": 10,
             "max_products": 10000},
            {"id": uuid.uuid4(), "code": "unlimited", "name": "Unlimited", "max_users": None,
             "max_products": None},
        ],
    )


def downgrade() -> None:
    op.execute("DELETE FROM plans WHERE code IN ('starter', 'standard', 'unlimited')")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {APP_ROLE}"
    )
    for table in [*TENANT_TABLES, "tenants", "memberships"]:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
