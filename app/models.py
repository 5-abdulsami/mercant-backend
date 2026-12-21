"""Imports every ORM model so SQLAlchemy metadata (and Alembic autogenerate) sees all tables."""

from app.core.database import Base
from app.core.idempotency import IdempotencyRecord, ProcessedEvent
from app.domains.audit.models import AuditLog
from app.domains.catalog.models import Category, Product
from app.domains.entitlements.models import TenantModule
from app.domains.imports_exports.models import ExportJob, ImportJob
from app.domains.inventory.models import StockLevel, StockMovement
from app.domains.reports.models import DailySalesRollup
from app.domains.sales.models import Sale, SaleItem
from app.domains.subscriptions.models import Plan, Subscription
from app.domains.tenants.models import Branch, Register, Tenant
from app.domains.users.models import Membership, User

__all__ = [
    "AuditLog",
    "Base",
    "Branch",
    "Category",
    "DailySalesRollup",
    "ExportJob",
    "IdempotencyRecord",
    "ImportJob",
    "Membership",
    "Plan",
    "ProcessedEvent",
    "Product",
    "Register",
    "Sale",
    "SaleItem",
    "StockLevel",
    "StockMovement",
    "Subscription",
    "Tenant",
    "TenantModule",
    "User",
]
