from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.domains.tenants.models import Branch, Register, Tenant


def get_tenant(session: Session, tenant_id: uuid.UUID) -> Tenant:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFoundError("Business not found")
    return tenant


def get_default_branch(session: Session, tenant_id: uuid.UUID) -> Branch:
    return session.execute(
        select(Branch).where(Branch.tenant_id == tenant_id, Branch.is_default.is_(True))
    ).scalar_one()


def get_default_register(session: Session, tenant_id: uuid.UUID, branch_id: uuid.UUID) -> Register:
    return session.execute(
        select(Register)
        .where(Register.tenant_id == tenant_id, Register.branch_id == branch_id)
        .order_by(Register.code)
        .limit(1)
    ).scalar_one()


def next_receipt_seq(
    session: Session, tenant_id: uuid.UUID, register_id: uuid.UUID
) -> tuple[int, int]:
    """Atomically increments the register sequence. Returns (register code, new sequence).

    The row lock is held until the transaction ends, so receipt numbers are gap-free per
    committed sale (a rolled-back sale releases its number).
    """
    row = session.execute(
        update(Register)
        .where(Register.id == register_id, Register.tenant_id == tenant_id)
        .values(receipt_seq=Register.receipt_seq + 1)
        .returning(Register.code, Register.receipt_seq)
    ).one()
    return int(row[0]), int(row[1])
