from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import set_tenant_context, set_user_context
from app.core.errors import (
    ConflictError,
    NotFoundError,
    OnboardingRequiredError,
    PermissionDeniedError,
    TenantSuspendedError,
)
from app.core.security.identity import ExternalIdentity, IdentityProvider
from app.core.security.permissions import Role, permissions_for
from app.core.security.principal import Actor
from app.domains.audit.services import record_audit
from app.domains.subscriptions.services import enforce_limit
from app.domains.tenants.models import Tenant
from app.domains.tenants.repositories import get_default_branch, get_default_register
from app.domains.users import repositories as repo
from app.domains.users.models import Membership, User
from app.domains.users.schemas import MemberCreate, MemberOut, MemberUpdate


@dataclass(frozen=True, slots=True)
class ResolvedIdentity:
    user: User | None
    membership: Membership | None
    tenant: Tenant | None


def select_membership(user: User, memberships: list[Membership]) -> Membership | None:
    """Pick the business for this request, server-side only.

    The user's saved active business wins if they still have an active membership there;
    otherwise their oldest active membership. Never taken from the request itself.
    """
    active = [m for m in memberships if m.is_active]
    for membership in active:
        if membership.tenant_id == user.active_tenant_id:
            return membership
    return active[0] if active else None


def resolve_identity(session: Session, identity: ExternalIdentity) -> ResolvedIdentity:
    """Map a verified external identity to the app's user, membership and tenant.

    Sets ``app.user_id`` and (when a membership exists) ``app.tenant_id`` for RLS.
    Memberships are many-to-many; ``select_membership`` decides which business is in use.
    """
    user = repo.get_user_by_subject(session, identity.subject)
    if user is None:
        return ResolvedIdentity(None, None, None)
    set_user_context(session, user.id)
    membership = select_membership(user, repo.memberships_for_user(session, user.id))
    if membership is None:
        return ResolvedIdentity(user, None, None)
    set_tenant_context(session, membership.tenant_id)
    tenant = session.get(Tenant, membership.tenant_id)
    return ResolvedIdentity(user, membership, tenant)


def build_actor(session: Session, resolved: ResolvedIdentity) -> Actor:
    if resolved.user is None or resolved.membership is None or resolved.tenant is None:
        raise OnboardingRequiredError("No active business membership")
    if resolved.tenant.status != "active":
        raise TenantSuspendedError()
    role = Role(resolved.membership.role)
    branch = get_default_branch(session, resolved.tenant.id)
    register = get_default_register(session, resolved.tenant.id, branch.id)
    return Actor(
        user_id=resolved.user.id,
        tenant_id=resolved.tenant.id,
        membership_id=resolved.membership.id,
        role=role,
        permissions=permissions_for(role),
        branch_id=branch.id,
        register_id=register.id,
    )


def _to_out(m: Membership, u: User) -> MemberOut:
    return MemberOut(
        membership_id=m.id,
        user_id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=Role(m.role),
        is_active=m.is_active,
        created_at=m.created_at,
    )


def list_members(session: Session, actor: Actor) -> list[MemberOut]:
    return [_to_out(m, u) for m, u in repo.list_members(session, actor.tenant_id)]


def _assert_can_manage_role(actor: Actor, role: Role) -> None:
    if role == Role.BUSINESS_OWNER:
        raise PermissionDeniedError("A business has exactly one owner")
    if actor.role == Role.MANAGER and role != Role.CASHIER:
        raise PermissionDeniedError("Managers can only manage cashiers")


def add_member(
    session: Session, actor: Actor, idp: IdentityProvider, data: MemberCreate
) -> MemberOut:
    _assert_can_manage_role(actor, data.role)
    enforce_limit(
        session, actor.tenant_id, "users", repo.count_active_members(session, actor.tenant_id)
    )
    email = str(data.email).lower()
    user = repo.get_user_by_email(session, email)
    if user is None:
        subject = idp.create_user(email, data.full_name)
        user = User(external_subject=subject, email=email, full_name=data.full_name)
        session.add(user)
        session.flush()
    membership = Membership(tenant_id=actor.tenant_id, user_id=user.id, role=data.role.value)
    try:
        with session.begin_nested():
            session.add(membership)
    except IntegrityError as exc:  # unique (tenant_id, user_id)
        raise ConflictError("This person is already a member of this business") from exc
    record_audit(
        session,
        tenant_id=actor.tenant_id,
        actor_user_id=actor.user_id,
        action="member.added",
        entity_type="membership",
        entity_id=membership.id,
        details={"role": data.role.value},
    )
    session.refresh(membership)
    return _to_out(membership, user)


def update_member(
    session: Session, actor: Actor, membership_id: uuid.UUID, data: MemberUpdate
) -> MemberOut:
    found = repo.get_member(session, actor.tenant_id, membership_id)
    if found is None:
        raise NotFoundError("Team member not found")
    membership, user = found
    if membership.id == actor.membership_id:
        raise PermissionDeniedError("You cannot change your own access")
    current_role = Role(membership.role)
    if current_role == Role.BUSINESS_OWNER:
        raise PermissionDeniedError("The business owner cannot be changed here")
    _assert_can_manage_role(actor, current_role)
    changes: dict[str, object] = {}
    if data.role is not None and data.role != current_role:
        _assert_can_manage_role(actor, data.role)
        membership.role = data.role.value
        changes["role"] = data.role.value
    if data.is_active is not None and data.is_active != membership.is_active:
        if data.is_active:
            enforce_limit(
                session,
                actor.tenant_id,
                "users",
                repo.count_active_members(session, actor.tenant_id),
            )
        membership.is_active = data.is_active
        changes["is_active"] = data.is_active
    if data.full_name is not None:
        user.full_name = data.full_name
    if changes:
        record_audit(
            session,
            tenant_id=actor.tenant_id,
            actor_user_id=actor.user_id,
            action="member.updated",
            entity_type="membership",
            entity_id=membership.id,
            details=changes,
        )
    session.flush()
    return _to_out(membership, user)


@dataclass(frozen=True, slots=True)
class BusinessChoice:
    tenant_id: uuid.UUID
    name: str
    role: Role
    status: str


def list_businesses(session: Session, user: User) -> list[BusinessChoice]:
    """Businesses the user is an active member of (RLS: own memberships + those tenants)."""
    choices: list[BusinessChoice] = []
    for membership in repo.memberships_for_user(session, user.id):
        if not membership.is_active:
            continue
        tenant = session.get(Tenant, membership.tenant_id)
        if tenant is not None:
            choices.append(
                BusinessChoice(tenant.id, tenant.name, Role(membership.role), tenant.status)
            )
    return choices


def switch_business(session: Session, user: User, tenant_id: uuid.UUID) -> None:
    """Persist the user's active business after checking they are an active member there."""
    memberships = repo.memberships_for_user(session, user.id)
    if not any(m.tenant_id == tenant_id and m.is_active for m in memberships):
        raise NotFoundError("Business not found")  # no inference about other tenants
    user.active_tenant_id = tenant_id
    session.flush()
