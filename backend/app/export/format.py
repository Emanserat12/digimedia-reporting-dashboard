"""Number and date formatting for the PDF, matching ``frontend/src/lib/format.ts`` (en-US).

Rounding is ROUND_HALF_UP on the decimal text of the value (MANIFESTO §3), so a figure reads the
same in the PDF as on the dashboard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

DASH = "\u2014"
NBSP = "\u00a0"

# Symbols the report's typeface carries. Every other currency is written as its ISO code
# ("PKR 1,234.00"), which is unambiguous and never falls back to a font the server may not have.
_SYMBOLS = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$"}

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _fixed(value: float, places: int) -> str:
    """``value`` to ``places`` decimals with thousands separators, rounded half up."""
    quantum = Decimal(1).scaleb(-places)
    rounded = Decimal(repr(float(value))).quantize(quantum, rounding=ROUND_HALF_UP)
    if rounded == 0:
        rounded = abs(rounded)  # never "-0.00"
    return f"{rounded:,.{places}f}"


@dataclass(frozen=True)
class Formatters:
    """The dashboard's ``Formatters``, for one export's currency."""

    currency_code: str | None

    def integer(self, value: float) -> str:
        return _fixed(value, 0)

    def decimal(self, value: float) -> str:
        return _fixed(value, 2)

    def percent(self, value: float) -> str:
        # Backend ratios are already x100 (CTR = clicks / impressions x 100).
        return f"{_fixed(value, 2)}%"

    def currency(self, value: float) -> str:
        text = _fixed(abs(value), 2)
        sign = "-" if value < 0 and text.strip("0.,") else ""
        return f"{sign}{self._prefix()}{text}"

    def currency_whole(self, value: float) -> str:
        text = _fixed(abs(value), 0)
        sign = "-" if value < 0 and text.strip("0,") else ""
        return f"{sign}{self._prefix()}{text}"

    def compact(self, value: float) -> str:
        """1,200 -> 1.2K, for chart axes."""
        magnitude = abs(value)
        for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if magnitude >= limit:
                text = _fixed(value / limit, 1)
                return f"{text[:-2] if text.endswith('.0') else text}{suffix}"
        return _fixed(value, 0)

    def currency_compact(self, value: float) -> str:
        if abs(value) < 1000:
            return self.currency_whole(value)
        return f"{self._prefix()}{self.compact(value)}"

    def _prefix(self) -> str:
        if not self.currency_code:
            return ""
        symbol = _SYMBOLS.get(self.currency_code)
        return symbol if symbol else f"{self.currency_code}{NBSP}"


def format_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{_MONTHS[day.month - 1]} {day.day}, {day.year}"


def format_short_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{_MONTHS[day.month - 1]} {day.day}"


def format_period(start: str, end: str) -> str:
    return format_date(start) if start == end else f"{format_short_date(start)} \u2013 {format_date(end)}"


def format_prepared(day: date) -> str:
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
    return f"{months[day.month - 1]} {day.day}, {day.year}"
