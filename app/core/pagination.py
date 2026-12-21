"""Opaque keyset (cursor) pagination ordered by (created_at DESC, id DESC)."""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import Select, and_, or_
from sqlalchemy.orm import InstrumentedAttribute

from app.core.errors import ValidationFailedError


class _Keyed(Protocol):
    id: uuid.UUID
    created_at: datetime


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


def encode_cursor(created_at: datetime, id_: uuid.UUID) -> str:
    raw = json.dumps({"c": created_at.isoformat(), "i": str(id_)}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded))
        return datetime.fromisoformat(data["c"]), uuid.UUID(data["i"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValidationFailedError("Invalid pagination cursor") from exc


def apply_keyset[S: Select[*tuple[Any, ...]]](
    stmt: S,
    created_col: InstrumentedAttribute[datetime],
    id_col: InstrumentedAttribute[uuid.UUID],
    cursor: str | None,
    limit: int,
) -> S:
    if cursor:
        created_at, id_ = decode_cursor(cursor)
        stmt = stmt.where(
            or_(created_col < created_at, and_(created_col == created_at, id_col < id_))
        )
    return stmt.order_by(created_col.desc(), id_col.desc()).limit(limit + 1)


def split_page[K: _Keyed](rows: Sequence[K], limit: int) -> tuple[list[K], str | None]:
    items = list(rows[:limit])
    if len(rows) > limit and items:
        last = items[-1]
        return items, encode_cursor(last.created_at, last.id)
    return items, None
