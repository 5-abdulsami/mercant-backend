from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.pagination import apply_keyset, split_page
from app.core.search import contains_pattern
from app.domains.catalog.models import Category, Product


def get_product(session: Session, tenant_id: uuid.UUID, product_id: uuid.UUID) -> Product | None:
    return session.execute(
        select(Product).where(Product.tenant_id == tenant_id, Product.id == product_id)
    ).scalar_one_or_none()


def get_products(
    session: Session, tenant_id: uuid.UUID, ids: Sequence[uuid.UUID], *, for_update: bool = False
) -> dict[uuid.UUID, Product]:
    stmt = select(Product).where(Product.tenant_id == tenant_id, Product.id.in_(ids))
    if for_update:
        stmt = stmt.order_by(Product.id).with_for_update()
    return {p.id: p for p in session.execute(stmt).scalars()}


def find_by_code(session: Session, tenant_id: uuid.UUID, code: str) -> Product | None:
    """Exact barcode (preferred) or SKU match among active products."""
    rows = session.execute(
        select(Product)
        .where(
            Product.tenant_id == tenant_id,
            Product.is_active.is_(True),
            or_(Product.barcode == code, Product.sku == code),
        )
        .order_by((Product.barcode == code).desc())
        .limit(1)
    ).scalars()
    return next(iter(rows), None)


def code_taken(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    sku: str | None = None,
    barcode: str | None = None,
    exclude_id: uuid.UUID | None = None,
) -> str | None:
    """Returns which field ("sku"/"barcode") is already used by another product, if any."""
    for field, value in (("sku", sku), ("barcode", barcode)):
        if value is None:
            continue
        stmt = select(Product.id).where(
            Product.tenant_id == tenant_id, getattr(Product, field) == value
        )
        if exclude_id is not None:
            stmt = stmt.where(Product.id != exclude_id)
        if session.execute(stmt.limit(1)).first() is not None:
            return field
    return None


def _filtered(
    tenant_id: uuid.UUID, q: str | None, category_id: uuid.UUID | None, include_inactive: bool
) -> Select[Product]:
    stmt = select(Product).where(Product.tenant_id == tenant_id)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    if q:
        term = q.strip()
        stmt = stmt.where(
            or_(
                Product.name.ilike(contains_pattern(term), escape="\\"),
                Product.sku == term,
                Product.barcode == term,
            )
        )
    return stmt


def list_products(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    q: str | None,
    category_id: uuid.UUID | None,
    include_inactive: bool,
    cursor: str | None,
    limit: int,
) -> tuple[list[Product], str | None]:
    stmt = apply_keyset(
        _filtered(tenant_id, q, category_id, include_inactive),
        Product.created_at,
        Product.id,
        cursor,
        limit,
    )
    rows = session.execute(stmt).scalars().all()
    return split_page(rows, limit)


def search_products(session: Session, tenant_id: uuid.UUID, q: str, limit: int) -> list[Product]:
    stmt = _filtered(tenant_id, q, None, False).order_by(func.lower(Product.name)).limit(limit)
    return list(session.execute(stmt).scalars())


def count_products(session: Session, tenant_id: uuid.UUID) -> int:
    return int(
        session.execute(
            select(func.count()).select_from(Product).where(Product.tenant_id == tenant_id)
        ).scalar_one()
    )


def category_names(session: Session, tenant_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = session.execute(
        select(Category.id, Category.name).where(Category.tenant_id == tenant_id)
    ).all()
    return {r[0]: r[1] for r in rows}


def list_categories(session: Session, tenant_id: uuid.UUID) -> list[tuple[Category, int]]:
    counts = (
        select(Product.category_id, func.count().label("n"))
        .where(Product.tenant_id == tenant_id, Product.is_active.is_(True))
        .group_by(Product.category_id)
        .subquery()
    )
    rows = session.execute(
        select(Category, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.category_id == Category.id)
        .where(Category.tenant_id == tenant_id)
        .order_by(func.lower(Category.name))
    ).all()
    return [(c, int(n)) for c, n in rows]


def get_category(session: Session, tenant_id: uuid.UUID, category_id: uuid.UUID) -> Category | None:
    return session.execute(
        select(Category).where(Category.tenant_id == tenant_id, Category.id == category_id)
    ).scalar_one_or_none()


def get_category_by_name(session: Session, tenant_id: uuid.UUID, name: str) -> Category | None:
    return session.execute(
        select(Category).where(
            Category.tenant_id == tenant_id, func.lower(Category.name) == name.strip().lower()
        )
    ).scalar_one_or_none()
