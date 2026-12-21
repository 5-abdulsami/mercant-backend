from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One customer business."""

    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended')", name="status"),
        CheckConstraint("char_length(currency_code) = 3", name="currency_code"),
    )

    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), server_default="active")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    currency_code: Mapped[str] = mapped_column(String(3))
    timezone: Mapped[str] = mapped_column(String(64))
    locale: Mapped[str] = mapped_column(String(20), server_default="en-PK")
    # Typed by app.domains.tenants.schemas.BusinessSettings; validated on every write.
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class Branch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Modeled from day one; one branch per tenant is exposed initially."""

    __tablename__ = "branches"
    __table_args__ = (
        Index(
            "uq_branches_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    is_default: Mapped[bool] = mapped_column(server_default=text("false"))


class Register(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A POS till. ``receipt_seq`` provides per-register sequential receipt numbers."""

    __tablename__ = "registers"
    __table_args__ = (
        Index("uq_registers_tenant_code", "tenant_id", "code", unique=True),
        CheckConstraint("code > 0", name="code_positive"),
        CheckConstraint("receipt_seq >= 0", name="receipt_seq_non_negative"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[int] = mapped_column(Integer)
    receipt_seq: Mapped[int] = mapped_column(BigInteger, server_default="0")
