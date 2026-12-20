"""Currency exchange rates: downloading, checking, caching and describing them.

The rates are the European Central Bank's reference rates, fetched through the
free Frankfurter service (frankfurter.dev), which needs no account or key. They
are published once each working day, so they are fine for everyday sums but
are not live market prices.

Nothing here invents a rate: with no download and no cache there simply are
none, and the app says so.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Callable, Optional

from . import net
from .units import Category, Unit

RATES_URL = "https://api.frankfurter.dev/v1/latest?base=EUR"
SOURCE_NAME = "European Central Bank"
SOURCE_SHORT_NAME = "ECB"
CATEGORY_KEY = "currency"
# Downloaded at most once a day.
REFRESH_INTERVAL_SECONDS = 24 * 60 * 60
# The bank publishes on working days, so a few days' age is normal. Beyond
# this the rates are called out as possibly out of date.
STALE_AFTER_DAYS = 5

_CODE_RE = re.compile(r"^[A-Z]{3}$")

CURRENCY_NAMES = {
    "USD": "US dollar",
    "EUR": "Euro",
    "GBP": "British pound",
    "INR": "Indian rupee",
    "JPY": "Japanese yen",
    "CAD": "Canadian dollar",
    "AUD": "Australian dollar",
    "CHF": "Swiss franc",
    "CNY": "Chinese yuan",
    "BGN": "Bulgarian lev",
    "BRL": "Brazilian real",
    "CZK": "Czech koruna",
    "DKK": "Danish krone",
    "HKD": "Hong Kong dollar",
    "HUF": "Hungarian forint",
    "IDR": "Indonesian rupiah",
    "ILS": "Israeli shekel",
    "ISK": "Icelandic króna",
    "KRW": "South Korean won",
    "MXN": "Mexican peso",
    "MYR": "Malaysian ringgit",
    "NOK": "Norwegian krone",
    "NZD": "New Zealand dollar",
    "PHP": "Philippine peso",
    "PLN": "Polish złoty",
    "RON": "Romanian leu",
    "SEK": "Swedish krona",
    "SGD": "Singapore dollar",
    "THB": "Thai baht",
    "TRY": "Turkish lira",
    "ZAR": "South African rand",
}
# Listed first in the picker, in this order.
_COMMON = ("USD", "EUR", "GBP", "INR", "JPY", "CAD", "AUD", "CHF", "CNY")
# Currencies normally written without decimals; the rest are shown with two.
_NO_DECIMALS = {"JPY", "KRW", "HUF", "IDR", "ISK"}


@dataclass(frozen=True)
class Rates:
    base: str  # The currency every rate is quoted against.
    day: date  # The day the bank published them.
    rates: dict[str, Decimal]  # Units of each currency per one of ``base``.
    fetched: float  # When they were downloaded, in seconds since 1970.


def parse(data: object, fetched: Optional[float] = None) -> Optional[Rates]:
    """Check a downloaded or cached document; None unless every part is sound."""
    if not isinstance(data, dict):
        return None
    base, day_text, raw = data.get("base"), data.get("date"), data.get("rates")
    if not isinstance(base, str) or not _CODE_RE.match(base):
        return None
    if not isinstance(day_text, str) or not isinstance(raw, dict):
        return None
    try:
        day = date.fromisoformat(day_text)
    except ValueError:
        return None
    rates = {base: Decimal(1)}
    for code, value in raw.items():
        if not isinstance(code, str) or not _CODE_RE.match(code):
            return None
        if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
            return None  # Floats are refused: they would bring rounding noise.
        try:
            rate = Decimal(value)
        except InvalidOperation:
            return None
        if not rate.is_finite() or rate <= 0:
            return None
        rates[code] = rate
    if len(rates) < 2:
        return None
    when = data.get("fetched", fetched)
    if isinstance(when, bool) or not isinstance(when, (int, float, Decimal)):
        # A saved copy without its time counts as old, so it gets refreshed.
        when = 0.0 if fetched is None else fetched
    return Rates(base, day, rates, float(when))


def download(fetch: Callable[[str], object] = net.fetch_json) -> Rates:
    """Download today's rates. Raises ``net.NetworkError`` on any failure."""
    rates = parse(fetch(RATES_URL), fetched=time.time())
    if rates is None:
        raise net.NetworkError("The exchange rates weren't in the expected form")
    return rates


def needs_refresh(rates: Optional[Rates], now: Optional[float] = None) -> bool:
    """True if there are no rates, or the last download was over a day ago."""
    if rates is None:
        return True
    now = time.time() if now is None else now
    return not 0 <= now - rates.fetched < REFRESH_INTERVAL_SECONDS


def age_in_days(rates: Rates, today: Optional[date] = None) -> int:
    """How many days ago the bank published the rates."""
    return ((today or date.today()) - rates.day).days


def is_stale(rates: Optional[Rates], today: Optional[date] = None) -> bool:
    """True when there are no rates, or they may be out of date."""
    return rates is None or age_in_days(rates, today) > STALE_AFTER_DAYS


def _days(count: int) -> str:
    return f"{count} day{'' if count == 1 else 's'} old"


def describe(rates: Optional[Rates], today: Optional[date] = None) -> str:
    """The line shown under a currency conversion: date, source, and a plain
    warning when the rates are old or missing."""
    if rates is None:
        return "No exchange rates yet. Press Refresh while online."
    day = f"{rates.day.day} {rates.day:%B %Y}"
    if is_stale(rates, today):
        return f"Rates from {day} ({_days(age_in_days(rates, today))}) may be out of date"
    return f"Rates from {day}, {SOURCE_NAME}"


def short_description(rates: Rates, today: Optional[date] = None) -> str:
    """Where and when the rates are from, short enough to share a line with
    the rate itself: "ECB, 13 Nov 2026", or their age when out of date."""
    if is_stale(rates, today):
        return _days(age_in_days(rates, today))
    return f"{SOURCE_SHORT_NAME}, {rates.day.day} {rates.day:%b %Y}"


def category(rates: Optional[Rates]) -> Category:
    """The Currency category for the Convert view.

    Without rates it still lists the common currencies, so the view has
    something to show, but the caller must not convert with them.
    """
    codes = sorted(rates.rates) if rates is not None else list(_COMMON)
    ordered = [code for code in _COMMON if code in codes]
    ordered += [code for code in codes if code not in _COMMON]
    units = []
    with localcontext(Context(prec=60)):
        for code in ordered:
            # The base unit is one of the base currency.
            factor = 1 / rates.rates[code] if rates is not None else Decimal(1)
            units.append(
                Unit(
                    key=code,
                    symbol=code,
                    name=CURRENCY_NAMES.get(code, code),
                    factor=factor,
                    aliases=(code.lower(),),
                    places=0 if code in _NO_DECIMALS else 2,
                )
            )
    default_from = "USD" if "USD" in ordered else ordered[0]
    default_to = "EUR" if "EUR" in ordered else ordered[-1]
    return Category(CATEGORY_KEY, "Currency", tuple(units), default_from, default_to)


class RatesStore:
    """The rates last downloaded, kept on disk so they work offline."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.rates: Optional[Rates] = self._load()

    def _load(self) -> Optional[Rates]:
        try:
            # Rates are stored as text, so that they come back exactly.
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return parse(data)

    def save(self, rates: Rates) -> None:
        """Keep these rates. A failed write only means no cache for next time."""
        self.rates = rates
        payload = json.dumps(
            {
                "source": SOURCE_NAME,
                "base": rates.base,
                "date": rates.day.isoformat(),
                "fetched": rates.fetched,
                "rates": {
                    code: str(rate)
                    for code, rate in sorted(rates.rates.items())
                    if code != rates.base
                },
            },
            indent=2,
        )
        temporary_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_path = tempfile.mkstemp(
                dir=self.path.parent, prefix=".rates-", suffix=".tmp"
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(payload)
            os.replace(temporary_path, self.path)
        except OSError:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass
