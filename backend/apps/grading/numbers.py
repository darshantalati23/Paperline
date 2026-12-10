"""
Exact numbers for grading.

All marks, parameters and numeric answers are handled as
``fractions.Fraction`` so that e.g. GATE-style −1/3 penalties add up exactly.
Values travel through JSON as *strings* ("4", "-1", "0.25", "1/3") to avoid
binary floating point entirely.

Display policy (documented in docs/GRADING.md): scores are rounded only for
display, to 2 decimal places using ROUND_HALF_UP, with trailing zeros removed.
Totals are summed exactly first and rounded once.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

NumberLike = str | int | Fraction | Decimal


class NumberFormatError(ValueError):
    pass


def parse_number(value: NumberLike, *, allow_fraction: bool = True) -> Fraction:
    """Parse "4", "-1.5", "1/3", 2, Decimal("0.1") into an exact Fraction.

    Floats are rejected on purpose: they cannot represent most decimals exactly.
    """
    if isinstance(value, bool):
        raise NumberFormatError("Booleans are not numbers.")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise NumberFormatError("Number must be finite.")
        return Fraction(value)
    if isinstance(value, float):
        raise NumberFormatError("Use a string such as \"0.25\" instead of a floating-point number.")
    if not isinstance(value, str):
        raise NumberFormatError("Expected a number written as a string.")
    text = value.strip()
    if not text:
        raise NumberFormatError("Empty number.")
    if "/" in text:
        if not allow_fraction:
            raise NumberFormatError("Fractions are not allowed here.")
        num, _, den = text.partition("/")
        try:
            numerator = Decimal(num.strip())
            denominator = Decimal(den.strip())
        except InvalidOperation as exc:
            raise NumberFormatError(f"Invalid fraction: {value!r}") from exc
        if denominator == 0:
            raise NumberFormatError("Division by zero in fraction.")
        return Fraction(numerator) / Fraction(denominator)
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise NumberFormatError(f"Invalid number: {value!r}") from exc
    if not dec.is_finite():
        raise NumberFormatError("Number must be finite.")
    return Fraction(dec)


def fraction_to_str(value: Fraction) -> str:
    """Exact, lossless string: integers as "4", others as "p/q" (e.g. "-1/3")."""
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def to_decimal(value: Fraction, places: int = 4) -> Decimal:
    """Fixed-point Decimal for storage/sorting (half-up)."""
    quantum = Decimal(1).scaleb(-places)
    return (Decimal(value.numerator) / Decimal(value.denominator)).quantize(quantum, rounding=ROUND_HALF_UP)


def display_score(value: Fraction | Decimal | str | int) -> str:
    """Round for display: 2 dp, half-up, trailing zeros removed ("4", "1.33", "-0.67")."""
    frac = parse_number(value) if not isinstance(value, Fraction) else value
    dec = to_decimal(frac, 2)
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text
