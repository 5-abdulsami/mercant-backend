"""Async CSV imports and CSV/Excel exports (API side). Processing lives in ``processing.py``.

Flow: create job -> browser uploads to S3 (presigned POST, tenant prefix) -> start -> SQS ->
worker. Messages are sent only after the job row commits.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.core.pagination import apply_keyset, split_page
from app.core.queue import enqueue_after_commit
from app.core.security.principal import Actor
from app.core.storage import ObjectStorage, tenant_key
from app.domains.audit.services import record_audit
from app.domains.catalog.schemas import PresignedUploadOut
from app.domains.imports_exports.models import ExportJob, ImportJob
from app.domains.imports_exports.schemas import (
    ExportCreate,
    ExportJobOut,
    ImportCreate,
    ImportCreatedOut,
    ImportJobOut,
)

IMPORT_MESSAGE = "import.products"
EXPORT_MESSAGE = "export.run"

PRODUCT_IMPORT_TEMPLATE = (
    "name,sku,barcode,category,price,cost,quantity,low_stock_threshold,active\n"
    "Sample USB-C Cable 1m,CAB-USBC-1M,8961234567890,Cables,450.00,300.00,25,5,yes\n"
)


# --- Imports --------------------------------------------------------------------------------


def create_import(
    session: Session, actor: Actor, storage: ObjectStorage, data: ImportCreate
) -> ImportCreatedOut:
    settings = get_settings()
    if data.size_bytes > settings.import_max_bytes:
        raise ValidationFailedError(
            f"Import files must be at most {settings.import_max_bytes // (1024 * 1024)} MB"
        )
    job_id = uuid.uuid4()
    key = tenant_key(actor.tenant_id, "imports", str(job_id), "source.csv")
    job = ImportJob(
        id=job_id,
        tenant_id=actor.tenant_id,
        created_by=actor.user_id,
        kind="products",
        status="awaiting_upload",
        filename=data.filename,
        object_key=key,
    )
    session.add(job)
    session.flush()
    session.refresh(job)
    post = storage.presigned_post(
        key, "text/csv", settings.import_max_bytes, settings.presigned_url_ttl_seconds
    )
    return ImportCreatedOut(
        job=ImportJobOut.model_validate(job),
        upload=PresignedUploadOut(
            url=post.url,
            fields=post.fields,
            object_key=key,
            expires_in=settings.presigned_url_ttl_seconds,
            max_bytes=settings.import_max_bytes,
        ),
    )


def _get_import(session: Session, actor: Actor, job_id: uuid.UUID) -> ImportJob:
    job = session.execute(
        select(ImportJob).where(ImportJob.tenant_id == actor.tenant_id, ImportJob.id == job_id)
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Import not found")
    return job


def start_import(
    session: Session, actor: Actor, storage: ObjectStorage, job_id: uuid.UUID
) -> ImportJobOut:
    """Idempotent: starting an already-started import returns its current state."""
    job = _get_import(session, actor, job_id)
    if job.status != "awaiting_upload":
        return ImportJobOut.model_validate(job)
    size = storage.size_of(job.object_key)
    if size is None:
        raise ConflictError("The file has not been uploaded yet")
    if size > get_settings().import_max_bytes:
        raise ValidationFailedError("The uploaded file is too large")
    job.status = "queued"
    session.flush()
    enqueue_after_commit(
        session,
        {"type": IMPORT_MESSAGE, "tenant_id": str(actor.tenant_id), "job_id": str(job.id)},
    )
    record_audit(
        session,
        tenant_id=actor.tenant_id,
        actor_user_id=actor.user_id,
        action="import.started",
        entity_type="import_job",
        entity_id=job.id,
        details={"filename": job.filename},
    )
    return ImportJobOut.model_validate(job)


def get_import(session: Session, actor: Actor, job_id: uuid.UUID) -> ImportJobOut:
    return ImportJobOut.model_validate(_get_import(session, actor, job_id))


def list_imports(
    session: Session, actor: Actor, cursor: str | None, limit: int
) -> tuple[list[ImportJobOut], str | None]:
    stmt = apply_keyset(
        select(ImportJob).where(ImportJob.tenant_id == actor.tenant_id),
        ImportJob.created_at,
        ImportJob.id,
        cursor,
        limit,
    )
    page, next_cursor = split_page(session.execute(stmt).scalars().all(), limit)
    return [ImportJobOut.model_validate(j) for j in page], next_cursor


# --- Exports --------------------------------------------------------------------------------


def to_export_out(job: ExportJob, storage: ObjectStorage | None = None) -> ExportJobOut:
    url = None
    if storage is not None and job.status == "succeeded" and job.object_key:
        filename = job.object_key.rsplit("/", 1)[-1]
        url = storage.presigned_get(
            job.object_key, get_settings().presigned_url_ttl_seconds, download_name=filename
        )
    return ExportJobOut(
        id=job.id,
        kind=job.kind,
        format=job.format,
        status=job.status,
        row_count=job.row_count,
        error_message=job.error_message,
        created_at=job.created_at,
        finished_at=job.finished_at,
        expires_at=job.expires_at,
        download_url=url,
    )


def create_export(session: Session, actor: Actor, data: ExportCreate) -> ExportJobOut:
    if data.date_from and data.date_to and data.date_to < data.date_from:
        raise ValidationFailedError("date_to must be on or after date_from")
    job = ExportJob(
        tenant_id=actor.tenant_id,
        created_by=actor.user_id,
        kind=data.kind,
        format=data.format,
        status="queued",
        params={
            "date_from": data.date_from.isoformat() if data.date_from else None,
            "date_to": data.date_to.isoformat() if data.date_to else None,
            "branch_id": str(actor.branch_id),
        },
    )
    session.add(job)
    session.flush()
    session.refresh(job)
    enqueue_after_commit(
        session,
        {"type": EXPORT_MESSAGE, "tenant_id": str(actor.tenant_id), "job_id": str(job.id)},
    )
    record_audit(
        session,
        tenant_id=actor.tenant_id,
        actor_user_id=actor.user_id,
        action="export.requested",
        entity_type="export_job",
        entity_id=job.id,
        details={"kind": data.kind, "format": data.format},
    )
    return to_export_out(job)


def get_export(
    session: Session, actor: Actor, storage: ObjectStorage, job_id: uuid.UUID
) -> ExportJobOut:
    job = session.execute(
        select(ExportJob).where(ExportJob.tenant_id == actor.tenant_id, ExportJob.id == job_id)
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Export not found")
    return to_export_out(job, storage)


def list_exports(
    session: Session, actor: Actor, cursor: str | None, limit: int
) -> tuple[list[ExportJobOut], str | None]:
    stmt = apply_keyset(
        select(ExportJob).where(ExportJob.tenant_id == actor.tenant_id),
        ExportJob.created_at,
        ExportJob.id,
        cursor,
        limit,
    )
    page, next_cursor = split_page(session.execute(stmt).scalars().all(), limit)
    return [to_export_out(j) for j in page], next_cursor
