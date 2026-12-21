"""Memberships are many-to-many again; users get a server-side active business.

Reverts the interim "one business per user" unique index (it contradicted the spec's
user <-> tenant <-> role model). A user may now belong to several businesses; the API picks the
business for each request server-side (users.active_tenant_id, else the oldest active membership).

Tenants RLS is widened so a user can read the businesses they are an active member of (to list
and switch between them). Writes remain limited to the current tenant context.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"
BYPASS = "coalesce(current_setting('app.bypass_rls', true), '') = 'on'"


def upgrade() -> None:
    op.drop_constraint("uq_memberships_user_id", "memberships", type_="unique")
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])

    op.add_column("users", sa.Column("active_tenant_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_users_active_tenant_id_tenants", "users", "tenants",
        ["active_tenant_id"], ["id"], ondelete="SET NULL",
    )

    op.execute("DROP POLICY tenant_isolation ON tenants")
    op.execute(
        "CREATE POLICY tenant_isolation ON tenants "
        f"USING (id = {TENANT} OR {BYPASS} OR id IN ("
        f"  SELECT m.tenant_id FROM memberships m WHERE m.user_id = {USER} AND m.is_active)) "
        f"WITH CHECK (id = {TENANT} OR {BYPASS})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY tenant_isolation ON tenants")
    op.execute(
        f"CREATE POLICY tenant_isolation ON tenants "
        f"USING (id = {TENANT} OR {BYPASS}) WITH CHECK (id = {TENANT} OR {BYPASS})"
    )
    op.drop_constraint("fk_users_active_tenant_id_tenants", "users", type_="foreignkey")
    op.drop_column("users", "active_tenant_id")
    op.drop_index("ix_memberships_user_id", table_name="memberships")
    # Fails if any user already has several memberships — by design: downgrading would lose data.
    op.create_unique_constraint("uq_memberships_user_id", "memberships", ["user_id"])
