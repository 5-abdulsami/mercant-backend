"""Online POS sales.

``create_sale`` runs in ONE database transaction: idempotency claim -> price/total validation
-> receipt number -> stock movements -> sale + items -> idempotency response. Events are
published only after commit. Replaying the same request (same ``Idempotency-Key``) returns the
original response and never creates a duplicate sale.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import idempotency
from app.core.clock import business_date, utcnow
from app.core.config import get_settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationFailedError,
)
from app.core.pagination import apply_keyset, split_page
from app.core.search import contains_pattern
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.catalog.services import products_by_ids
from app.domains.inventory.services import (
    MovementRequest,
    apply_movements,
    emit_low_stock_events,
)
from app.domains.sales.calculations import CalculationError, LineInput, compute_totals
from app.domains.sales.models import Sale, SaleItem
from app.domains.sales.schemas import (
    ReceiptBusinessOut,
    SaleCreate,
    SaleItemOut,
    SaleOut,
    SaleSummaryOut,
)
from app.domains.tenants.models import Branch, Register, Tenant
from app.domains.tenants.repositories import get_tenant, next_receipt_seq
from app.domains.tenants.services import business_settings
from app.domains.users.models import User
from app.events.envelope import DomainEvent, EventType
from app.events.publisher import record_event

IDEMPOTENCY_SCOPE = "sale.create"


class PriceChangedError(ConflictError):
    code, title = "price_changed", "Prices changed"


class TotalsMismatchError(ConflictError):
    code, title = "totals_mismatch", "Totals do not match"


def format_receipt_number(register_code: int, seq: int) -> str:
    return f"R{register_code}-{seq:06d}"


def create_sale(
    session: Session, actor: Actor, data: SaleCreate, idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    actor.require(Permission.SALES_CREATE)
    key = idempotency.validate_key(idempotency_key)
    uses_discount = data.discount_minor > 0 or any(line.discount_minor for line in data.lines)
    if uses_discount and not actor.has(Permission.SALES_DISCOUNT):
        raise PermissionDeniedError("You are not allowed to give discounts")

    stored = idempotency.begin(
        session,
        tenant_id=actor.tenant_id,
        scope=IDEMPOTENCY_SCOPE,
        key=key,
        request_hash=idempotency.request_fingerprint(data.model_dump(mode="json")),
        ttl_hours=get_settings().idempotency_ttl_hours,
    )
    if stored is not None:
        return stored.status_code, stored.body

    if session.execute(
        select(exists().where(Sale.tenant_id == actor.tenant_id, Sale.id == data.id))
    ).scalar_one():
        raise ConflictError("A sale with this id was already recorded")

    tenant = get_tenant(session, actor.tenant_id)
    settings = business_settings(tenant)

    # --- Validate products and prices (client prices are not authoritative) ---------------
    product_ids = list(dict.fromkeys(line.product_id for line in data.lines))
    products = products_by_ids(session, actor.tenant_id, product_ids)
    changed: list[dict[str, Any]] = []
    for line in data.lines:
        product = products.get(line.product_id)
        if product is None or not product.is_active:
            raise ValidationFailedError(
                "A product in the cart is no longer available", product_id=str(line.product_id)
            )
        if product.price_minor != line.unit_price_minor:
            changed.append({"product_id": str(product.id), "price_minor": product.price_minor})
    if changed:
        raise PriceChangedError("Some prices have changed. Review the cart.", products=changed)

    try:
        totals = compute_totals(
            [
                LineInput(products[li.product_id].price_minor, li.quantity, li.discount_minor)
                for li in data.lines
            ],
            sale_discount_minor=data.discount_minor,
            tax_rate_bp=settings.tax_rate_bp,
        )
    except CalculationError as exc:
        raise ValidationFailedError(str(exc)) from exc
    if totals.total_minor != data.expected_total_minor:
        raise TotalsMismatchError(
            "The cart total does not match the server calculation",
            server_total_minor=totals.total_minor,
            server_tax_minor=totals.tax_minor,
        )
    if data.amount_tendered_minor < totals.total_minor:
        raise ValidationFailedError("Amount tendered is less than the total")
    if data.payment_method != "cash" and data.amount_tendered_minor != totals.total_minor:
        raise ValidationFailedError("Only cash payments can include change")

    # --- Receipt number (locks the register row for the rest of the transaction) ----------
    register_code, seq = next_receipt_seq(session, actor.tenant_id, actor.register_id)

    # --- Stock movements -------------------------------------------------------------------
    qty_by_product: dict[uuid.UUID, int] = defaultdict(int)
    for line in data.lines:
        if products[line.product_id].track_inventory:
            qty_by_product[line.product_id] += line.quantity
    results = apply_movements(
        session,
        tenant_id=actor.tenant_id,
        branch_id=actor.branch_id,
        actor_user_id=actor.user_id,
        requests=[
            MovementRequest(pid, -qty, "sale", "sale", str(data.id))
            for pid, qty in sorted(qty_by_product.items())
        ],
        allow_negative=settings.allow_negative_stock,
    )

    # --- Sale + items ------------------------------------------------------------------------
    now = utcnow()
    sale = Sale(
        id=data.id,
        tenant_id=actor.tenant_id,
        branch_id=actor.branch_id,
        register_id=actor.register_id,
        cashier_user_id=actor.user_id,
        receipt_number=format_receipt_number(register_code, seq),
        status="completed",
        currency_code=tenant.currency_code,
        subtotal_minor=totals.subtotal_minor,
        discount_minor=totals.discount_minor,
        tax_minor=totals.tax_minor,
        tax_rate_bp=settings.tax_rate_bp,
        total_minor=totals.total_minor,
        payment_method=data.payment_method,
        amount_tendered_minor=data.amount_tendered_minor,
        change_minor=data.amount_tendered_minor - totals.total_minor,
        item_count=sum(line.quantity for line in data.lines),
        note=data.note,
        business_date=business_date(now, tenant.timezone),
        created_at=now,
    )
    for line_no, (line, computed) in enumerate(zip(data.lines, totals.lines, strict=True), 1):
        product = products[line.product_id]
        sale.items.append(
            SaleItem(
                tenant_id=actor.tenant_id,
                product_id=product.id,
                line_no=line_no,
                product_name=product.name,
                sku=product.sku,
                barcode=product.barcode,
                unit_price_minor=computed.unit_price_minor,
                quantity=computed.quantity,
                discount_minor=computed.discount_minor,
                line_total_minor=computed.line_total_minor,
            )
        )
    try:
        with session.begin_nested():
            session.add(sale)
    except IntegrityError as exc:  # concurrent insert of the same client sale id
        raise ConflictError("A sale with this id was already recorded") from exc

    # --- Events (published after commit) -----------------------------------------------------
    record_event(
        session,
        DomainEvent(
            type=EventType.SALE_COMPLETED,
            tenant_id=actor.tenant_id,
            data={
                "sale_id": str(sale.id),
                "receipt_number": sale.receipt_number,
                "total_minor": sale.total_minor,
                "currency_code": sale.currency_code,
                "branch_id": str(sale.branch_id),
            },
        ),
    )
    emit_low_stock_events(
        session,
        actor.tenant_id,
        actor.branch_id,
        results,
        products,
        settings.low_stock_threshold_default,
    )

    body = build_sale_out(session, sale).model_dump(mode="json")
    idempotency.complete(
        session,
        tenant_id=actor.tenant_id,
        scope=IDEMPOTENCY_SCOPE,
        key=key,
        status_code=201,
        body=body,
    )
    return 201, body


def build_sale_out(session: Session, sale: Sale) -> SaleOut:
    tenant = session.get(Tenant, sale.tenant_id)
    branch = session.get(Branch, sale.branch_id)
    register = session.get(Register, sale.register_id)
    cashier = session.get(User, sale.cashier_user_id)
    if tenant is None or branch is None or register is None or cashier is None:
        raise NotFoundError("Sale references are missing")  # FKs make this unreachable
    settings = business_settings(tenant)
    return SaleOut(
        id=sale.id,
        receipt_number=sale.receipt_number,
        status=sale.status,
        currency_code=sale.currency_code,
        total_minor=sale.total_minor,
        item_count=sale.item_count,
        payment_method=sale.payment_method,
        cashier_name=cashier.full_name,
        business_date=sale.business_date,
        created_at=sale.created_at,
        subtotal_minor=sale.subtotal_minor,
        discount_minor=sale.discount_minor,
        tax_minor=sale.tax_minor,
        tax_rate_bp=sale.tax_rate_bp,
        amount_tendered_minor=sale.amount_tendered_minor,
        change_minor=sale.change_minor,
        note=sale.note,
        items=[SaleItemOut.model_validate(item) for item in sale.items],
        business=ReceiptBusinessOut(
            name=tenant.name,
            branch_name=branch.name,
            register_name=register.name,
            address=settings.address,
            phone=settings.phone,
            receipt_header=settings.receipt_header,
            receipt_footer=settings.receipt_footer,
            timezone=tenant.timezone,
            locale=tenant.locale,
        ),
    )


def _can_read_all(actor: Actor) -> bool:
    return actor.has(Permission.SALES_READ_ALL)


def get_sale(session: Session, actor: Actor, sale_id: uuid.UUID) -> SaleOut:
    sale = session.execute(
        select(Sale).where(Sale.tenant_id == actor.tenant_id, Sale.id == sale_id)
    ).scalar_one_or_none()
    if sale is None or (not _can_read_all(actor) and sale.cashier_user_id != actor.user_id):
        raise NotFoundError("Sale not found")
    return build_sale_out(session, sale)


def list_sales(
    session: Session,
    actor: Actor,
    *,
    date_from: date | None,
    date_to: date | None,
    cashier_id: uuid.UUID | None,
    q: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[SaleSummaryOut], str | None]:
    if not (_can_read_all(actor) or actor.has(Permission.SALES_READ_OWN)):
        raise PermissionDeniedError("Missing permission: sales:read_own")
    stmt = (
        select(Sale, User.full_name)
        .join(User, User.id == Sale.cashier_user_id)
        .where(Sale.tenant_id == actor.tenant_id)
    )
    if not _can_read_all(actor):
        stmt = stmt.where(Sale.cashier_user_id == actor.user_id)
    elif cashier_id is not None:
        stmt = stmt.where(Sale.cashier_user_id == cashier_id)
    if date_from is not None:
        stmt = stmt.where(Sale.business_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Sale.business_date <= date_to)
    if q:
        stmt = stmt.where(Sale.receipt_number.ilike(contains_pattern(q[:32]), escape="\\"))
    stmt = apply_keyset(stmt, Sale.created_at, Sale.id, cursor, limit)
    rows = session.execute(stmt).all()
    names = {r[0].id: r[1] for r in rows}
    page, next_cursor = split_page([r[0] for r in rows], limit)
    return [
        SaleSummaryOut(
            id=s.id,
            receipt_number=s.receipt_number,
            status=s.status,
            currency_code=s.currency_code,
            total_minor=s.total_minor,
            item_count=s.item_count,
            payment_method=s.payment_method,
            cashier_name=names[s.id],
            business_date=s.business_date,
            created_at=s.created_at,
        )
        for s in page
    ], next_cursor
