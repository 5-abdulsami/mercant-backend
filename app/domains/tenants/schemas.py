from __future__ import annotations

import uuid
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.money import CURRENCY_MINOR_DIGITS

_TIMEZONES = frozenset(available_timezones())


def _check_currency(value: str) -> str:
    value = value.upper()
    if value not in CURRENCY_MINOR_DIGITS:
        raise ValueError(f"Unsupported currency {value}")
    return value


def _check_timezone(value: str) -> str:
    if value not in _TIMEZONES:
        raise ValueError(f"Unknown timezone {value}")
    return value


class BusinessSettings(BaseModel):
    """Typed contents of ``tenants.settings`` (JSONB). Unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    address: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=40)
    tax_rate_bp: int = Field(default=0, ge=0, le=10_000, description="Tax in basis points")
    allow_negative_stock: bool = False
    low_stock_threshold_default: int = Field(default=5, ge=0, le=1_000_000)
    receipt_header: str | None = Field(default=None, max_length=300)
    receipt_footer: str | None = Field(default="Thank you for shopping with us!", max_length=300)


class OnboardingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    business_name: str = Field(min_length=2, max_length=120)
    owner_name: str = Field(min_length=1, max_length=120)
    currency_code: str = "PKR"
    timezone: str = "Asia/Karachi"
    locale: str = Field(default="en-PK", max_length=20)
    phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=300)

    @field_validator("currency_code")
    @classmethod
    def _currency(cls, v: str) -> str:
        return _check_currency(v)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return _check_timezone(v)


class TenantSettingsOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    currency_code: str
    timezone: str
    locale: str
    settings: BusinessSettings


class TenantSettingsUpdate(BaseModel):
    """Partial update. ``currency_code`` is immutable once the business has recorded sales."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    currency_code: str | None = None
    timezone: str | None = None
    locale: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=40)
    tax_rate_bp: int | None = Field(default=None, ge=0, le=10_000)
    allow_negative_stock: bool | None = None
    low_stock_threshold_default: int | None = Field(default=None, ge=0, le=1_000_000)
    receipt_header: str | None = Field(default=None, max_length=300)
    receipt_footer: str | None = Field(default=None, max_length=300)

    @field_validator("currency_code")
    @classmethod
    def _currency(cls, v: str | None) -> str | None:
        return None if v is None else _check_currency(v)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return None if v is None else _check_timezone(v)


class BranchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str


class RegisterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    code: int
