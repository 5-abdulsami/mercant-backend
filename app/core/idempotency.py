"""Idempotency for API mutations (``Idempotency-Key``) and for event/queue consumers.

API flow, inside the caller's transaction:
1. ``begin()`` inserts a record for (tenant, scope, key) with ``ON CONFLICT DO NOTHING``. A
   concurrent duplicate blocks on the unique index until the first transaction finishes.
2. If a record already exists: same request hash -> replay the stored response; different
   hash -> 422. If the first attempt rolled back, its record is gone and this attempt proceeds.
3. ``complete()`` stores the response in the same transaction as the business write.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    delete,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.clock import utcnow
from app.core.database import Base, UUIDPrimaryKeyMixin
from app.core.errors import IdempotencyConflictError, ValidationFailedError


class IdempotencyRecord(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("tenant_id", "scope", "key"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    scope: Mapped[str] = mapped_column(String(40))
    key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ProcessedEvent(Base):
    """Consumer-side dedupe: (consumer, event/message id) processed at most once."""

    __tablename__ = "processed_events"

    consumer: Mapped[str] = mapped_column(String(60), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


@dataclass(frozen=True, slots=True)
class StoredResponse:
    status_code: int
    body: dict[str, Any]


def request_fingerprint(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_key(key: str | None) -> str:
    if not key or not (8 <= len(key) <= 128) or not key.isascii():
        raise ValidationFailedError("A valid Idempotency-Key header (8-128 chars) is required")
    return key


def begin(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    scope: str,
    key: str,
    request_hash: str,
    ttl_hours: int,
) -> StoredResponse | None:
    """Claim the key. Returns a stored response to replay, or ``None`` to proceed."""
    inserted = session.execute(
        insert(IdempotencyRecord)
        .values(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            scope=scope,
            key=key,
            request_hash=request_hash,
            expires_at=utcnow() + timedelta(hours=ttl_hours),
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "scope", "key"])
        .returning(IdempotencyRecord.id)
    ).scalar_one_or_none()
    if inserted is not None:
        return None

    existing = session.execute(
        select(IdempotencyRecord).where(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
        )
    ).scalar_one()
    if existing.request_hash != request_hash:
        raise IdempotencyConflictError(
            "This Idempotency-Key was already used with a different request"
        )
    if existing.status_code is None or existing.response_body is None:
        # Only possible if a previous attempt in this same transaction failed half-way.
        raise IdempotencyConflictError("The original request is still being processed")
    return StoredResponse(existing.status_code, existing.response_body)


def complete(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    scope: str,
    key: str,
    status_code: int,
    body: dict[str, Any],
) -> None:
    record = session.execute(
        select(IdempotencyRecord).where(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
        )
    ).scalar_one()
    record.status_code = status_code
    record.response_body = body


def mark_event_processed(session: Session, consumer: str, event_id: str) -> bool:
    """Returns False if this consumer already processed the event (caller should skip)."""
    inserted = session.execute(
        insert(ProcessedEvent)
        .values(consumer=consumer, event_id=event_id)
        .on_conflict_do_nothing()
        .returning(ProcessedEvent.event_id)
    ).scalar_one_or_none()
    return inserted is not None


def delete_expired(session: Session, now: datetime, processed_retention_days: int = 30) -> int:
    result = session.execute(delete(IdempotencyRecord).where(IdempotencyRecord.expires_at < now))
    session.execute(
        delete(ProcessedEvent).where(
            ProcessedEvent.processed_at < now - timedelta(days=processed_retention_days)
        )
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
