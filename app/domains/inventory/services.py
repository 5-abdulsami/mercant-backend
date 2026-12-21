"""Inventory: stock changes only through auditable stock movements.

Concurrency: the ``stock_levels`` row of each affected product is locked (``FOR UPDATE``) in
ascending product-id order, so concurrent sales/adjustments serialize per product without
deadlocking. Negative stock is rejected unless the tenant explicitly allows it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.core.pagination import apply_keyset, split_page
from app.core.search import contains_pattern
from app.core.security.principal import Actor
from app.domains.audit.services import record_audit
from app.domains.catalog.models import Product
from app.domains.inventory.models import StockLevel, StockMovement
from app.domains.inventory.schemas import AdjustmentIn, MovementOut, StockLevelOut
from app.domains.tenants.repositories import get_tenant
from app.domains.tenants.services import business_settings
from app.domains.users.models import User
from app.events.envelope import DomainEvent, EventType
from app.events.publisher import record_event


class InsufficientStockError(ValidationFailedError):
    code, title = "insufficient_stock", "Insufficient stock"


@dataclass(frozen=True, slots=True)
class MovementRequest:
    product_id: uuid.UUID
    delta: int
    reason: str
    reference_type: str | None = None
    reference_id: str | None = None
    note: str | None = None


@dataclass(frozen=True, slots=True)
class MovementResult:
    product_id: uuid.UUID
    before: int
    after: int


def effective_threshold(product: Product, default: int) -> int:
    return product.low_stock_threshold if product.low_stock_threshold is not None else default


def quantities(
    session: Session, tenant_id: uuid.UUID, branch_id: uuid.UUID, product_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, int]:
    ids = list(product_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(StockLevel.product_id, StockLevel.quantity).where(
            StockLevel.tenant_id == tenant_id,
            StockLevel.branch_id == branch_id,
            StockLevel.product_id.in_(ids),
        )
    ).all()
    found = {r[0]: int(r[1]) for r in rows}
    return {pid: found.get(pid, 0) for pid in ids}


def _lock_levels(
    session: Session, tenant_id: uuid.UUID, branch_id: uuid.UUID, product_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, StockLevel]:
    ordered = sorted(set(product_ids))
    session.execute(
        insert(StockLevel)
        .values(
            [{"tenant_id": tenant_id, "branch_id": branch_id, "product_id": p} for p in ordered]
        )
        .on_conflict_do_nothing(index_elements=["branch_id", "product_id"])
    )
    rows = session.execute(
        select(StockLevel)
        .where(
            StockLevel.tenant_id == tenant_id,
            StockLevel.branch_id == branch_id,
            StockLevel.product_id.in_(ordered),
        )
        .order_by(StockLevel.product_id)
        .with_for_update()
    ).scalars()
    return {level.product_id: level for level in rows}


def apply_movements(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    branch_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    requests: Sequence[MovementRequest],
    allow_negative: bool,
) -> list[MovementResult]:
    """Apply stock movements atomically (caller owns the transaction)."""
    if not requests:
        return []
    levels = _lock_levels(session, tenant_id, branch_id, [r.product_id for r in requests])
    results: list[MovementResult] = []
    for req in requests:
        level = levels[req.product_id]
        before = level.quantity
        after = before + req.delta
        if after < 0 and not allow_negative:
            raise InsufficientStockError(
                f"Not enough stock (available {before}, requested {-req.delta})",
                product_id=str(req.product_id),
                available=before,
            )
        level.quantity = after
        session.add(
            StockMovement(
                tenant_id=tenant_id,
                branch_id=branch_id,
                product_id=req.product_id,
                quantity_delta=req.delta,
                balance_after=after,
                reason=req.reason,
                reference_type=req.reference_type,
                reference_id=req.reference_id,
                note=req.note,
                actor_user_id=actor_user_id,
            )
        )
        results.append(MovementResult(req.product_id, before, after))
    session.flush()
    return results


def emit_low_stock_events(
    session: Session,
    tenant_id: uuid.UUID,
    branch_id: uuid.UUID,
    results: Sequence[MovementResult],
    products: dict[uuid.UUID, Product],
    default_threshold: int,
) -> None:
    """Emit ``stock.low`` only when a product *crosses* its threshold (no repeated alerts)."""
    for result in results:
        product = products.get(result.product_id)
        if product is None or not product.track_inventory:
            continue
        threshold = effective_threshold(product, default_threshold)
        if result.after <= threshold < result.before:
            record_event(
                session,
                DomainEvent(
                    type=EventType.STOCK_LOW,
                    tenant_id=tenant_id,
                    data={
                        "branch_id": str(branch_id),
                        "product_id": str(product.id),
                        "product_name": product.name,
                        "quantity": result.after,
                        "threshold": threshold,
                    },
                ),
            )


def adjust_stock(session: Session, actor: Actor, data: AdjustmentIn) -> StockLevelOut:
    product = session.execute(
        select(Product).where(Product.tenant_id == actor.tenant_id, Product.id == data.product_id)
    ).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found")
    if not product.track_inventory:
        raise ValidationFailedError("Stock is not tracked for this product")
    settings = business_settings(get_tenant(session, actor.tenant_id))

    delta = data.quantity_delta
    if data.new_quantity is not None:
        current = _lock_levels(session, actor.tenant_id, actor.branch_id, [product.id])[product.id]
        delta = data.new_quantity - current.quantity
        if delta == 0:
            return _level_out(product, current.quantity, settings.low_stock_threshold_default)
    assert delta is not None  # noqa: S101 - guaranteed by AdjustmentIn validation

    results = apply_movements(
        session,
        tenant_id=actor.tenant_id,
        branch_id=actor.branch_id,
        actor_user_id=actor.user_id,
        requests=[MovementRequest(product.id, delta, data.reason, "adjustment", None, data.note)],
        allow_negative=settings.allow_negative_stock,
    )
    emit_low_stock_events(
        session,
        actor.tenant_id,
        actor.branch_id,
        results,
        {product.id: product},
        settings.low_stock_threshold_default,
    )
    record_audit(
        session,
        tenant_id=actor.tenant_id,
        actor_user_id=actor.user_id,
        action="stock.adjusted",
        entity_type="product",
        entity_id=product.id,
        details={"delta": delta, "reason": data.reason, "after": results[0].after},
    )
    return _level_out(product, results[0].after, settings.low_stock_threshold_default)


def set_quantity(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    branch_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    product: Product,
    target: int,
    reason: str,
    reference_type: str,
    reference_id: str,
) -> None:
    """Idempotent absolute set (imports, initial stock): re-running produces no new movement."""
    level = _lock_levels(session, tenant_id, branch_id, [product.id])[product.id]
    delta = target - level.quantity
    if delta == 0:
        return
    apply_movements(
        session,
        tenant_id=tenant_id,
        branch_id=branch_id,
        actor_user_id=actor_user_id,
        requests=[MovementRequest(product.id, delta, reason, reference_type, reference_id)],
        allow_negative=True,
    )


def _level_out(product: Product, quantity: int, default_threshold: int) -> StockLevelOut:
    threshold = effective_threshold(product, default_threshold)
    return StockLevelOut(
        product_id=product.id,
        product_name=product.name,
        sku=product.sku,
        barcode=product.barcode,
        quantity=quantity,
        low_stock_threshold=threshold,
        is_low=product.track_inventory and quantity <= threshold,
        created_at=product.created_at,
    )


def list_levels(
    session: Session,
    actor: Actor,
    *,
    q: str | None,
    low_only: bool,
    cursor: str | None,
    limit: int,
) -> tuple[list[StockLevelOut], str | None]:
    default = business_settings(get_tenant(session, actor.tenant_id)).low_stock_threshold_default
    qty = func.coalesce(StockLevel.quantity, 0)
    stmt = (
        select(Product, qty.label("qty"))
        .outerjoin(
            StockLevel,
            and_(
                StockLevel.product_id == Product.id,
                StockLevel.branch_id == actor.branch_id,
                StockLevel.tenant_id == actor.tenant_id,
            ),
        )
        .where(
            Product.tenant_id == actor.tenant_id,
            Product.is_active.is_(True),
            Product.track_inventory.is_(True),
        )
    )
    if q:
        term = q.strip()
        stmt = stmt.where(
            Product.name.ilike(contains_pattern(term), escape="\\")
            | (Product.sku == term)
            | (Product.barcode == term)
        )
    if low_only:
        stmt = stmt.where(qty <= func.coalesce(Product.low_stock_threshold, default))
    stmt = apply_keyset(stmt, Product.created_at, Product.id, cursor, limit)
    rows = session.execute(stmt).all()
    products = [r[0] for r in rows]
    qty_by_id = {r[0].id: int(r[1]) for r in rows}
    page, next_cursor = split_page(products, limit)
    return [_level_out(p, qty_by_id[p.id], default) for p in page], next_cursor


def low_stock_count(session: Session, actor: Actor) -> int:
    default = business_settings(get_tenant(session, actor.tenant_id)).low_stock_threshold_default
    qty = func.coalesce(StockLevel.quantity, 0)
    return int(
        session.execute(
            select(func.count())
            .select_from(Product)
            .outerjoin(
                StockLevel,
                and_(
                    StockLevel.product_id == Product.id,
                    StockLevel.branch_id == actor.branch_id,
                ),
            )
            .where(
                Product.tenant_id == actor.tenant_id,
                Product.is_active.is_(True),
                Product.track_inventory.is_(True),
                qty <= func.coalesce(Product.low_stock_threshold, default),
            )
        ).scalar_one()
    )


def list_movements(
    session: Session,
    actor: Actor,
    *,
    product_id: uuid.UUID | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[MovementOut], str | None]:
    stmt = (
        select(StockMovement, Product.name, User.full_name)
        .join(Product, Product.id == StockMovement.product_id)
        .outerjoin(User, User.id == StockMovement.actor_user_id)
        .where(StockMovement.tenant_id == actor.tenant_id)
    )
    if product_id is not None:
        stmt = stmt.where(StockMovement.product_id == product_id)
    stmt = apply_keyset(stmt, StockMovement.created_at, StockMovement.id, cursor, limit)
    rows = session.execute(stmt).all()
    movements = [r[0] for r in rows]
    names = {r[0].id: (r[1], r[2]) for r in rows}
    page, next_cursor = split_page(movements, limit)
    return [
        MovementOut(
            id=m.id,
            product_id=m.product_id,
            product_name=names[m.id][0],
            quantity_delta=m.quantity_delta,
            balance_after=m.balance_after,
            reason=m.reason,
            reference_type=m.reference_type,
            reference_id=m.reference_id,
            note=m.note,
            actor_name=names[m.id][1],
            created_at=m.created_at,
        )
        for m in page
    ], next_cursor
