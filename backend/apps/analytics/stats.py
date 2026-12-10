"""Small, dependency-free statistics helpers (exact where marks are involved)."""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Sequence

from apps.grading.numbers import display_score, fraction_to_str


def num(value: Fraction) -> dict:
    """A mark as exact string, 2-dp display string and a float for charts."""
    return {"exact": fraction_to_str(value), "display": display_score(value), "value": float(value)}


def ratio(numerator, denominator) -> dict | None:
    """``{"ratio": exact fraction string, "percent": display, "value": float}`` or None."""
    if not denominator:
        return None
    r = Fraction(numerator) / Fraction(denominator)
    return {"ratio": fraction_to_str(r), "percent": display_score(r * 100), "value": float(r)}


def median(values: Sequence):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return None
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def percentile_nearest_rank(values: Sequence, p: float):
    """Nearest-rank percentile: the ceil(p/100 * n)-th smallest value."""
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return None
    k = max(1, math.ceil(p / 100 * n))
    return ordered[min(k, n) - 1]


def mean(values: Sequence):
    return sum(values, type(values[0])(0)) / len(values) if values else None


def sample_sd(values: Sequence[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    m = sum(values) / n
    return math.sqrt(sum((v - m) ** 2 for v in values) / (n - 1))


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Pearson correlation; None when undefined (n < 2 or zero variance)."""
    n = len(xs)
    if n < 2 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / math.sqrt(sxx * syy)


def competition_ranks(scores: dict) -> dict:
    """key -> rank; equal scores share a rank and the next rank skips ("1224")."""
    ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    ranks, previous, rank = {}, None, 0
    for position, (key, score) in enumerate(ordered, start=1):
        if previous is None or score != previous:
            rank, previous = position, score
        ranks[key] = rank
    return ranks


def rounded(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)
