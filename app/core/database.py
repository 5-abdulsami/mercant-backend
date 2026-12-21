"""Database engine, ORM base and tenant context.

Tenant context
--------------
PostgreSQL Row-Level Security policies read ``app.tenant_id`` / ``app.user_id`` /
``app.bypass_rls``. They are set with ``set_config(name, value, is_local => true)`` — the
function form of ``SET LOCAL`` — **inside each transaction**, so a pooled connection never
keeps a previous tenant's context. The desired context is stored on ``Session.info`` and
re-applied by an ``after_begin`` hook whenever the session opens a new transaction.

RLS is defense in depth: repositories still filter by ``tenant_id`` explicitly.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import DateTime, Engine, MetaData, create_engine, event, func, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, SessionTransaction, mapped_column
from sqlalchemy.types import Uuid

from app.core.config import get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# --- Engine / sessions ----------------------------------------------------------------------


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.sqlalchemy_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        pool_pre_ping=True,
        connect_args={
            "options": f"-c statement_timeout={settings.db_statement_timeout_ms}",
            "application_name": settings.service_name,
        },
    )


def new_session() -> Session:
    return Session(bind=get_engine(), expire_on_commit=False, autoflush=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    """A unit of work for workers, Lambdas and scripts: commit on success, rollback on error."""
    session = new_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# --- Tenant context -------------------------------------------------------------------------

_CTX_KEYS = {
    "tenant_id": "app.tenant_id",
    "user_id": "app.user_id",
    "bypass_rls": "app.bypass_rls",
}


def _apply_context(connection: Connection, info: dict[str, Any]) -> None:
    for key, guc in _CTX_KEYS.items():
        value = info.get(f"ctx_{key}")
        if value is not None:
            connection.execute(
                text("SELECT set_config(:name, :value, true)"),
                {"name": guc, "value": str(value)},
            )


@event.listens_for(Session, "after_begin")
def _reapply_context_on_begin(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    _apply_context(connection, session.info)


def _set_context(session: Session, key: str, value: str | None) -> None:
    session.info[f"ctx_{key}"] = value
    if session.in_transaction() and value is not None:
        session.execute(
            text("SELECT set_config(:name, :value, true)"),
            {"name": _CTX_KEYS[key], "value": value},
        )


def set_tenant_context(session: Session, tenant_id: uuid.UUID) -> None:
    _set_context(session, "tenant_id", str(tenant_id))


def set_user_context(session: Session, user_id: uuid.UUID) -> None:
    _set_context(session, "user_id", str(user_id))


def enable_rls_bypass(session: Session) -> None:
    """Platform-level operations (platform admin, cross-tenant schedulers) only.

    Every caller must be an explicit, audited, platform-level code path.
    """
    _set_context(session, "bypass_rls", "on")


# --- After-commit hooks (events and job dispatch happen only for committed work) ----------


def on_commit(session: Session, callback: Callable[[], None]) -> None:
    session.info.setdefault("after_commit_callbacks", []).append(callback)


@event.listens_for(Session, "after_commit")
def _run_after_commit(session: Session) -> None:
    callbacks: list[Callable[[], None]] = session.info.pop("after_commit_callbacks", [])
    for callback in callbacks:
        try:
            callback()
        except Exception:
            # The transaction is already committed; never turn that into a request failure.
            # Delivery failures are logged and alarmed on (see docs/async-processing.md).
            logging.getLogger(__name__).exception("after-commit callback failed")


@event.listens_for(Session, "after_rollback")
def _drop_after_commit(session: Session) -> None:
    session.info.pop("after_commit_callbacks", None)
    session.info.pop("pending_events", None)
