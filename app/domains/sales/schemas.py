from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.catalog.schemas import MAX_MONEY_MINOR

PaymentMethod = Literal["cash", "card", "bank_transfer", "other"]


class SaleLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
    quantity: int = Field(gt=0, le=100_000)
    discount_minor: int = Field(default=0, ge=0, le=MAX_MONEY_MINOR)
    unit_price_minor: int = Field(
        ge=0, le=MAX_MONEY_MINOR, description="Price the cashier saw; validated by the server"
    )


class SaleCreate(BaseModel):
    """``id`` is generated on the client (UUID) so a retried sale is recognisable."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    lines: list[SaleLineIn] = Field(min_length=1, max_length=200)
    discount_minor: int = Field(default=0, ge=0, le=MAX_MONEY_MINOR)
    payment_method: PaymentMethod
    amount_tendered_minor: int = Field(ge=0, le=MAX_MONEY_MINOR)
    expected_total_minor: int = Field(
        ge=0, le=MAX_MONEY_MINOR, description="Client-computed total; not authoritative"
    )
    note: str | None = Field(default=None, max_length=500)


class SaleItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    line_no: int
    product_id: uuid.UUID
    product_name: str
    sku: str | None
    barcode: str | None
    unit_price_minor: int
    quantity: int
    discount_minor: int
    line_total_minor: int


class SaleSummaryOut(BaseModel):
    id: uuid.UUID
    receipt_number: str
    status: str
    currency_code: str
    total_minor: int
    item_count: int
    payment_method: PaymentMethod
    cashier_name: str
    business_date: date
    created_at: datetime


class ReceiptBusinessOut(BaseModel):
    name: str
    branch_name: str
    register_name: str
    address: str | None
    phone: str | None
    receipt_header: str | None
    receipt_footer: str | None
    timezone: str
    locale: str


class SaleOut(SaleSummaryOut):
    subtotal_minor: int
    discount_minor: int
    tax_minor: int
    tax_rate_bp: int
    amount_tendered_minor: int
    change_minor: int
    note: str | None
    items: list[SaleItemOut]
    business: ReceiptBusinessOut
