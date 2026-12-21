from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.entitlements.modules import ModuleKey


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    max_users: int | None
    max_products: int | None


class TenantSummaryOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    currency_code: str
    plan_code: str
    subscription_status: str
    renews_on: date | None
    created_at: datetime


class ModuleStateOut(BaseModel):
    key: ModuleKey
    name: str
    enabled: bool
    core: bool
    depends_on: list[ModuleKey]


class TenantDetailOut(TenantSummaryOut):
    """Support view: status and aggregate usage only — no business records (steering)."""

    timezone: str
    status_reason: str | None
    owner_email: str | None
    active_users: int
    product_count: int
    sales_last_30_days: int
    subscription_notes: str | None
    modules: list[ModuleStateOut]


class TenantStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "suspended"]
    reason: str = Field(min_length=3, max_length=500)


class SubscriptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_code: str = Field(max_length=40)
    status: Literal["trialing", "active", "expired", "cancelled"]
    renews_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class ModulesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    modules: dict[ModuleKey, bool]
