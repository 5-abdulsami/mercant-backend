"""FastAPI dependencies: DB unit of work, authentication, authorization, entitlements.

Route handlers stay thin: they declare *what* they need (permission + module) and call a
domain service. Tenant identity is derived here from the verified token and membership row.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import enable_rls_bypass, new_session, set_user_context
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.request_context import tenant_id_var, user_id_var
from app.core.security.identity import ExternalIdentity, IdentityProvider, get_identity_provider
from app.core.security.permissions import Permission
from app.core.security.principal import Actor, PlatformAdmin
from app.core.storage import ObjectStorage, get_storage
from app.domains.entitlements.modules import ModuleKey
from app.domains.entitlements.services import require_module
from app.domains.users import repositories as user_repo
from app.domains.users.services import ResolvedIdentity, build_actor, resolve_identity


def get_db() -> Iterator[Session]:
    """One transaction per request; committed before the response is sent (scope="function")."""
    session = new_session()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


DbSession = Annotated[Session, Depends(get_db, scope="function")]
Storage = Annotated[ObjectStorage, Depends(get_storage)]
IdP = Annotated[IdentityProvider, Depends(get_identity_provider)]

_bearer = HTTPBearer(auto_error=False, description="Cognito ID token (mock token locally)")


def get_identity(
    idp: IdP,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> ExternalIdentity:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError()
    return idp.verify_token(credentials.credentials)


Identity = Annotated[ExternalIdentity, Depends(get_identity)]


def get_resolved(db: DbSession, identity: Identity) -> ResolvedIdentity:
    resolved = resolve_identity(db, identity)
    if resolved.user is not None:
        user_id_var.set(str(resolved.user.id))
    if resolved.tenant is not None:
        tenant_id_var.set(str(resolved.tenant.id))
    return resolved


Resolved = Annotated[ResolvedIdentity, Depends(get_resolved)]


def get_actor(db: DbSession, resolved: Resolved) -> Actor:
    return build_actor(db, resolved)


def authorize(
    *permissions: Permission, module: ModuleKey | None = None
) -> Callable[[Session, Actor], Actor]:
    """Dependency factory: require all ``permissions`` and (optionally) an enabled module."""

    def dependency(db: DbSession, actor: Annotated[Actor, Depends(get_actor)]) -> Actor:
        for permission in permissions:
            actor.require(permission)
        if module is not None:
            require_module(db, actor.tenant_id, module)
        return actor

    return dependency


def get_platform_admin(db: DbSession, identity: Identity) -> PlatformAdmin:
    user = user_repo.get_user_by_subject(db, identity.subject)
    if user is None or not user.is_platform_admin:
        raise PermissionDeniedError("Platform administrator access required")
    set_user_context(db, user.id)
    enable_rls_bypass(db)  # explicit, platform-only; every mutation is audited
    user_id_var.set(str(user.id))
    return PlatformAdmin(user_id=user.id, email=user.email)


PlatformAdminDep = Annotated[PlatformAdmin, Depends(get_platform_admin)]


class PageParams:
    def __init__(
        self,
        cursor: Annotated[str | None, Query(max_length=256)] = None,
        limit: Annotated[int, Query(ge=1)] = 50,
    ) -> None:
        self.cursor = cursor
        self.limit = min(limit, get_settings().max_page_size)


Paging = Annotated[PageParams, Depends()]
