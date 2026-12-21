from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import DbSession, Paging, PlatformAdminDep
from app.core.pagination import Page
from app.domains.platform_admin import services
from app.domains.platform_admin.schemas import (
    ModulesUpdate,
    PlanOut,
    SubscriptionUpdate,
    TenantDetailOut,
    TenantStatusUpdate,
    TenantSummaryOut,
)
from app.domains.subscriptions.services import list_plans

router = APIRouter(prefix="/platform", tags=["platform admin"])


@router.get("/plans", response_model=list[PlanOut])
def plans(db: DbSession, admin: PlatformAdminDep) -> list[PlanOut]:
    return [PlanOut.model_validate(p) for p in list_plans(db)]


@router.get("/tenants", response_model=Page[TenantSummaryOut])
def list_tenants(
    db: DbSession,
    admin: PlatformAdminDep,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Literal["active", "suspended"] | None = None,
) -> Page[TenantSummaryOut]:
    items, next_cursor = services.list_tenants(
        db, q=q, status=status, cursor=paging.cursor, limit=paging.limit
    )
    return Page(items=items, next_cursor=next_cursor)


@router.get("/tenants/{tenant_id}", response_model=TenantDetailOut)
def tenant_detail(db: DbSession, admin: PlatformAdminDep, tenant_id: uuid.UUID) -> TenantDetailOut:
    return services.get_tenant_detail(db, tenant_id)


@router.put("/tenants/{tenant_id}/status", response_model=TenantDetailOut)
def set_status(
    db: DbSession, admin: PlatformAdminDep, tenant_id: uuid.UUID, body: TenantStatusUpdate
) -> TenantDetailOut:
    return services.set_tenant_status(db, admin, tenant_id, body)


@router.put("/tenants/{tenant_id}/subscription", response_model=TenantDetailOut)
def set_subscription(
    db: DbSession, admin: PlatformAdminDep, tenant_id: uuid.UUID, body: SubscriptionUpdate
) -> TenantDetailOut:
    return services.update_subscription(db, admin, tenant_id, body)


@router.put("/tenants/{tenant_id}/modules", response_model=TenantDetailOut)
def set_modules(
    db: DbSession, admin: PlatformAdminDep, tenant_id: uuid.UUID, body: ModulesUpdate
) -> TenantDetailOut:
    return services.update_modules(db, admin, tenant_id, body)
