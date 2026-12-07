"""Units and conversion between them, in exact decimal arithmetic.

Every unit is defined by its official relation to its category's base unit:
an inch is exactly 0.0254 m, a pound exactly 0.45359237 kg. Where a definition
is a fraction, such as km/h = 1000/3600 m/s, it is kept to far more digits
than are ever shown, so that 36 km/h comes out as exactly 10 m/s.

Currency is a category too, but its units come from downloaded exchange rates;
see ``calculator.rates``. This module knows nothing about the UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Context, Decimal, DecimalException, localcontext
from typing import Optional

from . import mathfuncs

# Working precision, and the digits a result is rounded to, as in the engine.
_WORKING_DIGITS = 60
_RESULT_DIGITS = 34
# Significant digits shown for a converted value.
DISPLAY_DIGITS = 10


class ConversionError(ArithmeticError):
    """The value can't be converted, such as 0 L/100 km to miles per gallon."""

    def __init__(self, message: str = "Can't convert this value"):
        super().__init__(message)
        self.message = message


def _exact(text: str) -> Decimal:
    return Decimal(text)


def _ratio(numerator: str, denominator: str) -> Decimal:
    """A definition that is a fraction, to working precision."""
    with localcontext(Context(prec=_WORKING_DIGITS)):
        return Decimal(numerator) / Decimal(denominator)


@dataclass(frozen=True)
class Unit:
    key: str  # Stable name, used in the settings.
    symbol: str  # As shown after a value: "km".
    name: str  # As shown in the picker: "Kilometres".
    factor: Decimal  # Multiply by this to get the category's base unit.
    offset: Decimal = Decimal(0)  # Added before multiplying: temperatures.
    inverse: bool = False  # Base = factor ÷ value: litres per 100 km.
    aliases: tuple[str, ...] = ()  # Other words the search should find it by.
    # Decimal places to show, where a unit has a convention: money. None
    # shows as many significant digits as any other converted value.
    places: Optional[int] = None

    @property
    def label(self) -> str:
        return f"{self.name} ({self.symbol})"


@dataclass(frozen=True)
class Category:
    key: str
    name: str
    units: tuple[Unit, ...]  # Common units first.
    default_from: str
    default_to: str
    note: str = ""  # Shown under the result, where a definition needs saying.
    # Values whose base unit is below this don't exist, with what to say.
    lowest_base: Optional[Decimal] = None
    below_lowest: str = "Can't convert this value"
    _by_key: dict = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._by_key.update({unit.key: unit for unit in self.units})

    def unit(self, key: object) -> Optional[Unit]:
        return self._by_key.get(key)


def _unit(key, symbol, name, factor, *aliases, offset="0", inverse=False) -> Unit:
    if not isinstance(factor, Decimal):
        factor = _exact(factor)
    return Unit(key, symbol, name, factor, _exact(offset), inverse, tuple(aliases))


_LENGTH = Category(
    "length",
    "Length",
    (
        _unit("m", "m", "Metres", "1", "meter", "meters", "metre"),
        _unit("km", "km", "Kilometres", "1000", "kilometer", "kilometers"),
        _unit("cm", "cm", "Centimetres", "0.01", "centimeter", "centimeters"),
        _unit("mm", "mm", "Millimetres", "0.001", "millimeter", "millimeters"),
        _unit("mi", "mi", "Miles", "1609.344", "mile"),
        _unit("ft", "ft", "Feet", "0.3048", "foot"),
        _unit("in", "in", "Inches", "0.0254", "inch"),
        _unit("yd", "yd", "Yards", "0.9144", "yard"),
        _unit("nmi", "nmi", "Nautical miles", "1852", "nautical mile"),
        _unit("um", "µm", "Micrometres", "0.000001", "micrometer", "micron", "microns", "um"),
        _unit("nm", "nm", "Nanometres", "0.000000001", "nanometer", "nanometers"),
    ),
    "mi",
    "km",
)

_AREA = Category(
    "area",
    "Area",
    (
        _unit("m2", "m²", "Square metres", "1", "m2", "sq m", "square meters"),
        _unit("km2", "km²", "Square kilometres", "1000000", "km2", "sq km"),
        _unit("ha", "ha", "Hectares", "10000", "hectare"),
        _unit("ft2", "ft²", "Square feet", "0.09290304", "ft2", "sq ft", "square foot"),
        _unit("acre", "ac", "Acres", "4046.8564224", "acre"),
        _unit("mi2", "mi²", "Square miles", "2589988.110336", "mi2", "sq mi"),
        _unit("cm2", "cm²", "Square centimetres", "0.0001", "cm2", "sq cm"),
        _unit("mm2", "mm²", "Square millimetres", "0.000001", "mm2", "sq mm"),
        _unit("in2", "in²", "Square inches", "0.00064516", "in2", "sq in"),
        _unit("yd2", "yd²", "Square yards", "0.83612736", "yd2", "sq yd"),
    ),
    "ft2",
    "m2",
)

_VOLUME = Category(
    "volume",
    "Volume",
    (
        _unit("l", "L", "Litres", "1", "liter", "liters", "litre"),
        _unit("ml", "mL", "Millilitres", "0.001", "milliliter", "milliliters"),
        _unit("m3", "m³", "Cubic metres", "1000", "m3", "cubic meters"),
        _unit("gal_us", "gal", "Gallons (US)", "3.785411784", "gallon"),
        _unit("cup_us", "cup", "Cups (US)", "0.2365882365"),
        _unit("floz_us", "fl oz", "Fluid ounces (US)", "0.0295735295625", "ounce"),
        _unit("tbsp_us", "tbsp", "Tablespoons (US)", "0.01478676478125", "tablespoon"),
        _unit("tsp_us", "tsp", "Teaspoons (US)", "0.00492892159375", "teaspoon"),
        _unit("pt_us", "pt", "Pints (US)", "0.473176473", "pint"),
        _unit("qt_us", "qt", "Quarts (US)", "0.946352946", "quart"),
        _unit("gal_uk", "gal UK", "Gallons (UK)", "4.54609", "imperial gallon"),
        _unit("pt_uk", "pt UK", "Pints (UK)", "0.56826125", "imperial pint"),
        _unit("floz_uk", "fl oz UK", "Fluid ounces (UK)", "0.0284130625", "imperial"),
        _unit("cm3", "cm³", "Cubic centimetres", "0.001", "cm3", "cc"),
        _unit("in3", "in³", "Cubic inches", "0.016387064", "in3"),
        _unit("ft3", "ft³", "Cubic feet", "28.316846592", "ft3"),
    ),
    "gal_us",
    "l",
)

_MASS = Category(
    "mass",
    "Weight",
    (
        _unit("kg", "kg", "Kilograms", "1", "kilo", "kilos"),
        _unit("g", "g", "Grams", "0.001", "gramme"),
        _unit("lb", "lb", "Pounds", "0.45359237", "lbs", "pound"),
        _unit("oz", "oz", "Ounces", "0.028349523125", "ounce"),
        _unit("mg", "mg", "Milligrams", "0.000001"),
        _unit("t", "t", "Tonnes", "1000", "metric ton", "tonne"),
        _unit("st", "st", "Stone", "6.35029318", "stones"),
        _unit("ton_us", "ton", "Tons (US)", "907.18474", "short ton"),
        _unit("ton_uk", "ton UK", "Tons (UK)", "1016.0469088", "long ton"),
    ),
    "lb",
    "kg",
)

_TEMPERATURE = Category(
    "temperature",
    "Temperature",
    (
        # Base is the kelvin: K = (value + offset) × factor.
        _unit("c", "°C", "Celsius", "1", "centigrade", "c", offset="273.15"),
        _unit("f", "°F", "Fahrenheit", _ratio("5", "9"), "f", offset="459.67"),
        _unit("k", "K", "Kelvin", "1", "k"),
    ),
    "c",
    "f",
    lowest_base=Decimal(0),
    below_lowest="Below absolute zero",
)

_SPEED = Category(
    "speed",
    "Speed",
    (
        _unit("kmh", "km/h", "Kilometres per hour", _ratio("1000", "3600"), "kph"),
        _unit("mph", "mph", "Miles per hour", "0.44704"),
        _unit("ms", "m/s", "Metres per second", "1", "mps"),
        _unit("kn", "kn", "Knots", _ratio("1852", "3600"), "knot"),
        _unit("fts", "ft/s", "Feet per second", "0.3048", "fps"),
    ),
    "mph",
    "kmh",
)

_TIME = Category(
    "time",
    "Time",
    (
        _unit("s", "s", "Seconds", "1", "sec", "secs"),
        _unit("min", "min", "Minutes", "60", "mins"),
        _unit("h", "h", "Hours", "3600", "hr", "hrs"),
        _unit("d", "d", "Days", "86400", "day"),
        _unit("wk", "wk", "Weeks", "604800", "week"),
        _unit("yr", "yr", "Years", "31557600", "year"),
        _unit("ms", "ms", "Milliseconds", "0.001"),
        _unit("us", "µs", "Microseconds", "0.000001", "us"),
        _unit("ns", "ns", "Nanoseconds", "0.000000001"),
    ),
    "h",
    "min",
    note="A year here is 365.25 days.",
)

_DATA = Category(
    "data",
    "Data",
    (
        # Base is the bit.
        _unit("mb", "MB", "Megabytes, 1000²", "8000000", "megabyte"),
        _unit("gb", "GB", "Gigabytes, 1000³", "8000000000", "gigabyte"),
        _unit("tb", "TB", "Terabytes, 1000⁴", "8000000000000", "terabyte"),
        _unit("kb", "kB", "Kilobytes, 1000", "8000", "kilobyte"),
        _unit("byte", "B", "Bytes", "8", "byte"),
        _unit("bit", "bit", "Bits", "1"),
        _unit("mib", "MiB", "Mebibytes, 1024²", "8388608", "mebibyte"),
        _unit("gib", "GiB", "Gibibytes, 1024³", "8589934592", "gibibyte"),
        _unit("tib", "TiB", "Tebibytes, 1024⁴", "8796093022208", "tebibyte"),
        _unit("kib", "KiB", "Kibibytes, 1024", "8192", "kibibyte"),
        _unit("kbit", "kbit", "Kilobits", "1000", "kilobit"),
        _unit("mbit", "Mbit", "Megabits", "1000000", "megabit"),
        _unit("gbit", "Gbit", "Gigabits", "1000000000", "gigabit"),
    ),
    "gb",
    "gib",
    note="kB, MB and GB count in 1000s; KiB, MiB and GiB in 1024s.",
)

_PRESSURE = Category(
    "pressure",
    "Pressure",
    (
        _unit("bar", "bar", "Bar", "100000"),
        _unit("psi", "psi", "Pounds per square inch", _ratio("4.4482216152605", "0.00064516")),
        _unit("kpa", "kPa", "Kilopascals", "1000", "kilopascal"),
        _unit("atm", "atm", "Atmospheres", "101325", "atmosphere"),
        _unit("pa", "Pa", "Pascals", "1", "pascal"),
        _unit("hpa", "hPa", "Hectopascals", "100", "millibar", "mbar"),
        _unit("mmhg", "mmHg", "Millimetres of mercury", "133.322387415"),
        _unit("torr", "Torr", "Torr", _ratio("101325", "760")),
    ),
    "psi",
    "bar",
)

_ENERGY = Category(
    "energy",
    "Energy",
    (
        _unit("j", "J", "Joules", "1", "joule"),
        _unit("kj", "kJ", "Kilojoules", "1000", "kilojoule"),
        _unit("kcal", "kcal", "Kilocalories", "4184", "calories", "food calories"),
        _unit("cal", "cal", "Calories (small)", "4.184"),
        _unit("kwh", "kWh", "Kilowatt-hours", "3600000", "kilowatt hour"),
        _unit("wh", "Wh", "Watt-hours", "3600", "watt hour"),
        _unit("btu", "BTU", "British thermal units", "1055.05585262"),
        _unit("ftlbf", "ft·lbf", "Foot-pounds", "1.3558179483314004", "foot pound"),
        _unit("ev", "eV", "Electronvolts", "0.0000000000000000001602176634"),
    ),
    "kcal",
    "kj",
)

_POWER = Category(
    "power",
    "Power",
    (
        _unit("w", "W", "Watts", "1", "watt"),
        _unit("kw", "kW", "Kilowatts", "1000", "kilowatt"),
        _unit("hp", "hp", "Horsepower", "745.69987158227022", "mechanical"),
        _unit("ps", "PS", "Metric horsepower", "735.49875", "cv", "pferdestärke"),
        _unit("mw", "MW", "Megawatts", "1000000", "megawatt"),
        _unit("btuh", "BTU/h", "BTU per hour", _ratio("1055.05585262", "3600")),
    ),
    "hp",
    "kw",
)

_ANGLE = Category(
    "angle",
    "Angle",
    (
        # Base is the degree.
        _unit("deg", "°", "Degrees", "1", "degree", "deg"),
        _unit("rad", "rad", "Radians", _ratio("180", str(mathfuncs.pi(70))), "radian"),
        _unit("grad", "gon", "Gradians", "0.9", "grad", "gradian"),
        _unit("turn", "turn", "Turns", "360", "revolution", "rev"),
        _unit("arcmin", "′", "Arcminutes", _ratio("1", "60"), "minute of arc"),
        _unit("arcsec", "″", "Arcseconds", _ratio("1", "3600"), "second of arc"),
    ),
    "deg",
    "rad",
)

_FUEL = Category(
    "fuel",
    "Fuel economy",
    (
        # Base is kilometres per litre; litres per 100 km runs the other way.
        _unit("l100km", "L/100 km", "Litres per 100 km", "100", inverse=True),
        _unit("mpg_us", "mpg", "Miles per gallon (US)", _ratio("1.609344", "3.785411784")),
        _unit("mpg_uk", "mpg UK", "Miles per gallon (UK)", _ratio("1.609344", "4.54609")),
        _unit("kml", "km/L", "Kilometres per litre", "1"),
    ),
    "mpg_us",
    "l100km",
    lowest_base=Decimal(0),  # A negative distance per litre means nothing.
)

CATEGORIES: tuple[Category, ...] = (
    _LENGTH,
    _AREA,
    _VOLUME,
    _MASS,
    _TEMPERATURE,
    _SPEED,
    _TIME,
    _DATA,
    _PRESSURE,
    _ENERGY,
    _POWER,
    _ANGLE,
    _FUEL,
)
_CATEGORY_BY_KEY = {category.key: category for category in CATEGORIES}


def category(key: object) -> Optional[Category]:
    return _CATEGORY_BY_KEY.get(key)


def convert(
    value: Decimal, source: Unit, target: Unit, category: Optional[Category] = None
) -> Decimal:
    """Convert ``value`` between two units of the same category.

    Raises ``ConversionError`` where there is no answer: zero in a unit that
    runs the other way, a value the category can't have (such as below
    absolute zero), or a result too large to show.
    """
    context = Context(prec=_WORKING_DIGITS, rounding=ROUND_HALF_EVEN)
    try:
        with localcontext(context):
            if source.inverse:
                base = source.factor / value
            else:
                base = (value + source.offset) * source.factor
            lowest = category.lowest_base if category is not None else None
            if lowest is not None and base < lowest:
                raise ConversionError(category.below_lowest)
            if target.inverse:
                result = target.factor / base
            else:
                result = base / target.factor - target.offset
        with localcontext(Context(prec=_RESULT_DIGITS)):
            rounded = (+result).normalize()
    except (DecimalException, ZeroDivisionError) as error:
        raise ConversionError() from error
    if rounded.is_zero():
        return Decimal(0)
    if abs(rounded.adjusted()) > 9999:
        raise ConversionError()
    return rounded


def round_for_display(value: Decimal) -> Decimal:
    """Round to the significant digits a converted value is shown with."""
    with localcontext(Context(prec=DISPLAY_DIGITS)):
        return (+value).normalize() if not value.is_zero() else Decimal(0)


def search(units: tuple[Unit, ...], query: str) -> list[Unit]:
    """Units whose name, symbol or other names contain the search text.

    An exact symbol comes first ("mi" is miles before millimetres), then
    matches at the start of a word, then the rest, each in the usual order.
    """
    needle = query.strip().lower()
    if not needle:
        return list(units)
    exact, starts, contains = [], [], []
    for unit in units:
        words = [unit.name.lower(), unit.symbol.lower(), unit.key.lower(), *unit.aliases]
        if needle in (unit.symbol.lower(), unit.key.lower()):
            exact.append(unit)
        elif any(word.startswith(needle) or f" {needle}" in word for word in words):
            starts.append(unit)
        elif any(needle in word for word in words):
            contains.append(unit)
    return exact + starts + contains
