"""The authenticated, tenant-scoped caller.

An :class:`Actor` is built **only** on the server from the verified token plus the user's
membership row. Tenant identity never comes from request bodies, query strings or headers.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.core.errors import PermissionDeniedError
from app.core.security.permissions import Permission, Role


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    membership_id: uuid.UUID
    role: Role
    permissions: frozenset[Permission]
    branch_id: uuid.UUID
    register_id: uuid.UUID

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission) -> None:
        if permission not in self.permissions:
            raise PermissionDeniedError(f"Missing permission: {permission.value}")


@dataclass(frozen=True, slots=True)
class PlatformAdmin:
    user_id: uuid.UUID
    email: str
