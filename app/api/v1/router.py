from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    auth,
    catalog,
    imports_exports,
    inventory,
    platform,
    reports,
    sales,
    settings,
    users,
)
from app.core.config import get_settings


def build_v1_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    router.include_router(auth.router)
    router.include_router(settings.router)
    router.include_router(users.router)
    router.include_router(catalog.router)
    router.include_router(inventory.router)
    router.include_router(sales.router)
    router.include_router(reports.router)
    router.include_router(imports_exports.router)
    router.include_router(platform.router)
    if get_settings().auth_provider == "mock":
        router.include_router(auth.dev_router)
    return router
