"""Pure sale-total calculations in integer minor units.

The frontend (mercant-frontend ``src/features/pos/lib/calc.ts``) implements the *same* rules
for display; the backend result is authoritative.

Rules
-----
* line_subtotal = unit_price x quantity
* 0 <= line_discount <= line_subtotal;   line_total = line_subtotal - line_discount
* subtotal = sum(line_total)
* 0 <= sale_discount <= subtotal;        taxable = subtotal - sale_discount
* tax = round_half_up(taxable x tax_rate_bp / 10000)   <- the only rounding step
* total = taxable + tax
* ``discount_minor`` on the sale = sale_discount (line discounts are already in line totals)
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.money import apply_basis_points


class CalculationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class LineInput:
    unit_price_minor: int
    quantity: int
    discount_minor: int = 0


@dataclass(frozen=True, slots=True)
class LineTotal:
    unit_price_minor: int
    quantity: int
    discount_minor: int
    line_total_minor: int


@dataclass(frozen=True, slots=True)
class SaleTotals:
    lines: tuple[LineTotal, ...]
    subtotal_minor: int
    discount_minor: int
    tax_minor: int
    total_minor: int


def compute_totals(
    lines: list[LineInput], *, sale_discount_minor: int = 0, tax_rate_bp: int = 0
) -> SaleTotals:
    if not lines:
        raise CalculationError("A sale needs at least one line")
    if not 0 <= tax_rate_bp <= 10_000:
        raise CalculationError("Tax rate must be between 0 and 10000 basis points")
    computed: list[LineTotal] = []
    for line in lines:
        if line.quantity <= 0:
            raise CalculationError("Quantity must be positive")
        if line.unit_price_minor < 0:
            raise CalculationError("Price cannot be negative")
        gross = line.unit_price_minor * line.quantity
        if not 0 <= line.discount_minor <= gross:
            raise CalculationError("Line discount must be between 0 and the line amount")
        computed.append(
            LineTotal(
                line.unit_price_minor,
                line.quantity,
                line.discount_minor,
                gross - line.discount_minor,
            )
        )
    subtotal = sum(line.line_total_minor for line in computed)
    if not 0 <= sale_discount_minor <= subtotal:
        raise CalculationError("Sale discount must be between 0 and the subtotal")
    taxable = subtotal - sale_discount_minor
    tax = apply_basis_points(taxable, tax_rate_bp)
    return SaleTotals(tuple(computed), subtotal, sale_discount_minor, tax, taxable + tax)
