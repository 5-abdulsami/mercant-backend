from __future__ import annotations

import pytest

from app.core.money import (
    MoneyFormatError,
    apply_basis_points,
    format_minor,
    parse_major_to_minor,
    round_half_up_div,
)
from app.domains.sales.calculations import CalculationError, LineInput, compute_totals


@pytest.mark.parametrize(
    ("num", "den", "expected"),
    [(10, 4, 3), (9, 4, 2), (5, 10, 1), (4, 10, 0), (0, 3, 0), (15, 10, 2), (25, 10, 3)],
)
def test_round_half_up(num: int, den: int, expected: int) -> None:
    assert round_half_up_div(num, den) == expected


def test_round_half_up_rejects_negative() -> None:
    with pytest.raises(ValueError, match="expects"):
        round_half_up_div(-1, 2)


def test_basis_points_tax_rounding() -> None:
    # 17% of 99.99 PKR (9999 paisa) = 1699.83 -> 1700
    assert apply_basis_points(9999, 1700) == 1700
    # exact half rounds up: 50 * 1% = 0.5 -> 1
    assert apply_basis_points(50, 100) == 1


@pytest.mark.parametrize(
    ("raw", "currency", "expected"),
    [
        ("1250", "PKR", 125000),
        ("1250.5", "PKR", 125050),
        ("1,250.05", "PKR", 125005),
        (" 0.01 ", "USD", 1),
        ("1.234", "KWD", 1234),
        ("500", "JPY", 500),
    ],
)
def test_parse_major_to_minor(raw: str, currency: str, expected: int) -> None:
    assert parse_major_to_minor(raw, currency) == expected


@pytest.mark.parametrize("raw", ["", "abc", "1.234", "-5", "1e3", "12.3.4"])
def test_parse_major_rejects(raw: str) -> None:
    with pytest.raises(MoneyFormatError):
        parse_major_to_minor(raw, "PKR")


def test_format_minor() -> None:
    assert format_minor(125050, "PKR") == "1250.50"
    assert format_minor(-5, "PKR") == "-0.05"
    assert format_minor(500, "JPY") == "500"


def test_totals_with_line_and_sale_discounts_and_tax() -> None:
    totals = compute_totals(
        [LineInput(45000, 2, 5000), LineInput(9999, 1)],
        sale_discount_minor=999,
        tax_rate_bp=1700,
    )
    assert [line.line_total_minor for line in totals.lines] == [85000, 9999]
    assert totals.subtotal_minor == 94999
    assert totals.discount_minor == 999
    # taxable 94000 * 17% = 15980
    assert totals.tax_minor == 15980
    assert totals.total_minor == 94000 + 15980


def test_totals_without_tax() -> None:
    totals = compute_totals([LineInput(100, 3)])
    assert (totals.subtotal_minor, totals.tax_minor, totals.total_minor) == (300, 0, 300)


@pytest.mark.parametrize(
    ("lines", "sale_discount"),
    [
        ([], 0),
        ([LineInput(100, 0)], 0),
        ([LineInput(100, 1, 101)], 0),
        ([LineInput(100, 1)], 101),
        ([LineInput(-1, 1)], 0),
    ],
)
def test_totals_reject_invalid(lines: list[LineInput], sale_discount: int) -> None:
    with pytest.raises(CalculationError):
        compute_totals(lines, sale_discount_minor=sale_discount)
