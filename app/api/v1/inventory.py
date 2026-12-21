from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import DbSession, Paging, authorize
from app.core.pagination import Page
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.entitlements.modules import ModuleKey
from app.domains.inventory import services
from app.domains.inventory.schemas import AdjustmentIn, MovementOut, StockLevelOut

router = APIRouter(prefix="/inventory", tags=["inventory"])

CanRead = Annotated[
    Actor, Depends(authorize(Permission.INVENTORY_READ, module=ModuleKey.INVENTORY))
]
CanAdjust = Annotated[
    Actor, Depends(authorize(Permission.INVENTORY_ADJUST, module=ModuleKey.INVENTORY))
]


@router.get("/levels", response_model=Page[StockLevelOut])
def list_levels(
    db: DbSession,
    actor: CanRead,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    low_only: bool = False,
) -> Page[StockLevelOut]:
    items, next_cursor = services.list_levels(
        db, actor, q=q, low_only=low_only, cursor=paging.cursor, limit=paging.limit
    )
    return Page(items=items, next_cursor=next_cursor)


@router.post("/adjustments", response_model=StockLevelOut, summary="Adjust stock with a reason")
def adjust(db: DbSession, actor: CanAdjust, body: AdjustmentIn) -> StockLevelOut:
    return services.adjust_stock(db, actor, body)


@router.get("/movements", response_model=Page[MovementOut])
def list_movements(
    db: DbSession, actor: CanRead, paging: Paging, product_id: uuid.UUID | None = None
) -> Page[MovementOut]:
    items, next_cursor = services.list_movements(
        db, actor, product_id=product_id, cursor=paging.cursor, limit=paging.limit
    )
    return Page(items=items, next_cursor=next_cursor)
