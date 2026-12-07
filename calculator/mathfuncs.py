"""Scientific functions on ``Decimal``: trig, inverse trig, logs, powers, roots.

Python's ``math`` module works in binary floating point, which would bring back
errors such as ``sin(30°) = 0.49999999999999994``. Everything here is computed
in decimal instead, with a few more digits than the engine keeps, so that after
the engine rounds its result the familiar values come out exactly:
``sin(30°) = 0.5``, ``cos(90°) = 0``, ``tan(45°) = 1``, ``∛27 = 3``.

This module knows nothing about tokens or the UI. It raises ``DomainError``
where a function has no real value, and ``ZeroDivisionError`` for ``0`` raised
to a negative power; the engine turns both into friendly messages.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from functools import lru_cache

# Digits used inside these functions: the engine's working precision plus guard
# digits, so that its own rounding hides the last-place error of each series.
PRECISION = 72
# In radians, a remainder this much smaller than the angle itself is rounding
# noise from π, not a real offset: sin(π) is 0, not 1e-60.
_SNAP_DIGITS = 45
# Angles beyond this many digits can't be reduced meaningfully.
_MAX_ANGLE_DIGITS = 100
# The largest factorial whose result fits within the engine's exponent limit.
MAX_FACTORIAL = 3248


class DomainError(ArithmeticError):
    """The function has no real value for this input, such as ``ln(−1)``."""


def _context(precision: int = PRECISION):
    """A private context, so the caller's settings can't affect the series."""
    return localcontext(
        Context(
            prec=precision, rounding=ROUND_HALF_EVEN, Emax=999_999_999, Emin=-999_999_999
        )
    )


@lru_cache(maxsize=None)
def pi(digits: int = PRECISION) -> Decimal:
    """π to ``digits`` significant digits."""
    with _context(digits + 10):
        # The standard series from the decimal module's documentation.
        lasts, t, s, n, na, d, da = 0, Decimal(3), 3, 1, 0, 0, 24
        while s != lasts:
            lasts = s
            n, na = n + na, na + 8
            d, da = d + da, da + 32
            t = (t * n) / d
            s += t
    with _context(digits):
        return +s


@lru_cache(maxsize=None)
def e(digits: int = PRECISION) -> Decimal:
    """Euler's number to ``digits`` significant digits."""
    with _context(digits):
        return Decimal(1).exp()


# --- Trigonometry -------------------------------------------------------------


def _sin_series(x: Decimal) -> Decimal:
    """sin(x) for a small x, by its Taylor series, in the current context."""
    i, lasts, s, fact, num, sign = 1, 0, x, 1, x, 1
    while s != lasts:
        lasts = s
        i += 2
        fact *= i * (i - 1)
        num *= x * x
        sign *= -1
        s += num / fact * sign
    return s


def _cos_series(x: Decimal) -> Decimal:
    """cos(x) for a small x, by its Taylor series, in the current context."""
    i, lasts, s, fact, num, sign = 0, 0, Decimal(1), 1, Decimal(1), 1
    while s != lasts:
        lasts = s
        i += 2
        fact *= i * (i - 1)
        num *= x * x
        sign *= -1
        s += num / fact * sign
    return s


def _reduce(angle: Decimal, degrees: bool) -> tuple[int, Decimal]:
    """Split an angle into a quadrant (0 to 3) and a remainder in radians.

    The remainder is within ±45°. In degrees the split is exact, which is what
    makes ``cos(90°)`` exactly 0. In radians, a remainder that is only rounding
    noise is treated as exactly 0 for the same reason.
    """
    digits = max(angle.adjusted(), 0)
    if digits > _MAX_ANGLE_DIGITS:
        raise DomainError()
    with _context(PRECISION + digits + 5) as context:
        if degrees:
            quarter_turns = (angle / 90).to_integral_value(ROUND_HALF_EVEN)
            remainder = (angle - quarter_turns * 90) * pi(context.prec) / 180
        else:
            half_pi = pi(context.prec) / 2
            quarter_turns = (angle / half_pi).to_integral_value(ROUND_HALF_EVEN)
            remainder = angle - quarter_turns * half_pi
            noise = abs(angle) * Decimal(10) ** -_SNAP_DIGITS
            if quarter_turns != 0 and abs(remainder) < noise:
                remainder = Decimal(0)
    return int(quarter_turns) % 4, remainder


def _sin_cos(angle: Decimal, degrees: bool) -> tuple[Decimal, Decimal]:
    quadrant, remainder = _reduce(angle, degrees)
    with _context():
        if remainder.is_zero():
            sine, cosine = Decimal(0), Decimal(1)
        else:
            sine, cosine = _sin_series(remainder), _cos_series(remainder)
        # Each quarter turn rotates (sin, cos) to (cos, −sin).
        for _ in range(quadrant):
            sine, cosine = cosine, -sine
        return +sine, +cosine


def sin(angle: Decimal, degrees: bool) -> Decimal:
    return _sin_cos(angle, degrees)[0]


def cos(angle: Decimal, degrees: bool) -> Decimal:
    return _sin_cos(angle, degrees)[1]


def tan(angle: Decimal, degrees: bool) -> Decimal:
    sine, cosine = _sin_cos(angle, degrees)
    if cosine.is_zero():
        raise DomainError()  # tan(90°)
    with _context():
        return sine / cosine


def _from_radians(value: Decimal, degrees: bool) -> Decimal:
    if not degrees:
        return value
    with _context():
        return value * 180 / pi()


def _atan_radians(x: Decimal) -> Decimal:
    with _context(PRECISION + 10) as context:
        negative = x < 0
        x = abs(x)
        inverted = x > 1
        if inverted:
            x = 1 / x
        # Halve the angle three times, so the series below converges quickly.
        for _ in range(3):
            x = x / (1 + (1 + x * x).sqrt())
        total, power, n, last = x, x, 1, None
        while total != last:
            last = total
            n += 2
            power *= -x * x
            total += power / n
        result = total * 8
        if inverted:
            result = pi(context.prec) / 2 - result
        return -result if negative else +result


def atan(x: Decimal, degrees: bool) -> Decimal:
    return _from_radians(_atan_radians(x), degrees)


def _asin_radians(x: Decimal) -> Decimal:
    if abs(x) > 1:
        raise DomainError()
    with _context(PRECISION + 10) as context:
        if abs(x) == 1:
            return pi(context.prec) / 2 * x
        return _atan_radians(x / (1 - x * x).sqrt())


def asin(x: Decimal, degrees: bool) -> Decimal:
    return _from_radians(_asin_radians(x), degrees)


def acos(x: Decimal, degrees: bool) -> Decimal:
    arcsine = _asin_radians(x)
    with _context(PRECISION + 10) as context:
        return _from_radians(pi(context.prec) / 2 - arcsine, degrees)


# --- Logarithms and powers ----------------------------------------------------


def ln(x: Decimal) -> Decimal:
    if x <= 0:
        raise DomainError()
    with _context():
        return x.ln()


def log10(x: Decimal) -> Decimal:
    if x <= 0:
        raise DomainError()
    with _context():
        return x.log10()


def _is_integer(value: Decimal) -> bool:
    return value == value.to_integral_value()


def _is_odd_integer(value: Decimal) -> bool:
    """True for ±1, ±3, ±5…, read from the digits so that a huge value, such
    as 2^100000000, never has to become a Python int (which could take minutes)."""
    if not value.is_finite() or not _is_integer(value):
        return False
    digits, exponent = value.normalize().as_tuple()[1:]
    # A positive exponent means trailing zeros, so the number is even.
    return exponent == 0 and digits[-1] % 2 == 1


def power(base: Decimal, exponent: Decimal) -> Decimal:
    """``base`` raised to ``exponent``, for the cases that have a real value."""
    if base.is_zero():
        if exponent > 0:
            return Decimal(0)
        if exponent.is_zero():
            raise DomainError()  # 0⁰
        raise ZeroDivisionError()
    if base < 0 and not _is_integer(exponent):
        raise DomainError()  # Such as (−8)^0.5, which isn't a real number.
    with _context():
        return base**exponent


def root(value: Decimal, degree: Decimal) -> Decimal:
    """The ``degree``-th root of ``value``; odd roots of negatives are real."""
    if degree.is_zero():
        raise DomainError()
    if value < 0:
        if _is_odd_integer(degree):
            return -root(-value, degree)
        raise DomainError()
    with _context():
        return power(value, 1 / degree)


def factorial(n: Decimal) -> Decimal:
    if n < 0 or not _is_integer(n):
        raise DomainError()
    if n > MAX_FACTORIAL:
        # Handled by the engine as "Number too large", like any overflow.
        raise OverflowError()
    return Decimal(math.factorial(int(n)))
