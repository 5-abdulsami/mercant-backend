from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import DbSession, authorize
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.entitlements.modules import MODULES
from app.domains.entitlements.services import enabled_modules
from app.domains.platform_admin.schemas import ModuleStateOut, PlanOut
from app.domains.subscriptions.services import get_subscription
from app.domains.tenants import services
from app.domains.tenants.schemas import TenantSettingsOut, TenantSettingsUpdate

router = APIRouter(prefix="/settings", tags=["settings"])

CanRead = Annotated[Actor, Depends(authorize(Permission.SETTINGS_READ))]
CanWrite = Annotated[Actor, Depends(authorize(Permission.SETTINGS_WRITE))]


class SubscriptionOut(BaseModel):
    status: str
    renews_on: date | None
    plan: PlanOut


@router.get("", response_model=TenantSettingsOut)
def read_settings(db: DbSession, actor: CanRead) -> TenantSettingsOut:
    return services.get_settings_out(db, actor)


@router.patch("", response_model=TenantSettingsOut)
def update_settings(
    db: DbSession, actor: CanWrite, body: TenantSettingsUpdate
) -> TenantSettingsOut:
    return services.update_settings(db, actor, body)


@router.get("/modules", response_model=list[ModuleStateOut], summary="Modules for this business")
def modules(db: DbSession, actor: CanRead) -> list[ModuleStateOut]:
    enabled = enabled_modules(db, actor.tenant_id)
    return [
        ModuleStateOut(
            key=d.key,
            name=d.name,
            enabled=d.key in enabled,
            core=d.core,
            depends_on=list(d.depends_on),
        )
        for d in MODULES.values()
    ]


@router.get("/subscription", response_model=SubscriptionOut)
def subscription(db: DbSession, actor: CanWrite) -> SubscriptionOut:
    sub, plan = get_subscription(db, actor.tenant_id)
    return SubscriptionOut(
        status=sub.status, renews_on=sub.renews_on, plan=PlanOut.model_validate(plan)
    )
