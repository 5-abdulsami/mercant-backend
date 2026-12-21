"""Money helpers. Money is always an integer number of minor units (paisa, cents).

Floating point is never used for money. The single rounding rule for the platform is
**round half up** (away from zero for non-negative amounts), applied once, at the point a
fractional minor unit would appear (tax). See docs/adr/004-database-and-money-representation.md.
"""

from __future__ import annotations

import re

# ISO 4217 code -> number of minor-unit digits. Extend deliberately (and test) when needed.
CURRENCY_MINOR_DIGITS: dict[str, int] = {
    "PKR": 2,
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "AED": 2,
    "SAR": 2,
    "QAR": 2,
    "INR": 2,
    "BDT": 2,
    "LKR": 2,
    "CAD": 2,
    "AUD": 2,
    "OMR": 3,
    "KWD": 3,
    "BHD": 3,
    "JPY": 0,
}

_MAJOR_AMOUNT = re.compile(r"^\s*(?P<int>\d{1,15})(?:\.(?P<frac>\d+))?\s*$")


class MoneyFormatError(ValueError):
    pass


def minor_digits(currency: str) -> int:
    try:
        return CURRENCY_MINOR_DIGITS[currency]
    except KeyError as exc:
        raise MoneyFormatError(f"Unsupported currency: {currency}") from exc


def round_half_up_div(numerator: int, denominator: int) -> int:
    """Integer division rounding half up. Both arguments must be non-negative."""
    if numerator < 0 or denominator <= 0:
        raise ValueError("round_half_up_div expects numerator >= 0 and denominator > 0")
    quotient, remainder = divmod(numerator, denominator)
    return quotient + (1 if remainder * 2 >= denominator else 0)


def apply_basis_points(amount_minor: int, basis_points: int) -> int:
    """amount * bp / 10000, rounded half up (e.g. tax of 17% = 1700 bp)."""
    return round_half_up_div(amount_minor * basis_points, 10_000)


def parse_major_to_minor(value: str, currency: str) -> int:
    """Parse a human amount like "1250.5" into minor units without floats.

    More fractional digits than the currency allows is an error (no silent rounding).
    """
    digits = minor_digits(currency)
    match = _MAJOR_AMOUNT.match(value.replace(",", ""))
    if not match:
        raise MoneyFormatError(f"Invalid amount: {value!r}")
    frac = match.group("frac") or ""
    if len(frac) > digits:
        raise MoneyFormatError(f"Too many decimal places for {currency}: {value!r}")
    scale = int(10**digits)
    return int(match.group("int")) * scale + int(frac.ljust(digits, "0") or "0")


def format_minor(amount_minor: int, currency: str) -> str:
    """Plain machine-friendly major-unit string, e.g. 125050 PKR -> "1250.50" (exports)."""
    digits = minor_digits(currency)
    sign = "-" if amount_minor < 0 else ""
    whole, frac = divmod(abs(amount_minor), 10**digits)
    return f"{sign}{whole}.{frac:0{digits}d}" if digits else f"{sign}{whole}"
