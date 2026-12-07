"""Number formats: how digits are grouped and which decimal separator is used.

The engine always works in one canonical form, ``1,234.5``. These helpers
convert what it produces for display, and what the user pastes back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# A narrow no-break space: groups digits without letting a number wrap.
_THIN_SPACE = " "
_SPECIAL_SPACES = ("\u00a0", _THIN_SPACE, "\u2009")
_SPACE_BETWEEN_DIGITS = re.compile(r"(?<=\d) (?=\d)")
_NOT_A_GROUP_POINT = re.compile(r"\.(?!\d{3}(?!\d))")


@dataclass(frozen=True)
class NumberFormat:
    key: str  # As stored in the settings.
    label: str  # As shown in the Settings window.
    group: str  # Thousands separator; empty for none.
    decimal: str  # Decimal separator.


FORMATS = (
    NumberFormat("comma-dot", "1,234.5", ",", "."),
    NumberFormat("dot-comma", "1.234,5", ".", ","),
    NumberFormat("space-comma", "1 234,5", _THIN_SPACE, ","),
    NumberFormat("plain", "1234.5", "", "."),
)
DEFAULT_FORMAT = FORMATS[0]
_BY_KEY = {number_format.key: number_format for number_format in FORMATS}


def format_for(key: object) -> NumberFormat:
    """The format with this settings key, or the default if unknown."""
    return _BY_KEY.get(str(key), DEFAULT_FORMAT)


def localize(text: str, number_format: NumberFormat) -> str:
    """Rewrite canonical text, such as ``1,250 × 1.08``, in the given format.

    Only the two separator characters change, so this is safe for whole
    expressions: nothing else the engine writes contains a comma or a point.
    """
    if number_format is DEFAULT_FORMAT:
        return text
    return text.translate(
        str.maketrans({",": number_format.group, ".": number_format.decimal})
    )


def to_canonical(text: str, number_format: NumberFormat) -> str:
    """Rewrite text typed or pasted in the given format into canonical form.

    Text that is clearly in the other convention is left alone: with a decimal
    comma chosen, ``1,234.5`` still means what it says, because its last
    separator is a point.
    """
    for space in _SPECIAL_SPACES:
        text = text.replace(space, "")  # These only ever group digits.
    if number_format.group == _THIN_SPACE:
        # An ordinary space between two digits is a typed group separator.
        text = _SPACE_BETWEEN_DIGITS.sub("", text)
    if number_format.decimal == ".":
        return text
    last_comma, last_point = text.rfind(","), text.rfind(".")
    if last_comma != -1 and last_point > last_comma:
        return text  # Both present, ending in a point: already canonical.
    if last_comma == -1 and last_point != -1:
        # Only points. They group thousands only if the format groups with a
        # point and every point is followed by exactly three digits, as in
        # 1.234.567. Otherwise, as in 3.14, the point is a decimal point.
        grouping = number_format.group == "." and not _NOT_A_GROUP_POINT.search(text)
        if not grouping:
            return text
    return text.replace(".", "").replace(",", ".")
