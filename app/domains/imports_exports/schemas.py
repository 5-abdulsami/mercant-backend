from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domains.catalog.schemas import PresignedUploadOut


class ImportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)

    @field_validator("filename")
    @classmethod
    def _csv_only(cls, v: str) -> str:
        if not v.lower().endswith(".csv"):
            raise ValueError("Only .csv files can be imported")
        return v.replace("/", "_").replace("\\", "_")


class RowError(BaseModel):
    row: int
    message: str


class ImportJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    status: str
    filename: str
    total_rows: int
    succeeded_rows: int
    failed_rows: int
    row_errors: list[RowError]
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ImportCreatedOut(BaseModel):
    job: ImportJobOut
    upload: PresignedUploadOut


ExportKind = Literal["products", "sales", "stock"]
ExportFormat = Literal["csv", "xlsx"]


class ExportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ExportKind
    format: ExportFormat = "csv"
    date_from: date | None = None
    date_to: date | None = None


class ExportJobOut(BaseModel):
    id: uuid.UUID
    kind: ExportKind
    format: ExportFormat
    status: str
    row_count: int | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None
    expires_at: datetime | None
    download_url: str | None = None
