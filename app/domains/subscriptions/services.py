"""Manually administered subscriptions and plan limits (no payment gateway)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import LimitExceededError, NotFoundError
from app.domains.subscriptions.models import Plan, Subscription

TRIAL_PLAN_CODE = "starter"
TRIAL_DAYS = 30


def get_plan_by_code(session: Session, code: str) -> Plan:
    plan = session.execute(select(Plan).where(Plan.code == code)).scalar_one_or_none()
    if plan is None:
        raise NotFoundError(f"Unknown plan '{code}'")
    return plan


def list_plans(session: Session) -> list[Plan]:
    return list(session.execute(select(Plan).order_by(Plan.name)).scalars())


def start_trial(session: Session, tenant_id: uuid.UUID) -> Subscription:
    plan = get_plan_by_code(session, TRIAL_PLAN_CODE)
    subscription = Subscription(
        tenant_id=tenant_id,
        plan_id=plan.id,
        status="trialing",
        renews_on=utcnow().date() + timedelta(days=TRIAL_DAYS),
    )
    session.add(subscription)
    return subscription


def get_subscription(session: Session, tenant_id: uuid.UUID) -> tuple[Subscription, Plan]:
    row = session.execute(
        select(Subscription, Plan)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.tenant_id == tenant_id)
    ).one_or_none()
    if row is None:
        raise NotFoundError("Subscription not found")
    return row[0], row[1]


def assign_plan(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    plan_code: str,
    status: str,
    renews_on: date | None,
    notes: str | None,
) -> tuple[Subscription, Plan]:
    subscription, _ = get_subscription(session, tenant_id)
    plan = get_plan_by_code(session, plan_code)
    subscription.plan_id = plan.id
    subscription.status = status
    subscription.renews_on = renews_on
    subscription.notes = notes
    return subscription, plan


def enforce_limit(
    session: Session,
    tenant_id: uuid.UUID,
    resource: Literal["users", "products"],
    current_count: int,
) -> None:
    """Raise if adding one more ``resource`` would exceed the tenant's plan."""
    _, plan = get_subscription(session, tenant_id)
    limit = plan.max_users if resource == "users" else plan.max_products
    if limit is not None and current_count >= limit:
        raise LimitExceededError(
            f"Your plan '{plan.name}' allows up to {limit} {resource}. Contact support to upgrade."
        )
