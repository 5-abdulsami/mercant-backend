"""Turns domain events into notifications. Consumed by the ``notifications`` Lambda.

Every event is processed at most once per consumer (``processed_events`` dedupe), because
EventBridge delivers at least once.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import set_tenant_context
from app.core.idempotency import mark_event_processed
from app.domains.notifications.email import EmailMessage, EmailSender
from app.domains.tenants.models import Tenant
from app.domains.users.models import Membership, User
from app.events.envelope import DomainEvent, EventType

logger = logging.getLogger(__name__)

CONSUMER = "notifications"


def _owner_and_manager_emails(session: Session, tenant_id: uuid.UUID) -> tuple[str, ...]:
    rows = session.execute(
        select(User.email)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.tenant_id == tenant_id,
            Membership.is_active.is_(True),
            Membership.role.in_(("business_owner", "manager")),
        )
    ).scalars()
    return tuple(rows)


def _user_email(session: Session, user_id: str | None) -> tuple[str, ...]:
    if not user_id:
        return ()
    user = session.get(User, uuid.UUID(user_id))
    return (user.email,) if user else ()


def handle_event(session: Session, event: DomainEvent, sender: EmailSender) -> bool:
    """Returns True if a notification was sent, False if skipped (duplicate/irrelevant)."""
    set_tenant_context(session, event.tenant_id)
    if not mark_event_processed(session, CONSUMER, str(event.id)):
        logger.info("duplicate event skipped", extra={"event_id": str(event.id)})
        return False
    tenant = session.get(Tenant, event.tenant_id)
    if tenant is None:
        return False
    data = event.data

    if event.type == EventType.STOCK_LOW:
        message = EmailMessage(
            to=_owner_and_manager_emails(session, tenant.id),
            subject=f"[{tenant.name}] Low stock: {data.get('product_name')}",
            body=(
                f"{data.get('product_name')} is low on stock: {data.get('quantity')} left "
                f"(alert level {data.get('threshold')}).\n\nOpen Mercant to reorder."
            ),
        )
    elif event.type == EventType.IMPORT_COMPLETED:
        message = EmailMessage(
            to=_user_email(session, data.get("created_by")),
            subject=f"[{tenant.name}] Product import {data.get('status')}",
            body=(
                f"Your product import finished with status '{data.get('status')}'.\n"
                f"Imported rows: {data.get('succeeded_rows', 0)}, "
                f"rows with errors: {data.get('failed_rows', 0)}.\n\n"
                "Open Mercant > Imports & exports for details."
            ),
        )
    elif event.type == EventType.EXPORT_COMPLETED:
        message = EmailMessage(
            to=_user_email(session, data.get("created_by")),
            subject=f"[{tenant.name}] Your {data.get('kind')} export is ready",
            body="Your export is ready. Download it from Mercant > Imports & exports.",
        )
    else:
        return False

    if not message.to:
        return False
    sender.send(message)
    return True
