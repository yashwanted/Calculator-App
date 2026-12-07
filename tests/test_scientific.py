"""Tests for scientific maths: functions, powers, constants and their keys."""

import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from calculator import mathfuncs, numfmt  # noqa: E402
from calculator.engine import (  # noqa: E402
    DEGREES,
    RADIANS,
    TOO_LARGE_MESSAGE,
    UNDEFINED_MESSAGE,
    Calculator,
    DivideByZeroError,
    DomainError,
    InvalidInputError,
    NumberTooLargeError,
    evaluate,
    format_number,
)


def press(calculator: Calculator, keys: str) -> Calculator:
    """Press space-separated keys; digit groups like "12.5" are typed in order."""
    for key in keys.split():
        if key[0].isdigit() or (key[0] == "." and len(key) > 1):
            for char in key:
                calculator.press(char)
        else:
            calculator.press(key)
    return calculator


def shown(keys: str, mode: str = DEGREES) -> str:
    calculator = Calculator()
    calculator.angle_mode = mode
    return press(calculator, keys).display


# --- Values that must come out clean -------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("sin(30)", "0.5"),
        ("cos(60)", "0.5"),
        ("cos(90)", "0"),
        ("sin(180)", "0"),
        ("sin(-30)", "-0.5"),
        ("sin(390)", "0.5"),
        ("tan(45)", "1"),
        ("tan(0)", "0"),
        ("tan(135)", "-1"),
        ("asin(0.5)", "30"),
        ("acos(0.5)", "60"),
        ("acos(1)", "0"),
        ("acos(0)", "90"),
        ("atan(1)", "45"),
        ("sin⁻¹(1)", "90"),
        ("log(1000)", "3"),
        ("log(0.01)", "-2"),
        ("ln(e)", "1"),
        ("ln(1)", "0"),
        ("ln(e^5)", "5"),
        ("2^10", "1024"),
        ("2**10", "1024"),
        ("2^0.5 × 2^0.5", "2"),
        ("4^0.5", "2"),
        ("2^-2", "0.25"),
        ("10^-3", "0.001"),
        ("(-2)^3", "-8"),
        ("∛27", "3"),
        ("cbrt(-8)", "-2"),
        ("5!", "120"),
        ("0!", "1"),
        ("3!!", "720"),
        ("sin(30)^2 + cos(30)^2", "1"),
        ("√2 × √2", "2"),
    ],
)
def test_clean_values_in_degrees(text, expected):
    assert evaluate(text) == Decimal(expected)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("sin(pi)", "0"),
        ("sin(π/2)", "1"),
        ("cos(π)", "-1"),
        ("cos(π/2)", "0"),
        ("cos(2π)", "1"),
        ("tan(π/4)", "1"),
        ("sin(π/6)", "0.5"),
        ("sin(100π)", "0"),
    ],
)
def test_clean_values_in_radians(text, expected):
    assert evaluate(text, degrees=False) == Decimal(expected)


def test_small_angles_are_not_snapped_to_zero():
    assert evaluate("sin(0.0000000000000000000000000001)", degrees=False) == Decimal(
        "1e-28"
    )


def test_constants():
    assert str(evaluate("π")).startswith("3.14159265358979323846264338327950")
    assert str(evaluate("e")).startswith("2.71828182845904523536028747135266")
    assert evaluate("2π") == evaluate("2 × pi")
    assert evaluate("π2") == evaluate("2π")


def test_matches_the_math_module():
    import math
    import random

    random.seed(7)
    for _ in range(200):
        x = random.uniform(-900, 900)
        text = repr(x)
        for name, function in (("sin", math.sin), ("cos", math.cos)):
            ours = float(evaluate(f"{name}({text})"))
            assert ours == pytest.approx(function(math.radians(x)), abs=1e-11)
        positive = abs(x) + 0.001
        assert float(evaluate(f"ln({positive!r})")) == pytest.approx(math.log(positive))
        assert float(evaluate(f"{positive!r}^1.7")) == pytest.approx(positive**1.7)
        y = random.uniform(-1, 1)
        assert float(evaluate(f"asin({y!r})")) == pytest.approx(
            math.degrees(math.asin(y)), abs=1e-9
        )
        assert float(evaluate(f"atan({text})")) == pytest.approx(
            math.degrees(math.atan(x)), abs=1e-9
        )


# --- Precedence ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("-2^2", "-4"),
        ("(-2)^2", "4"),
        ("2^3^2", "512"),
        ("2 × 3^2", "18"),
        ("2^3 × 4", "32"),
        ("2^3!", "64"),
        ("2³", "8"),
        ("2⁻¹", "0.5"),
        ("10²", "100"),
        ("2^(1+2)", "8"),
        ("2sin(30)", "1"),
        ("sin(30)cos(60)", "0.25"),
        ("3! + 4!", "30"),
        ("50% × 2^2", "2"),
    ],
)
def test_precedence(text, expected):
    assert evaluate(text) == Decimal(expected)


# --- Domain errors ------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "log(0)",
        "log(-1)",
        "ln(0)",
        "ln(-1)",
        "tan(90)",
        "tan(270)",
        "asin(2)",
        "acos(-1.5)",
        "(-8)^0.5",
        "(-8)^(1/3)",
        "0^0",
        "3.5!",
        "(-1)!",
    ],
)
def test_domain_errors(text):
    with pytest.raises(DomainError):
        evaluate(text)


def test_tan_is_undefined_at_half_pi_in_radians():
    with pytest.raises(DomainError):
        evaluate("tan(π/2)", degrees=False)


def test_other_errors():
    with pytest.raises(DivideByZeroError):
        evaluate("0^-1")
    with pytest.raises(NumberTooLargeError):
        evaluate("9^9^9")
    with pytest.raises(NumberTooLargeError):
        evaluate("4000!")
    with pytest.raises(NumberTooLargeError):
        evaluate(f"{mathfuncs.MAX_FACTORIAL + 1}!")
    assert evaluate(f"{mathfuncs.MAX_FACTORIAL}!") > 0
    with pytest.raises(InvalidInputError):
        evaluate("sin()")


def test_huge_powers_fail_fast():
    import time

    start = time.perf_counter()
    for text in ("9^9^9^9", "1.0000001^(10^15)", "2^(10^30)", "0.5^(10^30)"):
        try:
            evaluate(text)
        except (NumberTooLargeError, InvalidInputError):
            pass
    assert time.perf_counter() - start < 1


# --- Keys ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "keys, display, expression",
    [
        ("30 sin", "0.5", "sin(30)"),
        ("60 cos =", "0.5", "cos(60) ="),
        ("0.5 asin", "30", "sin⁻¹(0.5)"),
        ("1000 log", "3", "log(1,000)"),
        ("27 cbrt", "3", "∛(27)"),
        ("5 fact", "120", "5!"),
        ("2 ^ 10 =", "1,024", "2¹⁰ ="),
        ("2 ^ 0.5 =", "1.414213562373095", "2^0.5 ="),
        ("8 root 3 =", "2", "8 ʸ√ 3 ="),
        ("3 pow10", "1,000", "(10³)"),
        ("2.5 pow10 =", "316.2277660168379", "(10^2.5) ="),
        ("1 exp", "2.718281828459045", "(e¹)"),
        ("pi", "3.141592653589793", ""),
        ("2 * pi =", "6.283185307179586", "2 × π ="),
        ("pi square", "9.869604401089359", "π²"),
        ("pi negate", "-3.141592653589793", "−π"),
        ("2 + 30 sin =", "2.5", "2 + sin(30) ="),
        ("( 1 + 2 ) fact", "6", "(1 + 2)!"),
        ("( 1 + 2 ) square", "9", "(1 + 2)²"),
        ("30 sin ^ 2 =", "0.25", "sin(30)² ="),
        ("5 square fact", "1.551121004333099e+25", "(5²)!"),
        ("30 sin sqrt", "0.7071067811865475", "√(sin(30))"),
        ("2 ^ 3 = =", "512", "8³ ="),
    ],
)
def test_keys(keys, display, expression):
    calculator = press(Calculator(), keys)
    assert calculator.display == display
    assert calculator.expression == expression


def test_radian_mode_keys():
    assert shown("pi sin", RADIANS) == "0"
    assert shown("pi sin", DEGREES) != "0"
    assert shown("1 atan", RADIANS) == "0.7853981633974483"


def test_changing_angle_mode_affects_later_calculations_only():
    calculator = press(Calculator(), "90 sin")
    assert calculator.display == "1"
    calculator.angle_mode = RADIANS
    assert calculator.display == "1"
    assert press(calculator, "=").display == "0.8939966636005579"


@pytest.mark.parametrize(
    "keys, message",
    [
        ("0 log", UNDEFINED_MESSAGE),
        ("1 negate ln", UNDEFINED_MESSAGE),
        ("90 tan", UNDEFINED_MESSAGE),
        ("2 asin", UNDEFINED_MESSAGE),
        ("3.5 fact", UNDEFINED_MESSAGE),
        ("4000 fact", TOO_LARGE_MESSAGE),
        ("9 ^ 99999 =", TOO_LARGE_MESSAGE),
    ],
)
def test_key_errors_are_friendly_and_recoverable(keys, message):
    calculator = press(Calculator(), keys)
    assert calculator.display == message
    assert calculator.error == message
    assert press(calculator, "2 + 2 =").display == "4"


def test_scientific_results_reach_history():
    calculator = press(Calculator(), "30 sin =")
    completed = calculator.take_completed()
    assert completed is not None
    assert completed.expression == "sin(30) ="
    assert completed.result == "0.5"


def test_backspace_removes_function_and_constant_cleanly():
    calculator = press(Calculator(), "2 + 30 sin backspace")
    assert calculator.expression == "2 +"
    calculator = press(Calculator(), "2 * pi backspace")
    assert calculator.expression == "2 ×"
    calculator = press(Calculator(), "5 fact backspace")
    assert calculator.display == "0"


@pytest.mark.parametrize(
    "text, display",
    [
        ("sin(30)+2^3", "8.5"),
        ("2π", "6.283185307179586"),
        ("5!", "120"),
        ("arcsin(1)", "90"),
        ("LOG(100)", "2"),
        ("ln(-1)", UNDEFINED_MESSAGE),
    ],
)
def test_paste_accepts_scientific_notation(text, display):
    calculator = Calculator()
    assert calculator.paste(text)
    if calculator.error is None:
        press(calculator, "=")
    assert calculator.display == display


def test_random_scientific_key_mashing_never_raises():
    import random

    keys = list("0123456789+-*/=().%^") + [
        "C", "AC", "backspace", "negate", "sqrt", "square", "reciprocal",
        "sin", "cos", "tan", "asin", "acos", "atan", "log", "ln", "cbrt",
        "fact", "pow10", "exp", "pi", "e", "root", "M+", "MR",
    ]  # fmt: skip
    for seed in range(30):
        random.seed(seed)
        calculator = Calculator()
        calculator.angle_mode = random.choice([DEGREES, RADIANS])
        for _ in range(400):
            calculator.press(random.choice(keys))
            assert isinstance(calculator.display, str)
            assert isinstance(calculator.expression, str)


# --- 1.1.1 fixes ----------------------------------------------------------------


def test_odd_root_of_a_negative_with_a_huge_degree_is_instant():
    import time

    start = time.monotonic()
    with pytest.raises(mathfuncs.DomainError):
        mathfuncs.root(Decimal(-8), Decimal("1.23456789E+99999"))  # Even.
    assert time.monotonic() - start < 1
    assert mathfuncs.root(Decimal(-32), Decimal(5)) == -2
    assert mathfuncs.root(Decimal(-8), Decimal("3.0")) == -2


@pytest.mark.parametrize(
    "text, result, shown",
    [
        ("1e99999999999999999999999", False, "5"),  # Refused; nothing changes.
        ("1e100000", False, "5"),
        ("1e-99999999999999999999999", True, "0"),  # Too tiny to show: zero.
        ("1e-100000 + 2", True, "2"),
    ],
)
def test_pasting_out_of_range_numbers_never_crashes(text, result, shown):
    calculator = press(Calculator(), "5")
    assert calculator.paste(text) is result
    assert calculator.display == shown


def finished(keys: str) -> tuple[str, str]:
    """The expression line and result after pressing ``keys``."""
    calculator = press(Calculator(), keys)
    return calculator.expression, calculator.display


@pytest.mark.parametrize(
    "keys, expression, result",
    [
        ("2 square ^ 3 =", "2²^3 =", "64"),  # Not 2²³.
        ("2 negate ^ 2 =", "(−2)² =", "4"),  # Not −2², which is −4.
        ("2 ^ - 3 =", "2^−3 =", "0.125"),  # The minus belongs to the exponent.
        ("9 sqrt % =", "(√(9))% =", "0.03"),  # 3%, not √(9%).
        ("100 + 9 sqrt % =", "100 + (√(9))% =", "103"),
    ],
)
def test_expressions_show_what_they_calculate(keys, expression, result):
    assert finished(keys) == (expression, result)
    # And the expression, loaded back from the history, means the same.
    reloaded = Calculator()
    assert reloaded.load_expression(expression)
    assert format_number(reloaded.live_value()) == result


def test_scientific_notation_reloads_with_its_negative_exponent():
    calculator = Calculator()
    assert calculator.paste("1e-9*2")
    calculator.press("=")
    assert "e−9" in calculator.expression
    reloaded = Calculator()
    assert reloaded.load_expression(calculator.expression)
    assert reloaded.live_value() == Decimal("2e-9")


def test_square_root_of_a_negative_is_not_defined():
    assert press(Calculator(), "4 negate sqrt").error == UNDEFINED_MESSAGE


@pytest.mark.parametrize(
    "value, places, shown",
    [
        ("1234567890.123456789", 8, "1,234,567,890.12345679"),  # No padding zeros.
        ("0.44999999999999999", 1, "0.4"),  # Rounded once, not twice.
        ("2.675", 2, "2.68"),
        ("-0.001", 2, "0.00"),
    ],
)
def test_fixed_places_round_the_full_value_once(value, places, shown):
    assert format_number(Decimal(value), places) == shown


@pytest.mark.parametrize(
    "key, text, canonical",
    [
        ("dot-comma", "3.14", "3.14"),  # A decimal point, not a group.
        ("dot-comma", "1.234", "1234"),
        ("dot-comma", "1.234.567", "1234567"),
        ("dot-comma", "1.234,5", "1234.5"),
        ("dot-comma", "1,234.5", "1,234.5"),
        ("space-comma", "1234.5", "1234.5"),
        ("space-comma", "1 234,5", "1234.5"),
    ],
)
def test_pasted_points_in_decimal_comma_formats(key, text, canonical):
    assert numfmt.to_canonical(text, numfmt.format_for(key)) == canonical
