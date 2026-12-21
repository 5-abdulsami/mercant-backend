from __future__ import annotations

import uuid

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.deps import DbSession, Identity, Resolved
from app.core.errors import OnboardingRequiredError
from app.core.security.identity import MockIdentityProvider, get_identity_provider
from app.core.security.permissions import Role, permissions_for
from app.domains.entitlements.services import enabled_modules
from app.domains.tenants.repositories import get_default_branch, get_default_register
from app.domains.tenants.schemas import BranchOut, OnboardingRequest, RegisterOut
from app.domains.tenants.services import onboard_business
from app.domains.users.services import list_businesses, resolve_identity, switch_business

router = APIRouter(tags=["auth"])


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str


class TenantBriefOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    currency_code: str
    timezone: str
    locale: str


class BusinessOut(BaseModel):
    tenant_id: uuid.UUID
    name: str
    role: Role
    status: str


class MeOut(BaseModel):
    email: str
    user: UserOut | None
    is_platform_admin: bool
    needs_onboarding: bool
    tenant: TenantBriefOut | None = None
    role: Role | None = None
    permissions: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)
    branch: BranchOut | None = None
    pos_register: RegisterOut | None = None
    businesses: list[BusinessOut] = Field(
        default_factory=list, description="Every business the user can work in (switchable)"
    )


class ActiveBusinessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: uuid.UUID


def _me(db: DbSession, email: str, resolved: Resolved) -> MeOut:
    user, membership, tenant = resolved.user, resolved.membership, resolved.tenant
    out = MeOut(
        email=email,
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name) if user else None,
        is_platform_admin=bool(user and user.is_platform_admin),
        needs_onboarding=membership is None,
    )
    if membership is not None and tenant is not None:
        role = Role(membership.role)
        branch = get_default_branch(db, tenant.id)
        out.tenant = TenantBriefOut(
            id=tenant.id,
            name=tenant.name,
            status=tenant.status,
            currency_code=tenant.currency_code,
            timezone=tenant.timezone,
            locale=tenant.locale,
        )
        out.role = role
        out.permissions = sorted(p.value for p in permissions_for(role))
        out.modules = sorted(m.value for m in enabled_modules(db, tenant.id))
        out.branch = BranchOut.model_validate(branch)
        out.pos_register = RegisterOut.model_validate(
            get_default_register(db, tenant.id, branch.id)
        )
    if user is not None:
        out.businesses = [
            BusinessOut(tenant_id=b.tenant_id, name=b.name, role=b.role, status=b.status)
            for b in list_businesses(db, user)
        ]
    return out


@router.get("/me", response_model=MeOut, summary="Current user, business, role and modules")
def me(db: DbSession, identity: Identity, resolved: Resolved) -> MeOut:
    return _me(db, identity.email, resolved)


@router.post(
    "/onboarding",
    response_model=MeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create the caller's business (tenant onboarding)",
)
def onboarding(db: DbSession, identity: Identity, body: OnboardingRequest) -> MeOut:
    onboard_business(db, identity, body)
    db.flush()
    return _me(db, identity.email, resolve_identity(db, identity))


@router.put(
    "/me/active-business",
    response_model=MeOut,
    summary="Switch which of your businesses you are working in",
)
def set_active_business(
    db: DbSession, identity: Identity, resolved: Resolved, body: ActiveBusinessIn
) -> MeOut:
    if resolved.user is None:
        raise OnboardingRequiredError("No business yet")
    switch_business(db, resolved.user, body.tenant_id)
    return _me(db, identity.email, resolve_identity(db, identity))


# --- Local development only -----------------------------------------------------------------

dev_router = APIRouter(prefix="/dev", tags=["dev (local only)"])


class DevTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    name: str | None = Field(default=None, max_length=120)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret


@dev_router.post("/token", response_model=TokenOut, summary="Issue a mock IdP token (local only)")
def dev_token(body: DevTokenRequest) -> TokenOut:
    idp = get_identity_provider()
    assert isinstance(idp, MockIdentityProvider)  # noqa: S101 - router mounted only for mock
    return TokenOut(access_token=idp.issue_token(str(body.email), body.name))
