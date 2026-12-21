"""SaaS platform administration.

Platform admins manage tenant status, plans and modules. They see aggregate usage only, never
tenant business records. Every call runs with an explicit RLS bypass that is set by the
platform-admin dependency, and every mutation is audited.
"""

from __future__ import annotations

import uuid
from contextlib import suppress
from datetime import timedelta

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import NotFoundError
from app.core.pagination import apply_keyset, split_page
from app.core.search import contains_pattern
from app.core.security.principal import PlatformAdmin
from app.domains.audit.services import record_audit
from app.domains.catalog.models import Product
from app.domains.entitlements.modules import MODULES
from app.domains.entitlements.services import enabled_modules, set_modules
from app.domains.platform_admin.schemas import (
    ModuleStateOut,
    ModulesUpdate,
    SubscriptionUpdate,
    TenantDetailOut,
    TenantStatusUpdate,
    TenantSummaryOut,
)
from app.domains.sales.models import Sale
from app.domains.subscriptions.models import Plan, Subscription
from app.domains.subscriptions.services import assign_plan
from app.domains.tenants.models import Tenant
from app.domains.users.models import Membership, User


def _summary(tenant: Tenant, sub: Subscription, plan: Plan) -> TenantSummaryOut:
    return TenantSummaryOut(
        id=tenant.id,
        name=tenant.name,
        status=tenant.status,
        currency_code=tenant.currency_code,
        plan_code=plan.code,
        subscription_status=sub.status,
        renews_on=sub.renews_on,
        created_at=tenant.created_at,
    )


def list_tenants(
    session: Session,
    *,
    q: str | None,
    status: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[TenantSummaryOut], str | None]:
    stmt = (
        select(Tenant, Subscription, Plan)
        .join(Subscription, Subscription.tenant_id == Tenant.id)
        .join(Plan, Plan.id == Subscription.plan_id)
    )
    if status:
        stmt = stmt.where(Tenant.status == status)
    if q:
        term = q.strip()
        conditions: list[ColumnElement[bool]] = [
            Tenant.name.ilike(contains_pattern(term), escape="\\")
        ]
        with suppress(ValueError):
            conditions.append(Tenant.id == uuid.UUID(term))
        stmt = stmt.where(or_(*conditions))
    stmt = apply_keyset(stmt, Tenant.created_at, Tenant.id, cursor, limit)
    rows = session.execute(stmt).all()
    by_id = {r[0].id: (r[1], r[2]) for r in rows}
    page, next_cursor = split_page([r[0] for r in rows], limit)
    return [_summary(t, *by_id[t.id]) for t in page], next_cursor


def get_tenant_detail(session: Session, tenant_id: uuid.UUID) -> TenantDetailOut:
    row = session.execute(
        select(Tenant, Subscription, Plan)
        .join(Subscription, Subscription.tenant_id == Tenant.id)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(Tenant.id == tenant_id)
    ).one_or_none()
    if row is None:
        raise NotFoundError("Tenant not found")
    tenant, sub, plan = row
    owner_email = session.execute(
        select(User.email)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == tenant_id, Membership.role == "business_owner")
    ).scalar_one_or_none()
    active_users = session.execute(
        select(func.count())
        .select_from(Membership)
        .where(Membership.tenant_id == tenant_id, Membership.is_active.is_(True))
    ).scalar_one()
    product_count = session.execute(
        select(func.count()).select_from(Product).where(Product.tenant_id == tenant_id)
    ).scalar_one()
    sales_30d = session.execute(
        select(func.count())
        .select_from(Sale)
        .where(Sale.tenant_id == tenant_id, Sale.created_at >= utcnow() - timedelta(days=30))
    ).scalar_one()
    enabled = enabled_modules(session, tenant_id)
    summary = _summary(tenant, sub, plan)
    return TenantDetailOut(
        **summary.model_dump(),
        timezone=tenant.timezone,
        status_reason=tenant.status_reason,
        owner_email=owner_email,
        active_users=int(active_users),
        product_count=int(product_count),
        sales_last_30_days=int(sales_30d),
        subscription_notes=sub.notes,
        modules=[
            ModuleStateOut(
                key=d.key,
                name=d.name,
                enabled=d.key in enabled,
                core=d.core,
                depends_on=list(d.depends_on),
            )
            for d in MODULES.values()
        ],
    )


def set_tenant_status(
    session: Session, admin: PlatformAdmin, tenant_id: uuid.UUID, data: TenantStatusUpdate
) -> TenantDetailOut:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFoundError("Tenant not found")
    previous = tenant.status
    tenant.status = data.status
    tenant.status_reason = data.reason
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=admin.user_id,
        action="platform.tenant_status_changed",
        entity_type="tenant",
        entity_id=tenant_id,
        details={"from": previous, "to": data.status, "reason": data.reason},
    )
    session.flush()
    return get_tenant_detail(session, tenant_id)


def update_subscription(
    session: Session, admin: PlatformAdmin, tenant_id: uuid.UUID, data: SubscriptionUpdate
) -> TenantDetailOut:
    if session.get(Tenant, tenant_id) is None:
        raise NotFoundError("Tenant not found")
    assign_plan(
        session,
        tenant_id,
        plan_code=data.plan_code,
        status=data.status,
        renews_on=data.renews_on,
        notes=data.notes,
    )
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=admin.user_id,
        action="platform.subscription_changed",
        entity_type="subscription",
        entity_id=tenant_id,
        details=data.model_dump(mode="json"),
    )
    session.flush()
    return get_tenant_detail(session, tenant_id)


def update_modules(
    session: Session, admin: PlatformAdmin, tenant_id: uuid.UUID, data: ModulesUpdate
) -> TenantDetailOut:
    if session.get(Tenant, tenant_id) is None:
        raise NotFoundError("Tenant not found")
    result = set_modules(session, tenant_id, data.modules)
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=admin.user_id,
        action="platform.modules_changed",
        entity_type="tenant",
        entity_id=tenant_id,
        details={"enabled": sorted(m.value for m in result)},
    )
    session.flush()
    return get_tenant_detail(session, tenant_id)
