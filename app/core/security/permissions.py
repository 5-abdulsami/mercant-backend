"""Roles and permissions.

Roles are a small, code-defined set (steering/security.md): add a role only when a real permission
requirement exists. Permissions are checked by the backend on every protected operation; the
frontend receives the list only to shape navigation.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    BUSINESS_OWNER = "business_owner"
    MANAGER = "manager"
    CASHIER = "cashier"


class Permission(StrEnum):
    SETTINGS_READ = "settings:read"
    SETTINGS_WRITE = "settings:write"
    USERS_READ = "users:read"
    USERS_WRITE = "users:write"
    CATALOG_READ = "catalog:read"
    CATALOG_WRITE = "catalog:write"
    INVENTORY_READ = "inventory:read"
    INVENTORY_ADJUST = "inventory:adjust"
    SALES_CREATE = "sales:create"
    SALES_DISCOUNT = "sales:discount"
    SALES_READ_ALL = "sales:read_all"
    SALES_READ_OWN = "sales:read_own"
    REPORTS_READ = "reports:read"
    IMPORTS_EXPORTS = "imports_exports:manage"


_MANAGER = {
    Permission.SETTINGS_READ,
    Permission.USERS_READ,
    Permission.USERS_WRITE,  # limited to cashiers in the users service
    Permission.CATALOG_READ,
    Permission.CATALOG_WRITE,
    Permission.INVENTORY_READ,
    Permission.INVENTORY_ADJUST,
    Permission.SALES_CREATE,
    Permission.SALES_DISCOUNT,
    Permission.SALES_READ_ALL,
    Permission.SALES_READ_OWN,
    Permission.REPORTS_READ,
    Permission.IMPORTS_EXPORTS,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.BUSINESS_OWNER: frozenset(Permission),
    Role.MANAGER: frozenset(_MANAGER),
    Role.CASHIER: frozenset(
        {
            Permission.SETTINGS_READ,
            Permission.CATALOG_READ,
            Permission.SALES_CREATE,
            Permission.SALES_READ_OWN,
        }
    ),
}


def permissions_for(role: Role) -> frozenset[Permission]:
    return ROLE_PERMISSIONS[role]
