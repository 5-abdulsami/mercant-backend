from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

MAX_MONEY_MINOR = 10**13  # 100 billion major units: far beyond any retail price

Code = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class CategoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    product_count: int = 0


class ProductBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("sku", "barcode", check_fields=False)
    @classmethod
    def _normalize_code(cls, v: str | None) -> str | None:
        return _blank_to_none(v)


class ProductCreate(ProductBase):
    name: str = Field(min_length=1, max_length=200)
    sku: Code | None = None
    barcode: Code | None = None
    category_id: uuid.UUID | None = None
    price_minor: int = Field(ge=0, le=MAX_MONEY_MINOR)
    cost_minor: int | None = Field(default=None, ge=0, le=MAX_MONEY_MINOR)
    low_stock_threshold: int | None = Field(default=None, ge=0, le=1_000_000)
    track_inventory: bool = True
    is_active: bool = True
    initial_stock: int = Field(default=0, ge=0, le=10_000_000)


class ProductUpdate(ProductBase):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    sku: Code | None = None
    barcode: Code | None = None
    category_id: uuid.UUID | None = None
    price_minor: int | None = Field(default=None, ge=0, le=MAX_MONEY_MINOR)
    cost_minor: int | None = Field(default=None, ge=0, le=MAX_MONEY_MINOR)
    low_stock_threshold: int | None = Field(default=None, ge=0, le=1_000_000)
    track_inventory: bool | None = None
    is_active: bool | None = None


class ProductOut(BaseModel):
    id: uuid.UUID
    name: str
    sku: str | None
    barcode: str | None
    category_id: uuid.UUID | None
    category_name: str | None = None
    price_minor: int
    cost_minor: int | None = Field(
        default=None, description="Only returned to callers with catalog:write"
    )
    low_stock_threshold: int | None
    track_inventory: bool
    is_active: bool
    stock_quantity: int | None = None
    image_url: str | None = None
    thumbnail_url: str | None = None
    created_at: datetime
    updated_at: datetime


ImageContentType = Literal["image/jpeg", "image/png", "image/webp"]


class ImageUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: ImageContentType
    size_bytes: int = Field(gt=0)


class PresignedUploadOut(BaseModel):
    url: str
    fields: dict[str, str]
    object_key: str
    expires_in: int
    max_bytes: int


class ProductImageConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_key: str = Field(max_length=512)
