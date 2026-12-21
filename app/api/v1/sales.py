from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse

from app.api.deps import DbSession, Paging, authorize
from app.core.pagination import Page
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.entitlements.modules import ModuleKey
from app.domains.sales import services
from app.domains.sales.schemas import SaleCreate, SaleOut, SaleSummaryOut

router = APIRouter(prefix="/sales", tags=["sales"])

CanSell = Annotated[Actor, Depends(authorize(Permission.SALES_CREATE, module=ModuleKey.POS))]
CanView = Annotated[Actor, Depends(authorize(module=ModuleKey.SALES))]


@router.post(
    "",
    response_model=SaleOut,
    status_code=201,
    summary="Record a POS sale (idempotent)",
    responses={
        409: {"description": "Prices changed / totals mismatch / duplicate sale id"},
        422: {"description": "Validation failed, insufficient stock or reused idempotency key"},
    },
)
def create_sale(
    db: DbSession,
    actor: CanSell,
    body: SaleCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    status_code, payload = services.create_sale(db, actor, body, idempotency_key)
    return JSONResponse(payload, status_code=status_code)


@router.get("", response_model=Page[SaleSummaryOut])
def list_sales(
    db: DbSession,
    actor: CanView,
    paging: Paging,
    date_from: date | None = None,
    date_to: date | None = None,
    cashier_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=32, description="Receipt number")] = None,
) -> Page[SaleSummaryOut]:
    items, next_cursor = services.list_sales(
        db,
        actor,
        date_from=date_from,
        date_to=date_to,
        cashier_id=cashier_id,
        q=q,
        cursor=paging.cursor,
        limit=paging.limit,
    )
    return Page(items=items, next_cursor=next_cursor)


@router.get("/{sale_id}", response_model=SaleOut, summary="Sale detail and receipt data")
def get_sale(db: DbSession, actor: CanView, sale_id: uuid.UUID) -> SaleOut:
    return services.get_sale(db, actor, sale_id)
