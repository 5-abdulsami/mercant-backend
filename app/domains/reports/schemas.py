from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel


class PeriodSummary(BaseModel):
    sales_count: int
    items_sold: int
    total_minor: int
    average_sale_minor: int


class DailyPoint(BaseModel):
    business_date: date
    sales_count: int
    total_minor: int


class TopProduct(BaseModel):
    product_id: uuid.UUID
    product_name: str
    quantity: int
    total_minor: int


class DashboardOut(BaseModel):
    currency_code: str
    today: PeriodSummary
    last_30_days: list[DailyPoint]
    top_products: list[TopProduct]
    low_stock_count: int
    rollups_computed_at: datetime | None


class DailySalesRow(BaseModel):
    business_date: date
    sales_count: int
    items_sold: int
    subtotal_minor: int
    discount_minor: int
    tax_minor: int
    total_minor: int
    by_payment_method: dict[str, int]
    is_live: bool


class DailySalesReportOut(BaseModel):
    currency_code: str
    rows: list[DailySalesRow]
    totals: DailySalesRow | None
