from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import DbSession, authorize
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.entitlements.modules import ModuleKey
from app.domains.reports import services
from app.domains.reports.schemas import DailySalesReportOut, DashboardOut

router = APIRouter(prefix="/reports", tags=["reports"])

CanRead = Annotated[Actor, Depends(authorize(Permission.REPORTS_READ, module=ModuleKey.REPORTS))]


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: DbSession, actor: CanRead) -> DashboardOut:
    return services.dashboard(db, actor)


@router.get("/daily-sales", response_model=DailySalesReportOut)
def daily_sales(
    db: DbSession, actor: CanRead, date_from: date, date_to: date
) -> DailySalesReportOut:
    return services.daily_sales(db, actor, date_from, date_to)
