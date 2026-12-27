"""Calendar arithmetic. Pure."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta

UNITS = ("days", "weeks", "months", "years")


def is_month_end(day: date) -> bool:
    return day.day == monthrange(day.year, day.month)[1]


def shift(day: date, n: int, unit: str) -> date:
    """``day`` moved by ``n`` units. A month-end stays a month-end."""
    if unit == "days":
        return day + timedelta(days=n)
    if unit == "weeks":
        return day + timedelta(weeks=n)
    months = n * 12 if unit == "years" else n
    year, month0 = divmod(day.year * 12 + day.month - 1 + months, 12)
    last = monthrange(year, month0 + 1)[1]
    return date(year, month0 + 1, last if is_month_end(day) else min(day.day, last))


def next_in_rhythm(anchor: date, n: int, unit: str, after: date) -> date:
    """The first ``anchor + k*n`` after ``after``, always counted from the anchor."""
    k = 1
    while (candidate := shift(anchor, k * n, unit)) <= after:
        k += 1
    return candidate
