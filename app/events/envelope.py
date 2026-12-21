"""Domain event envelope (EventBridge ``detail``)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.clock import utcnow

EVENT_SOURCE = "mercant.api"


class EventType:
    SALE_COMPLETED = "sale.completed"
    STOCK_LOW = "stock.low"
    IMPORT_COMPLETED = "import.completed"
    EXPORT_COMPLETED = "export.completed"


class DomainEvent(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    type: str
    version: int = 1
    tenant_id: uuid.UUID
    occurred_at: datetime = Field(default_factory=utcnow)
    correlation_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
