from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import PlainTextResponse

from app.api.deps import DbSession, Paging, Storage, authorize
from app.core.pagination import Page
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.entitlements.modules import ModuleKey
from app.domains.imports_exports import services
from app.domains.imports_exports.schemas import (
    ExportCreate,
    ExportJobOut,
    ImportCreate,
    ImportCreatedOut,
    ImportJobOut,
)

router = APIRouter(tags=["imports & exports"])

CanManage = Annotated[
    Actor, Depends(authorize(Permission.IMPORTS_EXPORTS, module=ModuleKey.IMPORTS_EXPORTS))
]


@router.get("/imports/template", response_class=PlainTextResponse, summary="Product CSV template")
def import_template(actor: CanManage) -> PlainTextResponse:
    return PlainTextResponse(
        services.PRODUCT_IMPORT_TEMPLATE,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="mercant-products-template.csv"'},
    )


@router.post("/imports", response_model=ImportCreatedOut, status_code=status.HTTP_201_CREATED)
def create_import(
    db: DbSession, actor: CanManage, storage: Storage, body: ImportCreate
) -> ImportCreatedOut:
    return services.create_import(db, actor, storage, body)


@router.post("/imports/{job_id}/start", response_model=ImportJobOut)
def start_import(
    db: DbSession, actor: CanManage, storage: Storage, job_id: uuid.UUID
) -> ImportJobOut:
    return services.start_import(db, actor, storage, job_id)


@router.get("/imports", response_model=Page[ImportJobOut])
def list_imports(db: DbSession, actor: CanManage, paging: Paging) -> Page[ImportJobOut]:
    items, next_cursor = services.list_imports(db, actor, paging.cursor, paging.limit)
    return Page(items=items, next_cursor=next_cursor)


@router.get("/imports/{job_id}", response_model=ImportJobOut)
def get_import(db: DbSession, actor: CanManage, job_id: uuid.UUID) -> ImportJobOut:
    return services.get_import(db, actor, job_id)


@router.post("/exports", response_model=ExportJobOut, status_code=status.HTTP_202_ACCEPTED)
def create_export(db: DbSession, actor: CanManage, body: ExportCreate) -> ExportJobOut:
    return services.create_export(db, actor, body)


@router.get("/exports", response_model=Page[ExportJobOut])
def list_exports(db: DbSession, actor: CanManage, paging: Paging) -> Page[ExportJobOut]:
    items, next_cursor = services.list_exports(db, actor, paging.cursor, paging.limit)
    return Page(items=items, next_cursor=next_cursor)


@router.get(
    "/exports/{job_id}", response_model=ExportJobOut, summary="Includes a short-lived download URL"
)
def get_export(
    db: DbSession, actor: CanManage, storage: Storage, job_id: uuid.UUID
) -> ExportJobOut:
    return services.get_export(db, actor, storage, job_id)
