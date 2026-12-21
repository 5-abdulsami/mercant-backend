"""Known, versioned product modules and their explicit dependencies. Not a plugin system."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ModuleKey(StrEnum):
    CATALOG = "catalog"
    INVENTORY = "inventory"
    SALES = "sales"
    POS = "pos"
    REPORTS = "reports"
    IMPORTS_EXPORTS = "imports_exports"


@dataclass(frozen=True, slots=True)
class ModuleDefinition:
    key: ModuleKey
    name: str
    description: str
    depends_on: tuple[ModuleKey, ...] = ()
    core: bool = False  # core modules cannot be disabled


MODULES: dict[ModuleKey, ModuleDefinition] = {
    m.key: m
    for m in (
        ModuleDefinition(ModuleKey.CATALOG, "Products", "Products and categories", core=True),
        ModuleDefinition(
            ModuleKey.INVENTORY, "Inventory", "Stock levels and movements", (ModuleKey.CATALOG,)
        ),
        ModuleDefinition(
            ModuleKey.SALES, "Sales", "Sales history and receipts", (ModuleKey.CATALOG,)
        ),
        ModuleDefinition(
            ModuleKey.POS,
            "Point of Sale",
            "Online POS checkout",
            (ModuleKey.CATALOG, ModuleKey.SALES),
        ),
        ModuleDefinition(
            ModuleKey.REPORTS, "Reports", "Dashboard and sales reports", (ModuleKey.SALES,)
        ),
        ModuleDefinition(
            ModuleKey.IMPORTS_EXPORTS,
            "Imports & exports",
            "CSV import, CSV/Excel export",
            (ModuleKey.CATALOG,),
        ),
    )
}

DEFAULT_MODULES: tuple[ModuleKey, ...] = tuple(MODULES)
