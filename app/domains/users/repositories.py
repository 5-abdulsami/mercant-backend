from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.users.models import Membership, User


def get_user_by_subject(session: Session, subject: str) -> User | None:
    return session.execute(
        select(User).where(User.external_subject == subject)
    ).scalar_one_or_none()


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.execute(select(User).where(User.email == email.lower())).scalar_one_or_none()


def memberships_for_user(session: Session, user_id: uuid.UUID) -> list[Membership]:
    """All of a user's memberships, oldest first.

    Requires ``app.user_id`` context (RLS lets a user see their own memberships in any tenant).
    """
    return list(
        session.execute(
            select(Membership)
            .where(Membership.user_id == user_id)
            .order_by(Membership.created_at, Membership.id)
        ).scalars()
    )


def list_members(session: Session, tenant_id: uuid.UUID) -> list[tuple[Membership, User]]:
    rows = session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.tenant_id == tenant_id)
        .order_by(Membership.created_at)
    ).all()
    return [(m, u) for m, u in rows]


def get_member(
    session: Session, tenant_id: uuid.UUID, membership_id: uuid.UUID
) -> tuple[Membership, User] | None:
    row = session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.tenant_id == tenant_id, Membership.id == membership_id)
    ).one_or_none()
    return None if row is None else (row[0], row[1])


def count_active_members(session: Session, tenant_id: uuid.UUID) -> int:
    return int(
        session.execute(
            select(func.count())
            .select_from(Membership)
            .where(Membership.tenant_id == tenant_id, Membership.is_active.is_(True))
        ).scalar_one()
    )
