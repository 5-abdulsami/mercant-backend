"""Message handler shared by the SQS polling loop (ECS task) and the local inline queue."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.core.database import session_scope, set_tenant_context
from app.core.request_context import request_id_var, tenant_id_var
from app.core.storage import get_storage
from app.domains.imports_exports import processing
from app.domains.imports_exports.services import EXPORT_MESSAGE, IMPORT_MESSAGE

logger = logging.getLogger(__name__)


class PoisonMessageError(Exception):
    """The message can never be processed (malformed). It is dropped, not retried."""


def handle_message(message: dict[str, Any]) -> None:
    """Process one job message. Raising lets SQS redeliver (and eventually DLQ) the message.

    Tenant context comes from the message, which only the API produces (trusted, internal);
    RLS then guarantees the job row belongs to that tenant.
    """
    try:
        kind = message["type"]
        tenant_id = uuid.UUID(message["tenant_id"])
        job_id = uuid.UUID(message["job_id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise PoisonMessageError(f"Malformed job message: {exc}") from exc

    request_id_var.set(message.get("correlation_id") or str(uuid.uuid4()))
    tenant_id_var.set(str(tenant_id))
    storage = get_storage()
    logger.info("job started", extra={"job_type": kind, "job_id": str(job_id)})
    try:
        with session_scope() as session:
            set_tenant_context(session, tenant_id)
            if kind == IMPORT_MESSAGE:
                processing.process_import(session, storage, job_id)
            elif kind == EXPORT_MESSAGE:
                processing.process_export(session, storage, job_id)
            else:
                raise PoisonMessageError(f"Unknown job type {kind!r}")
    except PoisonMessageError:
        raise
    except Exception:
        logger.exception("job failed; will be retried", extra={"job_id": str(job_id)})
        raise
    logger.info("job finished", extra={"job_type": kind, "job_id": str(job_id)})


def mark_failed(message: dict[str, Any], reason: str) -> None:
    """Called when the last delivery attempt fails, so the user sees a failed job (not lost)."""
    try:
        tenant_id = uuid.UUID(message["tenant_id"])
        job_id = uuid.UUID(message["job_id"])
    except (KeyError, ValueError, TypeError):
        return
    kind = "import" if message.get("type") == IMPORT_MESSAGE else "export"
    with session_scope() as session:
        set_tenant_context(session, tenant_id)
        processing.fail_job(session, kind, job_id, reason)
