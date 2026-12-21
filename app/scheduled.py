"""Scheduled, cross-tenant jobs (EventBridge Scheduler -> Lambda; also runnable via the CLI).

Listing tenants needs an explicit RLS bypass; the per-tenant work then runs with that tenant's
context in its own transaction, so one tenant's failure does not block the others.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy import select, update

from app.core import idempotency
from app.core.clock import utcnow
from app.core.database import enable_rls_bypass, session_scope, set_tenant_context
from app.core.storage import ObjectStorage
from app.domains.imports_exports.models import ExportJob, ImportJob
from app.domains.reports.services import rollup_recent_days
from app.domains.tenants.models import Tenant

logger = logging.getLogger(__name__)
STUCK_JOB_AFTER = timedelta(hours=2)


def _tenant_ids() -> list[uuid.UUID]:
    with session_scope() as session:
        enable_rls_bypass(session)
        return list(session.execute(select(Tenant.id).where(Tenant.status == "active")).scalars())


def run_nightly_rollups(days: int = 2) -> dict[str, int]:
    ok = failed = 0
    for tenant_id in _tenant_ids():
        try:
            with session_scope() as session:
                set_tenant_context(session, tenant_id)
                tenant = session.get(Tenant, tenant_id)
                if tenant is not None:
                    rollup_recent_days(session, tenant, days)
            ok += 1
        except Exception:
            failed += 1
            logger.exception("rollup failed", extra={"tenant_id": str(tenant_id)})
    return {"tenants_ok": ok, "tenants_failed": failed}


def run_cleanup(storage: ObjectStorage) -> dict[str, int]:
    now = utcnow()
    with session_scope() as session:
        enable_rls_bypass(session)  # platform maintenance across all tenants
        removed_keys = idempotency.delete_expired(session, now)

        expired = list(
            session.execute(
                select(ExportJob).where(ExportJob.status == "succeeded", ExportJob.expires_at < now)
            ).scalars()
        )
        for job in expired:
            if job.object_key:
                storage.delete(job.object_key)
            job.status = "expired"
            job.object_key = None

        stuck = 0
        for model in (ImportJob, ExportJob):
            result = session.execute(
                update(model)
                .where(
                    model.status.in_(("queued", "processing")),
                    model.updated_at < now - STUCK_JOB_AFTER,
                )
                .values(status="failed", error_message="Timed out", finished_at=now)
            )
            stuck += int(result.rowcount or 0)  # type: ignore[attr-defined]
    return {
        "idempotency_deleted": removed_keys,
        "exports_expired": len(expired),
        "stuck_jobs_failed": stuck,
    }
