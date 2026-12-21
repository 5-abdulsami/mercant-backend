from __future__ import annotations

import uuid

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.core.database import set_tenant_context, set_user_context
from app.core.errors import ConflictError, ValidationFailedError
from app.core.security.identity import ExternalIdentity
from app.core.security.permissions import Role
from app.core.security.principal import Actor
from app.domains.audit.services import record_audit
from app.domains.entitlements.services import seed_default_modules
from app.domains.sales.models import Sale
from app.domains.subscriptions.services import start_trial
from app.domains.tenants.models import Branch, Register, Tenant
from app.domains.tenants.repositories import get_tenant
from app.domains.tenants.schemas import (
    BusinessSettings,
    OnboardingRequest,
    TenantSettingsOut,
    TenantSettingsUpdate,
)
from app.domains.users import repositories as user_repo
from app.domains.users.models import Membership, User


def business_settings(tenant: Tenant) -> BusinessSettings:
    return BusinessSettings.model_validate(tenant.settings or {})


def onboard_business(
    session: Session, identity: ExternalIdentity, data: OnboardingRequest
) -> tuple[Tenant, Membership]:
    """Tenant onboarding (master spec §10): tenant, owner membership, branch, register,
    module entitlements and a trial subscription — all in one transaction."""
    user = user_repo.get_user_by_subject(session, identity.subject)
    if user is None:
        if user_repo.get_user_by_email(session, identity.email) is not None:
            raise ConflictError("This email is already registered with a different login")
        user = User(
            external_subject=identity.subject, email=identity.email, full_name=data.owner_name
        )
        session.add(user)
        session.flush()
    set_user_context(session, user.id)

    # Memberships are many-to-many: an existing owner/staff member may open another business.
    tenant_id = uuid.uuid4()
    set_tenant_context(session, tenant_id)
    settings = BusinessSettings(phone=data.phone, address=data.address)
    tenant = Tenant(
        id=tenant_id,
        name=data.business_name.strip(),
        currency_code=data.currency_code,
        timezone=data.timezone,
        locale=data.locale,
        settings=settings.model_dump(),
    )
    session.add(tenant)
    session.flush()
    branch = Branch(tenant_id=tenant_id, name="Main branch", is_default=True)
    session.add(branch)
    session.flush()
    session.add(Register(tenant_id=tenant_id, branch_id=branch.id, name="Register 1", code=1))
    membership = Membership(tenant_id=tenant_id, user_id=user.id, role=Role.BUSINESS_OWNER.value)
    session.add(membership)
    user.active_tenant_id = tenant_id  # work in the new business right away
    seed_default_modules(session, tenant_id)
    start_trial(session, tenant_id)
    session.flush()
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=user.id,
        action="tenant.onboarded",
        entity_type="tenant",
        entity_id=tenant_id,
        details={"currency": data.currency_code, "timezone": data.timezone},
    )
    return tenant, membership


def get_settings_out(session: Session, actor: Actor) -> TenantSettingsOut:
    tenant = get_tenant(session, actor.tenant_id)
    return _settings_out(tenant)


def _settings_out(tenant: Tenant) -> TenantSettingsOut:
    return TenantSettingsOut(
        id=tenant.id,
        name=tenant.name,
        status=tenant.status,
        currency_code=tenant.currency_code,
        timezone=tenant.timezone,
        locale=tenant.locale,
        settings=business_settings(tenant),
    )


def update_settings(
    session: Session, actor: Actor, data: TenantSettingsUpdate
) -> TenantSettingsOut:
    tenant = get_tenant(session, actor.tenant_id)
    changes = data.model_dump(exclude_unset=True)
    if "currency_code" in changes and changes["currency_code"] != tenant.currency_code:
        has_sales = session.execute(
            select(exists().where(Sale.tenant_id == tenant.id))
        ).scalar_one()
        if has_sales:
            raise ValidationFailedError("Currency cannot change after sales have been recorded")
    for field in ("name", "currency_code", "timezone", "locale"):
        if changes.get(field) is not None:
            setattr(tenant, field, changes.pop(field))
        else:
            changes.pop(field, None)
    if changes:
        merged = business_settings(tenant).model_copy(update=changes)
        tenant.settings = BusinessSettings.model_validate(merged.model_dump()).model_dump()
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor.user_id,
        action="settings.updated",
        entity_type="tenant",
        entity_id=tenant.id,
        details={"fields": sorted(data.model_dump(exclude_unset=True))},
    )
    session.flush()
    return _settings_out(tenant)
