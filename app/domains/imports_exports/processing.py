"""Worker-side import/export processing. Reused by the ECS worker (and, later, EKS).

Idempotency: a job in a terminal state is skipped; product rows are upserted by SKU, then
barcode, then exact name; quantities are *absolute* (``set_quantity``), so re-processing the
same file after a crash converges to the same state without duplicate products or movements.
"""

from __future__ import annotations

import csv
import io
import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.clock import business_date, utcnow
from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.money import MoneyFormatError, format_minor, parse_major_to_minor
from app.core.storage import ObjectStorage, tenant_key
from app.domains.catalog.models import Category, Product
from app.domains.catalog.repositories import count_products
from app.domains.catalog.services import get_or_create_category
from app.domains.imports_exports.models import ExportJob, ImportJob
from app.domains.inventory.models import StockLevel
from app.domains.inventory.services import effective_threshold, set_quantity
from app.domains.sales.models import Sale
from app.domains.subscriptions.services import get_subscription
from app.domains.tenants.models import Tenant
from app.domains.tenants.repositories import get_default_branch
from app.domains.tenants.services import business_settings
from app.domains.users.models import User
from app.events.envelope import DomainEvent, EventType
from app.events.publisher import record_event

logger = logging.getLogger(__name__)

MAX_ROW_ERRORS = 200
MAX_EXPORT_ROWS = 100_000
_TRUE = {"1", "true", "yes", "y", "active"}
_FALSE = {"0", "false", "no", "n", "inactive"}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class ImportFileError(Exception):
    """The file as a whole is unusable (fails the job without retry)."""


@dataclass
class ParsedRow:
    row: int
    name: str
    sku: str | None
    barcode: str | None
    category: str | None
    price_minor: int
    cost_minor: int | None
    quantity: int | None
    low_stock_threshold: int | None
    is_active: bool


# --- Imports --------------------------------------------------------------------------------


def _opt(raw: dict[str, str], key: str, max_len: int) -> str | None:
    value = (raw.get(key) or "").strip()
    if len(value) > max_len:
        raise ValueError(f"{key} is longer than {max_len} characters")
    return value or None


def _opt_int(raw: dict[str, str], key: str) -> int | None:
    value = (raw.get(key) or "").strip()
    if not value:
        return None
    if not value.isdigit() or int(value) > 10_000_000:
        raise ValueError(f"{key} must be a whole number between 0 and 10,000,000")
    return int(value)


def parse_row(row_no: int, raw: dict[str, str], currency: str) -> ParsedRow:
    name = _opt(raw, "name", 200)
    if not name:
        raise ValueError("name is required")
    price_raw = (raw.get("price") or "").strip()
    if not price_raw:
        raise ValueError("price is required")
    try:
        price = parse_major_to_minor(price_raw, currency)
        cost_raw = (raw.get("cost") or "").strip()
        cost = parse_major_to_minor(cost_raw, currency) if cost_raw else None
    except MoneyFormatError as exc:
        raise ValueError(str(exc)) from exc
    active_raw = (raw.get("active") or "yes").strip().lower()
    if active_raw not in _TRUE | _FALSE:
        raise ValueError("active must be yes or no")
    return ParsedRow(
        row=row_no,
        name=name,
        sku=_opt(raw, "sku", 64),
        barcode=_opt(raw, "barcode", 64),
        category=_opt(raw, "category", 80),
        price_minor=price,
        cost_minor=cost,
        quantity=_opt_int(raw, "quantity"),
        low_stock_threshold=_opt_int(raw, "low_stock_threshold"),
        is_active=active_raw in _TRUE,
    )


def read_csv(data: bytes, max_rows: int) -> list[dict[str, str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError("The file must be UTF-8 encoded CSV") from exc
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ImportFileError("The file is empty")
    headers = [h.strip().lower() for h in reader.fieldnames]
    missing = {"name", "price"} - set(headers)
    if missing:
        raise ImportFileError(f"Missing required column(s): {', '.join(sorted(missing))}")
    reader.fieldnames = headers
    rows: list[dict[str, str]] = []
    for raw in reader:
        if len(rows) >= max_rows:
            raise ImportFileError(f"The file has more than {max_rows} rows")
        rows.append({k: (v or "") for k, v in raw.items() if k})
    return rows


def _match_product(session: Session, tenant_id: uuid.UUID, row: ParsedRow) -> Product | None:
    """Identity rule: SKU if given, else barcode if given, else exact (case-insensitive) name.

    Only the strongest identifier present is used, so a row can never silently re-key another
    product; clashes on the other identifiers are reported as row errors.
    """
    if row.sku or row.barcode:
        field, value = ("sku", row.sku) if row.sku else ("barcode", row.barcode)
        return session.execute(
            select(Product).where(Product.tenant_id == tenant_id, getattr(Product, field) == value)
        ).scalar_one_or_none()
    return session.execute(
        select(Product)
        .where(Product.tenant_id == tenant_id, func.lower(Product.name) == row.name.lower())
        .order_by(Product.created_at)
        .limit(1)
    ).scalar_one_or_none()


def _code_conflict(
    session: Session, tenant_id: uuid.UUID, row: ParsedRow, pid: uuid.UUID | None
) -> str | None:
    for field, value in (("sku", row.sku), ("barcode", row.barcode)):
        if value:
            stmt = select(Product.id).where(
                Product.tenant_id == tenant_id, getattr(Product, field) == value
            )
            if pid is not None:
                stmt = stmt.where(Product.id != pid)
            if session.execute(stmt.limit(1)).first():
                return f"{field} {value} is already used by another product"
    return None


def _apply_row(
    session: Session,
    job: ImportJob,
    row: ParsedRow,
    branch_id: uuid.UUID,
    categories: dict[str, Category],
    product_limit: int | None,
) -> None:
    product = _match_product(session, job.tenant_id, row)
    conflict = _code_conflict(session, job.tenant_id, row, product.id if product else None)
    if conflict:
        raise ValueError(conflict)
    category_id = None
    if row.category:
        key = row.category.lower()
        if key not in categories:
            categories[key] = get_or_create_category(session, job.tenant_id, row.category)
        category_id = categories[key].id
    if product is None:
        if product_limit is not None and count_products(session, job.tenant_id) >= product_limit:
            raise ValueError("Plan product limit reached")
        product = Product(tenant_id=job.tenant_id, name=row.name)
        session.add(product)
    product.name = row.name
    product.sku = row.sku or product.sku
    product.barcode = row.barcode or product.barcode
    product.category_id = category_id or product.category_id
    product.price_minor = row.price_minor
    product.cost_minor = row.cost_minor if row.cost_minor is not None else product.cost_minor
    if row.low_stock_threshold is not None:
        product.low_stock_threshold = row.low_stock_threshold
    product.is_active = row.is_active
    session.flush()
    if row.quantity is not None and product.track_inventory is not False:
        set_quantity(
            session,
            tenant_id=job.tenant_id,
            branch_id=branch_id,
            actor_user_id=job.created_by,
            product=product,
            target=row.quantity,
            reason="import",
            reference_type="import",
            reference_id=str(job.id),
        )


def process_import(session: Session, storage: ObjectStorage, job_id: uuid.UUID) -> None:
    job = session.get(ImportJob, job_id)
    if job is None:
        logger.warning("import job not found", extra={"job_id": str(job_id)})
        return
    if job.status in ("succeeded", "failed", "awaiting_upload"):
        logger.info("import job already handled", extra={"job_id": str(job_id)})
        return
    settings = get_settings()
    tenant = session.get(Tenant, job.tenant_id)
    assert tenant is not None  # noqa: S101
    job.status = "processing"
    job.attempts += 1
    job.started_at = utcnow()

    try:
        raw_rows = read_csv(storage.get_bytes(job.object_key), settings.import_max_rows)
    except ImportFileError as exc:
        _finish_import(session, job, failed_message=str(exc))
        return

    branch = get_default_branch(session, job.tenant_id)
    _, plan = get_subscription(session, job.tenant_id)
    categories: dict[str, Category] = {}
    errors: list[dict[str, Any]] = []
    succeeded = 0
    for index, raw in enumerate(raw_rows, start=2):  # row 1 is the header
        try:
            parsed = parse_row(index, raw, tenant.currency_code)
            with session.begin_nested():
                _apply_row(session, job, parsed, branch.id, categories, plan.max_products)
            succeeded += 1
        except (ValueError, DomainError) as exc:
            if len(errors) < MAX_ROW_ERRORS:
                errors.append({"row": index, "message": str(exc)})
    job.total_rows = len(raw_rows)
    job.succeeded_rows = succeeded
    job.failed_rows = len(raw_rows) - succeeded
    job.row_errors = errors
    _finish_import(session, job)


def _finish_import(session: Session, job: ImportJob, failed_message: str | None = None) -> None:
    job.status = "failed" if failed_message else "succeeded"
    job.error_message = failed_message
    job.finished_at = utcnow()
    session.flush()
    record_event(
        session,
        DomainEvent(
            type=EventType.IMPORT_COMPLETED,
            tenant_id=job.tenant_id,
            data={
                "job_id": str(job.id),
                "status": job.status,
                "created_by": str(job.created_by),
                "succeeded_rows": job.succeeded_rows,
                "failed_rows": job.failed_rows,
            },
        ),
    )


# --- Exports --------------------------------------------------------------------------------


def _safe_text(value: str | None) -> str:
    """Neutralise spreadsheet formula injection in free-text cells."""
    if not value:
        return ""
    return "'" + value if value.startswith(_FORMULA_PREFIXES) else value


def _products_rows(
    session: Session, tenant: Tenant, branch_id: uuid.UUID
) -> tuple[list[str], list[list[Any]]]:
    rows = session.execute(
        select(Product, Category.name, func.coalesce(StockLevel.quantity, 0))
        .outerjoin(Category, Category.id == Product.category_id)
        .outerjoin(
            StockLevel,
            and_(StockLevel.product_id == Product.id, StockLevel.branch_id == branch_id),
        )
        .where(Product.tenant_id == tenant.id)
        .order_by(func.lower(Product.name))
        .limit(MAX_EXPORT_ROWS)
    ).all()
    header = [
        "name",
        "sku",
        "barcode",
        "category",
        "price",
        "cost",
        "quantity",
        "low_stock_threshold",
        "active",
    ]
    cur = tenant.currency_code
    return header, [
        [
            _safe_text(p.name),
            _safe_text(p.sku),
            _safe_text(p.barcode),
            _safe_text(cat),
            format_minor(p.price_minor, cur),
            format_minor(p.cost_minor, cur) if p.cost_minor is not None else "",
            int(qty),
            p.low_stock_threshold if p.low_stock_threshold is not None else "",
            "yes" if p.is_active else "no",
        ]
        for p, cat, qty in rows
    ]


def _stock_rows(
    session: Session, tenant: Tenant, branch_id: uuid.UUID
) -> tuple[list[str], list[list[Any]]]:
    default = business_settings(tenant).low_stock_threshold_default
    rows = session.execute(
        select(Product, func.coalesce(StockLevel.quantity, 0))
        .outerjoin(
            StockLevel,
            and_(StockLevel.product_id == Product.id, StockLevel.branch_id == branch_id),
        )
        .where(Product.tenant_id == tenant.id, Product.track_inventory.is_(True))
        .order_by(func.lower(Product.name))
        .limit(MAX_EXPORT_ROWS)
    ).all()
    header = ["name", "sku", "barcode", "quantity", "low_stock_threshold", "is_low"]
    out = []
    for p, qty in rows:
        threshold = effective_threshold(p, default)
        out.append(
            [
                _safe_text(p.name),
                _safe_text(p.sku),
                _safe_text(p.barcode),
                int(qty),
                threshold,
                "yes" if int(qty) <= threshold else "no",
            ]
        )
    return header, out


def _sales_rows(
    session: Session, tenant: Tenant, params: dict[str, Any]
) -> tuple[list[str], list[list[Any]]]:
    today = business_date(utcnow(), tenant.timezone)
    date_to = date.fromisoformat(params["date_to"]) if params.get("date_to") else today
    date_from = (
        date.fromisoformat(params["date_from"])
        if params.get("date_from")
        else date_to - timedelta(days=29)
    )
    tz = ZoneInfo(tenant.timezone)
    cur = tenant.currency_code
    rows = session.execute(
        select(Sale, User.full_name)
        .join(User, User.id == Sale.cashier_user_id)
        .where(
            Sale.tenant_id == tenant.id,
            Sale.business_date >= date_from,
            Sale.business_date <= date_to,
        )
        .order_by(Sale.created_at)
        .limit(MAX_EXPORT_ROWS)
    ).all()
    header = [
        "receipt_number",
        "business_date",
        "local_time",
        "cashier",
        "payment_method",
        "items",
        "subtotal",
        "discount",
        "tax",
        "total",
    ]
    return header, [
        [
            s.receipt_number,
            s.business_date.isoformat(),
            s.created_at.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S"),
            _safe_text(cashier),
            s.payment_method,
            s.item_count,
            format_minor(s.subtotal_minor, cur),
            format_minor(s.discount_minor, cur),
            format_minor(s.tax_minor, cur),
            format_minor(s.total_minor, cur),
        ]
        for s, cashier in rows
    ]


def render(header: list[str], rows: list[list[Any]], fmt: str) -> tuple[bytes, str]:
    if fmt == "xlsx":
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("Export")
        sheet.append(header)
        for row in rows:
            sheet.append(row)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return (
            buffer.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(header)
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig"), "text/csv"


def process_export(session: Session, storage: ObjectStorage, job_id: uuid.UUID) -> None:
    job = session.get(ExportJob, job_id)
    if job is None:
        logger.warning("export job not found", extra={"job_id": str(job_id)})
        return
    if job.status in ("succeeded", "failed", "expired"):
        return
    tenant = session.get(Tenant, job.tenant_id)
    assert tenant is not None  # noqa: S101
    job.status = "processing"
    job.attempts += 1
    job.started_at = utcnow()
    branch_id = (
        uuid.UUID(job.params["branch_id"])
        if job.params.get("branch_id")
        else (get_default_branch(session, tenant.id).id)
    )
    if job.kind == "products":
        header, rows = _products_rows(session, tenant, branch_id)
    elif job.kind == "stock":
        header, rows = _stock_rows(session, tenant, branch_id)
    else:
        header, rows = _sales_rows(session, tenant, job.params)
    data, content_type = render(header, rows, job.format)
    stamp = business_date(utcnow(), tenant.timezone).isoformat()
    key = tenant_key(tenant.id, "exports", str(job.id), f"{job.kind}-{stamp}.{job.format}")
    storage.put_bytes(key, data, content_type)
    now = utcnow()
    job.object_key = key
    job.row_count = len(rows)
    job.status = "succeeded"
    job.finished_at = now
    job.expires_at = now + timedelta(days=get_settings().export_ttl_days)
    session.flush()
    record_event(
        session,
        DomainEvent(
            type=EventType.EXPORT_COMPLETED,
            tenant_id=tenant.id,
            data={"job_id": str(job.id), "kind": job.kind, "created_by": str(job.created_by)},
        ),
    )


def fail_job(session: Session, kind: str, job_id: uuid.UUID, message: str) -> None:
    job: ImportJob | ExportJob | None = (
        session.get(ImportJob, job_id) if kind == "import" else session.get(ExportJob, job_id)
    )
    if job is not None and job.status not in ("succeeded", "failed"):
        job.status = "failed"
        job.error_message = message[:500]
        job.finished_at = utcnow()
