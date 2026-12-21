from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AdjustmentReason = Literal[
    "received", "damaged", "lost", "correction", "count", "returned", "other"
]


class StockLevelOut(BaseModel):
    product_id: uuid.UUID
    product_name: str
    sku: str | None
    barcode: str | None
    quantity: int
    low_stock_threshold: int
    is_low: bool
    created_at: datetime


class AdjustmentIn(BaseModel):
    """Either a relative change (``quantity_delta``) or a physical count (``new_quantity``)."""

    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
    quantity_delta: int | None = Field(default=None, ge=-10_000_000, le=10_000_000)
    new_quantity: int | None = Field(default=None, ge=0, le=10_000_000)
    reason: AdjustmentReason
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _exactly_one(self) -> AdjustmentIn:
        if (self.quantity_delta is None) == (self.new_quantity is None):
            raise ValueError("Provide exactly one of quantity_delta or new_quantity")
        if self.quantity_delta == 0:
            raise ValueError("quantity_delta cannot be zero")
        return self


class MovementOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    quantity_delta: int
    balance_after: int
    reason: str
    reference_type: str | None
    reference_id: str | None
    note: str | None
    actor_name: str | None
    created_at: datetime
