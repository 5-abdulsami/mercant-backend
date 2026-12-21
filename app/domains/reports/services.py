"""Reports backed by nightly ``daily_sales_rollups``; only *today* is aggregated live."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import business_date, utcnow
from app.core.errors import ValidationFailedError
from app.core.security.principal import Actor
from app.domains.inventory.services import low_stock_count
from app.domains.reports.models import DailySalesRollup
from app.domains.reports.schemas import (
    DailyPoint,
    DailySalesReportOut,
    DailySalesRow,
    DashboardOut,
    PeriodSummary,
    TopProduct,
)
from app.domains.sales.models import Sale, SaleItem
from app.domains.tenants.models import Tenant
from app.domains.tenants.repositories import get_tenant

MAX_REPORT_DAYS = 366


def _aggregate(session: Session, tenant_id: uuid.UUID, day: date) -> list[dict[str, Any]]:
    """Per-branch totals for one business day, computed from sales."""
    rows = session.execute(
        select(
            Sale.branch_id,
            Sale.payment_method,
            func.count(),
            func.coalesce(func.sum(Sale.item_count), 0),
            func.coalesce(func.sum(Sale.subtotal_minor), 0),
            func.coalesce(func.sum(Sale.discount_minor), 0),
            func.coalesce(func.sum(Sale.tax_minor), 0),
            func.coalesce(func.sum(Sale.total_minor), 0),
        )
        .where(
            Sale.tenant_id == tenant_id,
            Sale.business_date == day,
            Sale.status == "completed",
        )
        .group_by(Sale.branch_id, Sale.payment_method)
    ).all()
    by_branch: dict[uuid.UUID, dict[str, Any]] = {}
    for branch_id, method, count, items, sub, disc, tax, total in rows:
        agg = by_branch.setdefault(
            branch_id,
            {
                "branch_id": branch_id,
                "sales_count": 0,
                "items_sold": 0,
                "subtotal_minor": 0,
                "discount_minor": 0,
                "tax_minor": 0,
                "total_minor": 0,
                "by_payment_method": {},
            },
        )
        agg["sales_count"] += int(count)
        agg["items_sold"] += int(items)
        agg["subtotal_minor"] += int(sub)
        agg["discount_minor"] += int(disc)
        agg["tax_minor"] += int(tax)
        agg["total_minor"] += int(total)
        agg["by_payment_method"][method] = int(total)
    return list(by_branch.values())


def rollup_day(session: Session, tenant_id: uuid.UUID, day: date) -> int:
    """Recompute rollups for one tenant/day. Idempotent (upsert + stale-row delete)."""
    aggregates = _aggregate(session, tenant_id, day)
    branch_ids = [a["branch_id"] for a in aggregates]
    stale = delete(DailySalesRollup).where(
        DailySalesRollup.tenant_id == tenant_id, DailySalesRollup.business_date == day
    )
    if branch_ids:
        stale = stale.where(DailySalesRollup.branch_id.not_in(branch_ids))
    session.execute(stale)
    for agg in aggregates:
        values = {**agg, "tenant_id": tenant_id, "business_date": day, "computed_at": utcnow()}
        session.execute(
            insert(DailySalesRollup)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["tenant_id", "branch_id", "business_date"],
                set_={
                    k: v
                    for k, v in values.items()
                    if k not in ("tenant_id", "branch_id", "business_date")
                },
            )
        )
    return len(aggregates)


def rollup_recent_days(session: Session, tenant: Tenant, days: int = 2) -> list[date]:
    """Nightly job: recompute the last ``days`` complete business days in tenant timezone."""
    today = business_date(utcnow(), tenant.timezone)
    targets = [today - timedelta(days=offset) for offset in range(1, days + 1)]
    for day in targets:
        rollup_day(session, tenant.id, day)
    return targets


def _summary(count: int, items: int, total: int) -> PeriodSummary:
    return PeriodSummary(
        sales_count=count,
        items_sold=items,
        total_minor=total,
        average_sale_minor=total // count if count else 0,
    )


def dashboard(session: Session, actor: Actor) -> DashboardOut:
    tenant = get_tenant(session, actor.tenant_id)
    today = business_date(utcnow(), tenant.timezone)
    start = today - timedelta(days=29)

    live = _aggregate(session, tenant.id, today)
    today_count = sum(a["sales_count"] for a in live)
    today_items = sum(a["items_sold"] for a in live)
    today_total = sum(a["total_minor"] for a in live)

    rollups = session.execute(
        select(
            DailySalesRollup.business_date,
            func.sum(DailySalesRollup.sales_count),
            func.sum(DailySalesRollup.total_minor),
        )
        .where(
            DailySalesRollup.tenant_id == tenant.id,
            DailySalesRollup.business_date >= start,
            DailySalesRollup.business_date < today,
        )
        .group_by(DailySalesRollup.business_date)
    ).all()
    by_day = {r[0]: (int(r[1]), int(r[2])) for r in rollups}
    by_day[today] = (today_count, today_total)
    series = [
        DailyPoint(
            business_date=start + timedelta(days=i),
            sales_count=by_day.get(start + timedelta(days=i), (0, 0))[0],
            total_minor=by_day.get(start + timedelta(days=i), (0, 0))[1],
        )
        for i in range(30)
    ]

    top = session.execute(
        select(
            SaleItem.product_id,
            func.max(SaleItem.product_name),
            func.sum(SaleItem.quantity),
            func.sum(SaleItem.line_total_minor),
        )
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            SaleItem.tenant_id == tenant.id,
            Sale.tenant_id == tenant.id,
            Sale.business_date >= start,
        )
        .group_by(SaleItem.product_id)
        .order_by(func.sum(SaleItem.line_total_minor).desc())
        .limit(5)
    ).all()

    computed_at = session.execute(
        select(func.max(DailySalesRollup.computed_at)).where(
            DailySalesRollup.tenant_id == tenant.id
        )
    ).scalar_one_or_none()

    return DashboardOut(
        currency_code=tenant.currency_code,
        today=_summary(today_count, today_items, today_total),
        last_30_days=series,
        top_products=[
            TopProduct(
                product_id=r[0], product_name=r[1], quantity=int(r[2]), total_minor=int(r[3])
            )
            for r in top
        ],
        low_stock_count=low_stock_count(session, actor),
        rollups_computed_at=computed_at,
    )


def daily_sales(
    session: Session, actor: Actor, date_from: date, date_to: date
) -> DailySalesReportOut:
    if date_to < date_from:
        raise ValidationFailedError("date_to must be on or after date_from")
    if (date_to - date_from).days >= MAX_REPORT_DAYS:
        raise ValidationFailedError(f"Reports cover at most {MAX_REPORT_DAYS} days")
    tenant = get_tenant(session, actor.tenant_id)
    today = business_date(utcnow(), tenant.timezone)

    rows: dict[date, DailySalesRow] = {}
    stored = session.execute(
        select(DailySalesRollup).where(
            DailySalesRollup.tenant_id == tenant.id,
            DailySalesRollup.business_date >= date_from,
            DailySalesRollup.business_date <= min(date_to, today - timedelta(days=1)),
        )
    ).scalars()
    for r in stored:
        _merge(
            rows,
            r.business_date,
            r.sales_count,
            r.items_sold,
            r.subtotal_minor,
            r.discount_minor,
            r.tax_minor,
            r.total_minor,
            r.by_payment_method,
            False,
        )
    if date_from <= today <= date_to:
        for a in _aggregate(session, tenant.id, today):
            _merge(
                rows,
                today,
                a["sales_count"],
                a["items_sold"],
                a["subtotal_minor"],
                a["discount_minor"],
                a["tax_minor"],
                a["total_minor"],
                a["by_payment_method"],
                True,
            )

    ordered = [rows[d] for d in sorted(rows)]
    totals = None
    if ordered:
        acc: dict[date, DailySalesRow] = {}
        for row in ordered:
            _merge(
                acc,
                date_to,
                row.sales_count,
                row.items_sold,
                row.subtotal_minor,
                row.discount_minor,
                row.tax_minor,
                row.total_minor,
                row.by_payment_method,
                row.is_live,
            )
        totals = acc[date_to]
    return DailySalesReportOut(currency_code=tenant.currency_code, rows=ordered, totals=totals)


def _merge(
    rows: dict[date, DailySalesRow],
    day: date,
    count: int,
    items: int,
    subtotal: int,
    discount: int,
    tax: int,
    total: int,
    by_method: dict[str, Any],
    is_live: bool,
) -> None:
    row = rows.get(day)
    if row is None:
        row = rows[day] = DailySalesRow(
            business_date=day,
            sales_count=0,
            items_sold=0,
            subtotal_minor=0,
            discount_minor=0,
            tax_minor=0,
            total_minor=0,
            by_payment_method={},
            is_live=is_live,
        )
    row.sales_count += count
    row.items_sold += items
    row.subtotal_minor += subtotal
    row.discount_minor += discount
    row.tax_minor += tax
    row.total_minor += total
    row.is_live = row.is_live or is_live
    for method, amount in by_method.items():
        row.by_payment_method[method] = row.by_payment_method.get(method, 0) + int(amount)
