"""Calculator logic: tokenizer, parser, formatting and key-by-key state machine.

This module has no UI dependencies. It is built in three layers:

1. ``tokenize`` turns text into ``Token`` objects.
2. ``evaluate_tokens`` is a recursive-descent parser that computes the value of
   a token list using ``decimal.Decimal``. Python's ``eval``/``exec`` are never
   used, and decimal arithmetic means 0.1 + 0.2 is exactly 0.3.
3. ``Calculator`` models the behaviour of the physical keys: what happens when
   a digit, an operator or "=" is pressed in any given state. The UI only calls
   its methods and renders ``expression``, ``display`` and ``error``.

Grammar (lowest to highest precedence)::

    expression := term (("+" | "-") term)*
    term       := factor (("*" | "/") factor)*
    factor     := ("+" | "-" | "√") factor | power
    power      := postfix (("^" | "ʸ√") factor)?
    postfix    := primary ("%" | "²" | "!")*
    primary    := NUMBER | CONSTANT | "(" expression ")" | call
    call       := FUNCTION ("(" expression ")" | factor)

So ``−2^2`` is −4, ``2^3^2`` is 2^(3^2), and ``sin(30)^2`` squares the sine.
FUNCTION is one of sin, cos, tan, their inverses, log, ln and ∛; the scientific
maths itself is in ``mathfuncs``.
Implicit multiplication such as ``2(3+4)`` or ``2π`` is made explicit by the
tokenizer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Context,
    Decimal,
    DecimalException,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from functools import wraps
from typing import Callable, Optional

from . import mathfuncs

# --- Limits -----------------------------------------------------------------

# Digits accepted while typing, and shown when formatting a value.
MAX_DISPLAY_DIGITS = 16
# Results are kept to this many digits, which removes tiny rounding noise so
# that 1 / 3 × 3 and √2 × √2 come out as exactly 1 and 2.
RESULT_DIGITS = 34
# Working precision while evaluating; extra guard digits for RESULT_DIGITS.
WORKING_DIGITS = 60
# Largest decimal exponent accepted. Beyond it the result is "too large".
MAX_EXPONENT = 9999
# Fixed-point notation is used for values whose exponent falls in this range.
MIN_FIXED_EXPONENT = -8
MAX_FIXED_EXPONENT = MAX_DISPLAY_DIGITS - 1

# These bounds guarantee that no input can exhaust the stack or the display.
MAX_TOKENS = 200
MAX_PAREN_DEPTH = 30
MAX_PARSE_DEPTH = 100
MAX_PASTE_LENGTH = 500
# A function operand larger than this collapses to its value in the expression.
MAX_OPERAND_TOKENS = 24

# --- Errors -----------------------------------------------------------------

DIVIDE_BY_ZERO_MESSAGE = "Can't divide by zero"
INVALID_INPUT_MESSAGE = "Invalid input"
TOO_LONG_MESSAGE = "Maximum length reached"
TOO_LARGE_MESSAGE = "Number too large"
UNDEFINED_MESSAGE = "Not defined"


class CalcError(Exception):
    """Base class for errors; ``str(error)`` is safe to show to the user."""

    message = INVALID_INPUT_MESSAGE

    def __init__(self, message: Optional[str] = None):
        super().__init__(message or self.message)


class InvalidInputError(CalcError):
    message = INVALID_INPUT_MESSAGE


class DivideByZeroError(CalcError):
    message = DIVIDE_BY_ZERO_MESSAGE


class NumberTooLargeError(CalcError):
    message = TOO_LARGE_MESSAGE


class DomainError(CalcError):
    """A function has no real value here, such as ln(−1) or tan(90°)."""

    message = UNDEFINED_MESSAGE


# --- Tokens -----------------------------------------------------------------

NUM, OP, LP, RP, PCT, SQ, SQRT = "num", "op", "(", ")", "%", "²", "√"
FUNC, FACT = "func", "!"

# Angle units for the trigonometric functions.
DEGREES, RADIANS = "deg", "rad"


@dataclass(frozen=True)
class Token:
    """One unit of an expression. ``value`` is only set for numbers."""

    kind: str
    text: str = ""
    value: Optional[Decimal] = None


def _op(symbol: str) -> Token:
    return Token(OP, symbol)


def _num(value: Decimal) -> Token:
    return Token(NUM, format_number(value), value)


TOKEN_LP = Token(LP, "(")
TOKEN_RP = Token(RP, ")")
TOKEN_PCT = Token(PCT, "%")
TOKEN_SQ = Token(SQ, "²")
TOKEN_SQRT = Token(SQRT, "√")
TOKEN_FACT = Token(FACT, "!")
TOKEN_POWER = Token(OP, "^")

# Function names, and how each is written in the expression line.
_FUNCTION_LABELS = {
    "sin": "sin",
    "cos": "cos",
    "tan": "tan",
    "asin": "sin⁻¹",
    "acos": "cos⁻¹",
    "atan": "tan⁻¹",
    "log": "log",
    "ln": "ln",
    "cbrt": "∛",
}

# Constants are number tokens that keep their symbol as their text.
CONSTANTS = {
    "pi": Token(NUM, "π", mathfuncs.pi(WORKING_DIGITS)),
    "e": Token(NUM, "e", mathfuncs.e(WORKING_DIGITS)),
}


def _is_constant(token: Token) -> bool:
    return token.kind == NUM and token.text in ("π", "e")

# Maps every accepted spelling of an operator to its canonical symbol.
_OPERATOR_ALIASES = {
    "+": "+",
    "-": "-",
    "−": "-",
    "–": "-",
    "—": "-",
    "*": "*",
    "×": "*",
    "x": "*",
    "X": "*",
    "·": "*",
    "/": "/",
    "÷": "/",
    "^": "^",
    "root": "root",  # x ʸ√ y: the y-th root of x. Only entered with its key.
}
_ROOT_SYMBOL = "ʸ√"
_DISPLAY_OPERATORS = {
    "+": "+",
    "-": "−",
    "*": "×",
    "/": "÷",
    "^": "^",
    "root": _ROOT_SYMBOL,
}
_POWER_OPERATORS = ("^", "root")
_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"

# The exponent's minus may be the typographic one the app displays: 1e−9.
_NUMBER_RE = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+\-−]?\d+)?")
_MISPLACED_COMMA_RE = re.compile(r",(?!\d{3}(?!\d))")
_SQRT_WORD_RE = re.compile(r"sqrt", re.IGNORECASE)
# Words accepted when pasting, longest first so "asin" isn't read as "a" "sin".
_WORD_RE = re.compile(
    r"arcsin|arccos|arctan|asin|acos|atan|sin|cos|tan|log10|log|ln|cbrt|pi",
    re.IGNORECASE,
)
_WORD_FUNCTIONS = {
    "arcsin": "asin",
    "arccos": "acos",
    "arctan": "atan",
    "log10": "log",
}
_INVERSE_SUFFIX = "⁻¹"
_SUPERSCRIPT_RE = re.compile(f"⁻?[{_SUPERSCRIPTS}]+")

# Tokens after which an operand is complete.
_ENDS_OPERAND = {NUM, RP, PCT, SQ, FACT}
# Tokens written before their operand, and after it.
_PREFIX_KINDS = (SQRT, FUNC)
_POSTFIX_KINDS = (PCT, SQ, FACT)


def _is_binary_position(tokens: list[Token], index: int) -> bool:
    """True if the operator at ``index`` has a left operand."""
    return index > 0 and tokens[index - 1].kind in _ENDS_OPERAND


def tokenize(text: str) -> list[Token]:
    """Convert text such as ``"1,200 × (2 + 3)"`` into tokens.

    Raises ``InvalidInputError`` for anything that is not part of the grammar.
    """
    if _MISPLACED_COMMA_RE.search(text):
        raise InvalidInputError()
    text = _SQRT_WORD_RE.sub("√", text.replace(",", ""))

    tokens: list[Token] = []
    position = 0
    while position < len(text):
        char = text[position]
        if char.isspace():
            position += 1
        elif char.isascii() and char.isdigit() or char == ".":
            match = _NUMBER_RE.match(text, position)
            if not match:
                raise InvalidInputError()
            tokens.append(_number_token(match.group()))
            position = match.end()
        elif match := _WORD_RE.match(text, position):
            word = match.group().lower()
            position = match.end()
            if word == "pi":
                tokens.append(CONSTANTS["pi"])
                continue
            name = _WORD_FUNCTIONS.get(word, word)
            if name in ("sin", "cos", "tan") and text.startswith(
                _INVERSE_SUFFIX, position
            ):
                name = "a" + name  # sin⁻¹ is how the app itself writes asin.
                position += len(_INVERSE_SUFFIX)
            tokens.append(Token(FUNC, name))
        elif text.startswith("**", position):
            tokens.append(TOKEN_POWER)
            position += 2
        elif text.startswith(_ROOT_SYMBOL, position):
            tokens.append(_op("root"))  # As the app writes it: 8 ʸ√ 3.
            position += len(_ROOT_SYMBOL)
        elif char in _OPERATOR_ALIASES:
            tokens.append(_op(_OPERATOR_ALIASES[char]))
            position += 1
        elif char in ("(", ")", "%", "√", "!"):
            tokens.append(
                {
                    "(": TOKEN_LP,
                    ")": TOKEN_RP,
                    "%": TOKEN_PCT,
                    "√": TOKEN_SQRT,
                    "!": TOKEN_FACT,
                }[char]
            )
            position += 1
        elif char == "∛":
            tokens.append(Token(FUNC, "cbrt"))
            position += 1
        elif char == "π":
            tokens.append(CONSTANTS["pi"])
            position += 1
        elif char == "e":
            tokens.append(CONSTANTS["e"])
            position += 1
        elif match := _SUPERSCRIPT_RE.match(text, position):
            tokens.extend(_superscript_tokens(match.group()))
            position = match.end()
        else:
            raise InvalidInputError()
    return _insert_implicit_multiplication(tokens)


def _superscript_tokens(text: str) -> list[Token]:
    """Tokens for a raised exponent: ² stays a square, ³ becomes ^3, ⁻¹ ^−1."""
    if text == "²":
        return [TOKEN_SQ]
    negative = text.startswith("⁻")
    digits = "".join(str(_SUPERSCRIPTS.index(char)) for char in text.lstrip("⁻"))
    tokens = [TOKEN_POWER]
    if negative:
        tokens.append(_op("-"))
    tokens.append(_number_token(digits))
    return tokens


def _number_token(text: str) -> Token:
    text = text.replace("−", "-")
    try:
        value = Decimal(text)
        magnitude = value.adjusted()
    except DecimalException:
        # The exponent is too long even to store: far too large, or tiny.
        if re.search(r"[eE]-", text):
            return _num(Decimal(0))
        raise NumberTooLargeError() from None
    # Reject absurd exponents here, before anything tries to format them. A
    # number too tiny to show, like 1e-100000, is simply zero.
    if magnitude > MAX_EXPONENT:
        raise NumberTooLargeError()
    if magnitude < -MAX_EXPONENT:
        return _num(Decimal(0))
    return _num(value)


def _insert_implicit_multiplication(tokens: list[Token]) -> list[Token]:
    """Rewrite ``2(3)``, ``(2)(3)``, ``(2)3``, ``2√9``, ``2sin(30)`` and ``2π``
    with an explicit ×."""
    result: list[Token] = []
    for token in tokens:
        if result:
            previous = result[-1]
            after_operand = previous.kind in _ENDS_OPERAND
            if (
                (after_operand and token.kind in (LP, *_PREFIX_KINDS))
                or (after_operand and _is_constant(token))
                or (
                    (previous.kind == RP or _is_constant(previous))
                    and token.kind == NUM
                )
            ):
                result.append(_op("*"))
        result.append(token)
    return result


# --- Parser / evaluator -----------------------------------------------------


class _Parser:
    """Recursive-descent evaluator over a token list."""

    def __init__(self, tokens: list[Token], degrees: bool = True):
        self.tokens = tokens
        self.degrees = degrees
        self.position = 0
        self.depth = 0

    def parse(self) -> Decimal:
        if not self.tokens:
            raise InvalidInputError()
        value, _ = self._expression()
        if self.position != len(self.tokens):
            raise InvalidInputError()
        return value

    def _peek(self) -> Optional[Token]:
        if self.position < len(self.tokens):
            return self.tokens[self.position]
        return None

    def _peek_operator(self, *symbols: str) -> Optional[str]:
        token = self._peek()
        if token is not None and token.kind == OP and token.text in symbols:
            return token.text
        return None

    # Each level returns (value, is_percent). ``is_percent`` is True when the
    # value is a bare "n%", which addition treats as a share of its left side:
    # 200 + 10% = 220, whereas 200 × 10% = 20.

    def _expression(self) -> tuple[Decimal, bool]:
        self.depth += 1
        if self.depth > MAX_PARSE_DEPTH:
            raise InvalidInputError()
        left, left_is_percent = self._term()
        while symbol := self._peek_operator("+", "-"):
            self.position += 1
            right, right_is_percent = self._term()
            if right_is_percent:
                right = left * right
            left = left + right if symbol == "+" else left - right
            left_is_percent = False
        self.depth -= 1
        return left, left_is_percent

    def _term(self) -> tuple[Decimal, bool]:
        left, is_percent = self._factor()
        while symbol := self._peek_operator("*", "/"):
            self.position += 1
            right, _ = self._factor()
            if symbol == "*":
                left = left * right
            else:
                if right.is_zero():
                    raise DivideByZeroError()
                left = left / right
            is_percent = False
        return left, is_percent

    def _factor(self) -> tuple[Decimal, bool]:
        self.depth += 1
        if self.depth > MAX_PARSE_DEPTH:
            raise InvalidInputError()
        try:
            if symbol := self._peek_operator("+", "-"):
                self.position += 1
                value, is_percent = self._factor()
                return (-value if symbol == "-" else value), is_percent
            token = self._peek()
            if token is not None and token.kind == SQRT:
                self.position += 1
                value, _ = self._factor()
                if value < 0:
                    raise DomainError()  # Not a real number, like (−4) ʸ√ 2.
                return value.sqrt(), False
            return self._power()
        finally:
            self.depth -= 1

    def _power(self) -> tuple[Decimal, bool]:
        base, is_percent = self._postfix()
        symbol = self._peek_operator(*_POWER_OPERATORS)
        if symbol is None:
            return base, is_percent
        self.position += 1
        # Parsing the right side as a factor makes powers right-associative
        # and allows a sign, as in 2^−3.
        right, _ = self._factor()
        if symbol == "^":
            return mathfuncs.power(base, right), False
        return mathfuncs.root(base, right), False

    def _postfix(self) -> tuple[Decimal, bool]:
        value = self._primary()
        is_percent = False
        while (token := self._peek()) is not None and token.kind in _POSTFIX_KINDS:
            self.position += 1
            if token.kind == PCT:
                value = value / 100
                is_percent = True
            elif token.kind == SQ:
                value = value * value
                is_percent = False
            else:
                value = mathfuncs.factorial(value)
                is_percent = False
        return value, is_percent

    def _primary(self) -> Decimal:
        token = self._peek()
        if token is None:
            raise InvalidInputError()
        if token.kind == NUM:
            self.position += 1
            assert token.value is not None
            return token.value
        if token.kind == LP:
            return self._parenthesized()
        if token.kind == FUNC:
            self.position += 1
            following = self._peek()
            if following is not None and following.kind == LP:
                # sin(30)^2 squares the sine: only the brackets are its argument.
                argument = self._parenthesized()
            else:
                argument, _ = self._factor()  # Written without brackets: sin 30.
            return _apply_function(token.text, argument, self.degrees)
        raise InvalidInputError()

    def _parenthesized(self) -> Decimal:
        self.position += 1
        value, _ = self._expression()
        closing = self._peek()
        if closing is None or closing.kind != RP:
            raise InvalidInputError()
        self.position += 1
        return value


def _apply_function(name: str, value: Decimal, degrees: bool) -> Decimal:
    if name == "sin":
        return mathfuncs.sin(value, degrees)
    if name == "cos":
        return mathfuncs.cos(value, degrees)
    if name == "tan":
        return mathfuncs.tan(value, degrees)
    if name == "asin":
        return mathfuncs.asin(value, degrees)
    if name == "acos":
        return mathfuncs.acos(value, degrees)
    if name == "atan":
        return mathfuncs.atan(value, degrees)
    if name == "log":
        return mathfuncs.log10(value)
    if name == "ln":
        return mathfuncs.ln(value)
    if name == "cbrt":
        return mathfuncs.root(value, Decimal(3))
    raise InvalidInputError()


def _working_context() -> Context:
    return Context(
        prec=WORKING_DIGITS,
        rounding=ROUND_HALF_EVEN,
        Emax=MAX_EXPONENT,
        Emin=-MAX_EXPONENT,
        # Underflow is deliberately untrapped: tiny values simply become 0.
        traps=[InvalidOperation, DivisionByZero, Overflow],
    )


def _round_result(value: Decimal) -> Decimal:
    """Round to RESULT_DIGITS; trailing zeros are dropped, -0 becomes 0."""
    with localcontext(_working_context()) as context:
        context.prec = RESULT_DIGITS
        rounded = (+value).normalize()
        return Decimal(0) if rounded.is_zero() else rounded


def evaluate_tokens(tokens: list[Token], degrees: bool = True) -> Decimal:
    """Evaluate tokens, raising a ``CalcError`` subclass on any failure.

    ``degrees`` chooses the angle unit for the trigonometric functions.
    """
    try:
        with localcontext(_working_context()):
            value = _Parser(tokens, degrees).parse()
        return _round_result(value)
    except (DivisionByZero, ZeroDivisionError) as error:
        raise DivideByZeroError() from error
    except (Overflow, OverflowError) as error:
        raise NumberTooLargeError() from error
    except mathfuncs.DomainError as error:
        raise DomainError() from error
    except (DecimalException, RecursionError) as error:
        raise InvalidInputError() from error


def evaluate(text: str, degrees: bool = True) -> Decimal:
    """Evaluate an expression string, e.g. ``evaluate("2 + 3 × 4") == 14``."""
    return evaluate_tokens(tokenize(text), degrees)


# --- Formatting -------------------------------------------------------------


def format_number(value: Decimal, places: Optional[int] = None) -> str:
    """Format for display: ``1,234,567.89``, or ``1.5e+20`` when very large/small.

    ``places`` fixes the number of decimal places shown, rounding half up and
    keeping trailing zeros; ``None`` shows as many as the value needs. Uses a
    plain ASCII minus so that it is easy to compare and copy; the UI may swap
    it for a typographic one.
    """
    if value.is_zero() and places is None:
        return "0"
    with localcontext() as context:
        context.prec = MAX_DISPLAY_DIGITS
        context.rounding = ROUND_HALF_UP
        rounded = (+value).normalize()
    exponent = rounded.adjusted()
    if places is not None and (rounded.is_zero() or exponent <= MAX_FIXED_EXPONENT):
        with localcontext() as context:
            context.prec = max(exponent, 0) + places + 3
            # Rounded once, from the full value: never via 16 digits first,
            # which could round twice or pad with zeros that aren't real.
            fixed = value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
        if fixed.is_zero():
            fixed = abs(fixed)  # Never "-0.00".
        return _group_thousands(format(fixed, "f"))
    if MIN_FIXED_EXPONENT <= exponent <= MAX_FIXED_EXPONENT:
        return _group_thousands(format(rounded, "f"))
    sign, digits, _ = rounded.as_tuple()
    text = str(digits[0])
    if len(digits) > 1:
        text += "." + "".join(str(digit) for digit in digits[1:])
    return f"{'-' if sign else ''}{text}e{exponent:+d}"


def _group_thousands(text: str) -> str:
    """Insert separators into a plain number string, preserving what's typed."""
    sign = "-" if text.startswith("-") else ""
    integer, dot, fraction = text.lstrip("-").partition(".")
    return f"{sign}{int(integer or 0):,}{dot}{fraction}"


def plain_number(value: Decimal) -> str:
    """Format without separators, for copying to other applications."""
    return format_number(value).replace(",", "")


def _render_tokens(tokens: list[Token]) -> str:
    """Build the human-readable expression, e.g. ``2 + √(9) × 4``."""
    parts: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.kind == OP and token.text == "^":
            raised = _raised_exponent(tokens, index)
            if raised is not None:
                parts.append(raised)  # 2³ rather than 2^3.
                index += 2
                continue
            parts.append("^")
        elif token.kind == OP:
            symbol = _DISPLAY_OPERATORS[token.text]
            if _is_binary_position(tokens, index):
                parts.append(f" {symbol} ")
            else:
                parts.append(symbol)
        elif token.kind == NUM:
            text = token.text.replace("-", "−")
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            raised = (
                following is not None
                and following.kind == OP
                and following.text in _POWER_OPERATORS
            )
            if raised and text.startswith("−"):
                text = f"({text})"  # (−2)² is 4, whereas −2² would be −4.
            parts.append(text)
        elif token.kind == FUNC:
            parts.append(_FUNCTION_LABELS[token.text])
        else:
            parts.append(token.kind)
        index += 1
    return "".join(parts).strip()


def _raised_exponent(tokens: list[Token], index: int) -> Optional[str]:
    """Superscript digits for the exponent after the ``^`` at ``index``, if it
    is a small whole number standing on its own."""
    if index + 1 >= len(tokens):
        return None
    if index > 0 and tokens[index - 1].kind == SQ:
        return None  # 2²^3 must not run together as 2²³.
    exponent = tokens[index + 1]
    if exponent.kind != NUM or not exponent.text.isdigit() or len(exponent.text) > 3:
        return None
    following = tokens[index + 2] if index + 2 < len(tokens) else None
    if following is not None:
        # Anything that would attach to the exponent must stay visible as such.
        attaches = following.kind in _POSTFIX_KINDS or (
            following.kind == OP and following.text in _POWER_OPERATORS
        )
        if attaches:
            return None
    return "".join(_SUPERSCRIPTS[int(digit)] for digit in exponent.text)


# --- Calculator state machine -----------------------------------------------


@dataclass(frozen=True)
class Calculation:
    """A completed calculation, ready to be added to the history."""

    expression: str
    result: str
    value: str  # Full-precision value, so that reloading loses nothing.


def _action(method: Callable) -> Callable:
    """Wrap a key handler: recover from errors first and never let one escape."""

    @wraps(method)
    def wrapper(self: "Calculator", *args, **kwargs):
        if self._error is not None:
            self._reset()
        try:
            return method(self, *args, **kwargs)
        except CalcError as error:
            self._fail(str(error))
        except (DecimalException, ArithmeticError, RecursionError, ValueError):
            self._fail(INVALID_INPUT_MESSAGE)
        return None

    return wrapper


class Calculator:
    """Models the keys of the calculator.

    The current calculation is ``_tokens`` (committed) plus ``_entry`` (the
    number being typed, as text so "1.50" keeps its trailing zero). When no
    number is being typed, ``_shown`` holds the value on the main display.
    """

    def __init__(self) -> None:
        self.memory: Optional[Decimal] = None
        self._completed: Optional[Calculation] = None
        # Set when the last key or paste was ignored because the calculation is
        # as long (or as deeply nested) as allowed, so the UI can say why.
        self.limit_reached = False
        # Angle unit for sin, cos, tan and their inverses.
        self.angle_mode = DEGREES
        # Decimal places shown for results; None shows as many as needed.
        self.decimal_places: Optional[int] = None
        self._reset()

    def snapshot(self) -> tuple:
        """Everything needed to return to this exact state later, for Undo."""
        return (
            tuple(self._tokens),
            self._entry,
            self._entry_locked,
            self._shown,
            self._after_result,
            self._result_expression,
            self._last_operation,
            self._replace_operand,
            self._error,
            self.memory,
        )

    def restore(self, state: tuple) -> None:
        """Return to a state saved by ``snapshot``."""
        (
            tokens,
            self._entry,
            self._entry_locked,
            self._shown,
            self._after_result,
            self._result_expression,
            self._last_operation,
            self._replace_operand,
            self._error,
            self.memory,
        ) = state
        self._tokens = list(tokens)
        self._completed = None
        self.limit_reached = False

    def _evaluate(self, tokens: list[Token]) -> Decimal:
        return evaluate_tokens(tokens, self.angle_mode == DEGREES)

    def _reset(self) -> None:
        """Clear the calculation. Memory is deliberately left untouched."""
        self._tokens: list[Token] = []
        self._entry: Optional[str] = None
        self._entry_locked = False  # A finished entry; next digit replaces it.
        self._shown = Decimal(0)
        self._after_result = False
        self._result_expression = ""
        self._last_operation: Optional[tuple[str, Decimal]] = None
        self._replace_operand = False  # A digit overwrites the last operand.
        self._error: Optional[str] = None

    def _fail(self, message: str) -> None:
        if not self._after_result:
            self._result_expression = self._full_expression()
        self._error = message
        self._after_result = False
        self._tokens = []
        self._entry = None

    # --- What the UI renders ------------------------------------------------

    @property
    def error(self) -> Optional[str]:
        return self._error

    @property
    def display(self) -> str:
        """The large main display: value being typed, a result or an error."""
        if self._error is not None:
            return self._error
        if self._entry is not None:
            return _group_thousands(self._entry)
        return format_number(self._shown, self.decimal_places)

    @property
    def expression(self) -> str:
        """The smaller line showing the whole expression."""
        if self._after_result or self._error is not None:
            return self._result_expression
        # A lone number would just duplicate the main display.
        if len(self._tokens) == 1 and self._entry is None:
            if self._tokens[0].kind == NUM:
                return ""
        if not self._tokens:
            return ""
        return self._full_expression()

    def _full_expression(self) -> str:
        tokens = list(self._tokens)
        if self._entry is not None:
            tokens.append(_num(Decimal(self._entry)))
        return _render_tokens(tokens)

    @property
    def copy_text(self) -> str:
        """The current value without separators; empty during an error."""
        if self._error is not None:
            return ""
        return plain_number(self.current_value)

    @property
    def current_value(self) -> Decimal:
        return Decimal(self._entry) if self._entry is not None else self._shown

    @property
    def has_memory(self) -> bool:
        return self.memory is not None

    @property
    def memory_display(self) -> str:
        return format_number(self.memory) if self.memory is not None else ""

    def live_value(self) -> Optional[Decimal]:
        """The value of the whole expression so far, as "=" would give it,
        without changing anything. None during an error, or if what has been
        typed can't be worked out yet."""
        if self._error is not None:
            return None
        if self._after_result:
            return self._shown
        tokens = list(self._tokens)
        if self._entry is not None:
            tokens.append(_num(Decimal(self._entry)))
        # Leave off an unfinished tail, such as "2 ×" or "2 × (".
        while tokens and tokens[-1].kind in (LP, OP, *_PREFIX_KINDS):
            tokens.pop()
        if not tokens:
            return self.current_value
        tokens.extend([TOKEN_RP] * self._count_unclosed(tokens))
        try:
            return self._evaluate(tokens)
        except CalcError:
            return None

    def preview_value(self) -> Optional[Decimal]:
        """The answer "=" would give, to show while typing. None when there is
        nothing to work out yet: a lone number, a result, an error, an answer
        that can't be found (such as dividing by zero), or one that is just
        the number already on the display."""
        if self._error is not None or self._after_result:
            return None
        tokens = list(self._tokens)
        if self._entry is not None:
            tokens.append(_num(Decimal(self._entry)))
        if all(token.kind in (NUM, LP, RP) for token in tokens):
            return None
        if tokens[-1].kind in (LP, OP, *_PREFIX_KINDS):
            # Unfinished, as in "3 − 4 ×": "=" would reuse a number here
            # (giving −13), so no answer is right to show yet.
            return None
        value = self.live_value()
        if value is None or value == self.current_value:
            return None
        return value

    def take_completed(self) -> Optional[Calculation]:
        """Return the calculation finished by the last "=", at most once."""
        completed, self._completed = self._completed, None
        return completed

    # --- Internal helpers ---------------------------------------------------

    def _last_kind(self) -> Optional[str]:
        return self._tokens[-1].kind if self._tokens else None

    def _open_paren_count(self) -> int:
        count = 0
        for token in self._tokens:
            count += (token.kind == LP) - (token.kind == RP)
        return count

    def _commit_entry(self) -> None:
        """Move the number being typed into the token list."""
        if self._entry is not None:
            self._shown = Decimal(self._entry)
            self._tokens.append(_num(self._shown))
            self._entry = None
            self._entry_locked = False

    def _continue_from_result(self) -> None:
        """Turn a finished result into the first operand of a new expression."""
        if self._after_result:
            value = self._shown
            self._reset()
            self._shown = value
            self._tokens = [_num(value)]

    def _operand_start(self) -> int:
        """Index of the first token of the operand at the end of the tokens."""
        index = len(self._tokens) - 1
        while index >= 0 and self._tokens[index].kind in _POSTFIX_KINDS:
            index -= 1
        if index >= 0 and self._tokens[index].kind == RP:
            depth = 0
            while index >= 0:
                kind = self._tokens[index].kind
                depth += (kind == RP) - (kind == LP)
                if depth == 0:
                    break
                index -= 1
        # Include any prefix attached to the operand, such as √ or a unary −.
        while index > 0:
            previous = self._tokens[index - 1]
            if previous.kind in _PREFIX_KINDS or (
                previous.kind == OP and not _is_binary_position(self._tokens, index - 1)
            ):
                index -= 1
            else:
                break
        return max(index, 0)

    def _pop_operand(self) -> list[Token]:
        start = self._operand_start()
        operand = self._tokens[start:]
        del self._tokens[start:]
        return operand

    def _take_operand(self) -> list[Token]:
        """Remove and return what a function key should act on."""
        if self._after_result:
            value = self._shown
            self._reset()
            return [_num(value)]
        if self._entry is not None:
            value = Decimal(self._entry)
            self._entry = None
            self._entry_locked = False
            return [_num(value)]
        if self._last_kind() in _ENDS_OPERAND:
            return self._pop_operand()
        # Nothing typed after an operator: use the value on the display.
        return [_num(self._shown)]

    def _push_function_result(self, operand: list[Token]) -> None:
        """Append a function's operand and show the value it evaluates to."""
        start = len(self._tokens)
        self._tokens.extend(operand)  # Added first, so an error can display it.
        value = self._evaluate(operand)
        # Stop nesting from growing without limit, e.g. if √ is pressed forever.
        if len(operand) > MAX_OPERAND_TOKENS:
            self._tokens[start:] = [_num(value)]
        self._shown = value
        self._replace_operand = True

    def _insert_value(self, value: Decimal) -> None:
        """Place a value as the current operand (memory recall, history)."""
        self._insert_operand(_num(value))

    def _insert_operand(self, token: Token) -> None:
        """Place a number or constant token as the current operand."""
        assert token.value is not None
        value = token.value
        if self._after_result:
            self._reset()
        self._entry = None
        self._entry_locked = False
        if self._last_kind() in _ENDS_OPERAND:
            if self._last_kind() == NUM or self._replace_operand:
                self._pop_operand()
            else:
                self._tokens.append(_op("*"))
        self._tokens.append(token)
        self._shown = _round_result(value)
        self._replace_operand = False

    def _begin_entry(self) -> None:
        """Prepare to start typing a new number."""
        if self._after_result:
            self._reset()
        if self._entry_locked:
            self._entry = None
            self._entry_locked = False
        if self._entry is None and self._last_kind() in _ENDS_OPERAND:
            if self._last_kind() == NUM or self._replace_operand:
                self._pop_operand()
            else:
                self._tokens.append(_op("*"))
        self._replace_operand = False

    def _refresh_shown(self) -> None:
        """After deleting tokens, show the value of whatever is now last."""
        self._shown = Decimal(0)
        if self._last_kind() in _ENDS_OPERAND:
            try:
                self._shown = self._evaluate(self._tokens[self._operand_start() :])
            except CalcError:
                pass

    def _has_room(self) -> bool:
        if len(self._tokens) < MAX_TOKENS:
            return True
        self.limit_reached = True
        return False

    # --- Entering numbers ---------------------------------------------------

    @_action
    def input_digit(self, digit: str) -> None:
        if digit not in tuple("0123456789"):
            return
        self._begin_entry()
        if self._entry is None:
            self._entry = digit
        elif self._entry in ("0", "-0"):
            self._entry = self._entry[:-1] + digit
        elif sum(char.isdigit() for char in self._entry) < MAX_DISPLAY_DIGITS:
            self._entry += digit

    @_action
    def input_decimal(self) -> None:
        self._begin_entry()
        if self._entry is None:
            self._entry = "0."
        elif "." not in self._entry:
            self._entry += "."

    # --- Operators and parentheses ------------------------------------------

    @_action
    def input_operator(self, operator: str) -> None:
        """Apply +, -, * or / (or their ×, ÷, − spellings)."""
        symbol = _OPERATOR_ALIASES.get(operator)
        if symbol is None:
            return
        self._continue_from_result()
        self._commit_entry()
        self._replace_operand = False
        if not self._has_room():
            return
        if not self._tokens:
            self._tokens.append(_num(self._shown))
        last = self._last_kind()
        if last == LP:
            # After "(" only a leading minus makes sense.
            if symbol == "-":
                self._tokens.append(_op("-"))
        elif last == OP:
            previous = self._tokens[-1].text
            if previous in _POWER_OPERATORS and symbol == "-":
                self._tokens.append(_op("-"))  # A negative exponent: 2^−3.
            elif _is_binary_position(self._tokens, len(self._tokens) - 1):
                self._tokens[-1] = _op(symbol)  # Changed their mind: replace.
            elif symbol == "+":
                self._tokens.pop()  # "(−" then "+" cancels the minus.
        elif last in _ENDS_OPERAND:
            self._tokens.append(_op(symbol))

    @_action
    def open_paren(self) -> None:
        if self._after_result:
            self._reset()
        if self._open_paren_count() >= MAX_PAREN_DEPTH:
            self.limit_reached = True
            return
        if not self._has_room():
            return
        self._commit_entry()
        if self._last_kind() in _ENDS_OPERAND:
            self._tokens.append(_op("*"))
        self._tokens.append(TOKEN_LP)
        self._shown = Decimal(0)
        self._replace_operand = False

    @_action
    def close_paren(self) -> None:
        if self._after_result or self._open_paren_count() == 0:
            return
        if self._entry is None and self._last_kind() not in _ENDS_OPERAND:
            return  # Nothing to close yet: "(" or "2 +" with no right operand.
        self._commit_entry()
        self._tokens.append(TOKEN_RP)
        self._replace_operand = False
        self._shown = self._evaluate(self._tokens[self._operand_start() :])

    # --- Equals -------------------------------------------------------------

    @_action
    def equals(self) -> None:
        if self._after_result:
            self._repeat_last_operation()
            return

        self._commit_entry()
        # Drop an unfinished tail such as "2 × (" or "(−".
        dropped_tail = False
        while self._last_kind() in (LP, *_PREFIX_KINDS) or (
            self._last_kind() == OP
            and not _is_binary_position(self._tokens, len(self._tokens) - 1)
        ):
            self._tokens.pop()
            dropped_tail = True
        # "5 + =" uses the displayed value as the right operand, giving 10.
        if self._last_kind() == OP:
            if dropped_tail:
                operator = self._tokens.pop()
                self._refresh_shown()
                self._tokens.append(operator)
            self._tokens.append(_num(self._shown))
        if not self._tokens:
            self._tokens.append(_num(self._shown))
        self._tokens.extend([TOKEN_RP] * self._open_paren_count())

        tokens = self._tokens
        expression = _render_tokens(tokens) + " ="
        self._result_expression = expression
        self._after_result = True
        value = self._evaluate(tokens)
        self._last_operation = self._find_last_operation(tokens, value)
        self._finish(expression, value, tokens)

    def _finish(
        self, expression: str, value: Decimal, tokens: Optional[list[Token]]
    ) -> None:
        """Store a result. Bare numbers ("5 =") do not reach the history."""
        self._shown = value
        self._tokens = []
        self._entry = None
        self._entry_locked = False
        self._replace_operand = False
        self._result_expression = expression
        self._after_result = True
        is_calculation = tokens is None or any(
            token.kind in (OP, PCT, SQ, SQRT, FUNC, FACT) for token in tokens
        )
        if is_calculation:
            self._completed = Calculation(expression, format_number(value), str(value))

    def _find_last_operation(
        self, tokens: list[Token], result: Decimal
    ) -> Optional[tuple[str, Decimal]]:
        """Find the (operator, operand) that "=" repeats: the last top-level one."""
        depth = 0
        for index in range(len(tokens) - 1, 0, -1):
            kind = tokens[index].kind
            depth += (kind == RP) - (kind == LP)
            if depth != 0 or kind != OP or not _is_binary_position(tokens, index):
                continue
            symbol = tokens[index].text
            try:
                if symbol in "+-":
                    # Using the difference gives the right answer for 200 + 10%,
                    # where the effective operand is 20 and not 0.1.
                    left = self._evaluate(tokens[:index])
                    operand = result - left if symbol == "+" else left - result
                    return symbol, _round_result(operand)
                return symbol, self._evaluate(tokens[index + 1 :])
            except CalcError:
                return None
        return None

    def _repeat_last_operation(self) -> None:
        if self._last_operation is None:
            return
        symbol, operand = self._last_operation
        tokens = [_num(self._shown), _op(symbol), _num(operand)]
        expression = _render_tokens(tokens) + " ="
        self._result_expression = expression
        self._finish(expression, self._evaluate(tokens), None)

    # --- Clearing -----------------------------------------------------------

    @_action
    def clear_entry(self) -> None:
        """C: clear the current number; with nothing to clear, clear everything."""
        if self._entry is not None and self._entry not in ("0", "-0"):
            self._entry = "0"
            self._entry_locked = False
        elif self._replace_operand and self._last_kind() in _ENDS_OPERAND:
            self._pop_operand()
            self._replace_operand = False
            self._entry = "0"
        else:
            self._reset()

    @_action
    def all_clear(self) -> None:
        """AC: clear the whole calculation. Memory and history are kept."""
        self._reset()

    @_action
    def backspace(self) -> None:
        if self._after_result:
            self._result_expression = ""  # Keep the value; dismiss the sum.
            return
        if self._entry is not None:
            self._entry = self._entry[:-1]
            self._entry_locked = False
            if self._entry in ("", "-"):
                self._entry = None
                self._shown = Decimal(0)
            return
        last = self._last_kind()
        if last is None:
            return
        if self._replace_operand or last in _POSTFIX_KINDS:
            self._pop_operand()
            self._replace_operand = False
        elif last == NUM:
            self._edit_last_number()
            return
        else:
            self._tokens.pop()
        self._refresh_shown()

    def _edit_last_number(self) -> None:
        """Turn the last number back into an entry so it can be edited."""
        value = self._tokens.pop().value
        assert value is not None
        text = format_number(value).replace(",", "")
        if "e" in text or Decimal(text) != value:
            self._refresh_shown()  # Rounded or scientific: remove it entirely.
        else:
            self._entry = text[:-1]
            if self._entry in ("", "-"):
                self._entry = None
                self._shown = Decimal(0)

    # --- Functions ----------------------------------------------------------

    @_action
    def percent(self) -> None:
        """Mark the current number as a percentage.

        ``50 %`` is 0.5, ``200 + 10 %`` is 220 and ``200 × 10 %`` is 20.
        """
        operand = self._take_operand()
        if len(operand) > MAX_OPERAND_TOKENS:
            operand = [_num(self._evaluate(operand))]
        if operand[0].kind == SQRT:
            # √ would otherwise take the percent inside: √(9)% must be 3%.
            operand = [TOKEN_LP, *operand, TOKEN_RP]
        fraction = self._evaluate([*operand, TOKEN_PCT])
        base = self._percent_base()
        self._tokens.extend([*operand, TOKEN_PCT])
        self._shown = _round_result(base * fraction) if base is not None else fraction
        self._replace_operand = True

    def _percent_base(self) -> Optional[Decimal]:
        """The value a percentage is taken of, when it follows + or −."""
        tokens = self._tokens
        if not tokens or tokens[-1].kind != OP or tokens[-1].text not in "+-":
            return None
        if not _is_binary_position(tokens, len(tokens) - 1):
            return None
        # Only look back as far as the enclosing open parenthesis.
        depth = 0
        start = 0
        for index in range(len(tokens) - 2, -1, -1):
            depth += (tokens[index].kind == RP) - (tokens[index].kind == LP)
            if depth < 0:
                start = index + 1
                break
        return self._evaluate(tokens[start:-1])

    @_action
    def toggle_sign(self) -> None:
        if self._after_result:
            value = -self._shown
            self._reset()
            self._tokens = [_num(value)]
            self._shown = value
            self._replace_operand = True
            return
        if self._entry is not None:
            if self._entry.startswith("-"):
                self._entry = self._entry[1:]
            else:
                self._entry = "-" + self._entry
            return
        last = self._last_kind()
        if last in _ENDS_OPERAND:
            operand = self._pop_operand()
            if len(operand) == 2 and operand[0].kind == NUM and last == PCT:
                # Keep it a percentage, so 200 + 10% becomes 200 + −10%.
                self._tokens.extend([_num(-operand[0].value), TOKEN_PCT])
                self._shown = -self._shown
                self._replace_operand = True
                return
            if len(operand) == 1 and _is_constant(operand[0]):
                negated = [_op("-"), operand[0]]  # −π keeps its symbol.
            elif len(operand) == 1:
                negated = [_num(-operand[0].value)]
            elif operand[0].kind == OP and operand[0].text == "-":
                negated = operand[1:]  # Toggling twice removes the minus.
            else:
                negated = [_op("-"), TOKEN_LP, *operand, TOKEN_RP]
            self._push_function_result(negated)
        elif last == OP and _is_binary_position(self._tokens, len(self._tokens) - 1):
            self._insert_value(-self._shown)
            self._replace_operand = True
        else:
            self._entry = "-0"  # Lets the user type a negative number directly.

    @_action
    def square_root(self) -> None:
        operand = self._take_operand()
        self._push_function_result([TOKEN_SQRT, TOKEN_LP, *operand, TOKEN_RP])

    @staticmethod
    def _as_postfix_operand(operand: list[Token]) -> list[Token]:
        """Add brackets, unless a symbol written after the operand would
        already apply to all of it."""
        if len(operand) == 1 and operand[0].kind == NUM and operand[0].value >= 0:
            return operand
        if operand[0].kind == LP:
            depth = 0
            for index, token in enumerate(operand):
                depth += (token.kind == LP) - (token.kind == RP)
                if depth == 0:
                    if index == len(operand) - 1:
                        return operand  # One bracketed group already.
                    break
        return [TOKEN_LP, *operand, TOKEN_RP]

    @_action
    def square(self) -> None:
        operand = self._as_postfix_operand(self._take_operand())
        self._push_function_result([*operand, TOKEN_SQ])

    @_action
    def reciprocal(self) -> None:
        operand = self._take_operand()
        inner = operand if len(operand) == 1 else [TOKEN_LP, *operand, TOKEN_RP]
        one = _num(Decimal(1))
        self._push_function_result([TOKEN_LP, one, _op("/"), *inner, TOKEN_RP])

    # --- Scientific functions -----------------------------------------------

    @_action
    def apply_function(self, name: str) -> None:
        """sin, cos, tan, asin, acos, atan, log, ln or cbrt of the operand."""
        if name not in _FUNCTION_LABELS:
            return
        operand = self._take_operand()
        self._push_function_result([Token(FUNC, name), TOKEN_LP, *operand, TOKEN_RP])

    @_action
    def factorial(self) -> None:
        operand = self._as_postfix_operand(self._take_operand())
        self._push_function_result([*operand, TOKEN_FACT])

    @_action
    def raise_base(self, base: Token) -> None:
        """10ˣ and eˣ: raise ``base`` to the operand."""
        operand = self._take_operand()
        if len(operand) != 1:
            operand = [TOKEN_LP, *operand, TOKEN_RP]
        elif operand[0].value < 0:
            operand = [_op("-"), _num(-operand[0].value)]
        # The outer parentheses keep the power together as one operand.
        self._push_function_result([TOKEN_LP, base, TOKEN_POWER, *operand, TOKEN_RP])

    @_action
    def insert_constant(self, name: str) -> None:
        """Place π or e as the current operand."""
        if name in CONSTANTS:
            self._insert_operand(CONSTANTS[name])

    # --- Memory -------------------------------------------------------------

    def _finish_entry_for_memory(self) -> Decimal:
        """Read the current value; the next digit will start a new number."""
        if self._entry is not None:
            self._entry_locked = True
        return self.current_value

    @_action
    def memory_clear(self) -> None:
        self.memory = None

    @_action
    def memory_recall(self) -> None:
        if self.memory is not None:
            self._insert_value(self.memory)

    @_action
    def memory_add(self) -> None:
        self._memory_change(self._finish_entry_for_memory())

    @_action
    def memory_subtract(self) -> None:
        self._memory_change(-self._finish_entry_for_memory())

    def _memory_change(self, amount: Decimal) -> None:
        current = self.memory if self.memory is not None else Decimal(0)
        tokens = [_num(current), _op("+"), _num(amount)]
        self.memory = self._evaluate(tokens)

    # --- Loading values from outside ----------------------------------------

    @_action
    def load_value(self, text: str) -> None:
        """Load a value (from the history) as the current operand."""
        self._insert_value(Decimal(text))

    def load_expression(self, text: str) -> bool:
        """Replace the calculation with an earlier one, ready to edit.

        ``text`` is an expression as the app displays it, such as ``12 + 3``.
        Unlike ``paste``, nothing is evaluated to a result: the expression is
        simply put back, with its last number open for typing or deleting.
        Returns False, changing nothing, if the text can't be understood.
        """
        self.limit_reached = False
        try:
            tokens = tokenize(text.strip().removesuffix("=").strip())
            self._evaluate([*tokens, *[TOKEN_RP] * self._count_unclosed(tokens)])
        except DomainError:
            pass  # A calculation that ended in an error can still be edited.
        except DivideByZeroError:
            pass
        except CalcError:
            return False
        if not tokens or len(tokens) > MAX_TOKENS:
            return False
        self._reset()
        self._tokens = tokens
        last = tokens[-1]
        text = plain_number(last.value) if last.kind == NUM else ""
        can_retype = (
            last.kind == NUM
            and not _is_constant(last)
            and last.value >= 0
            and "e" not in text
            and Decimal(text) == last.value
        )
        if can_retype:
            # Reopen the last number, so digits and Delete carry on from it.
            self._tokens.pop()
            self._entry = text
        else:
            self._refresh_shown()
        return True

    def paste(self, text: str) -> bool:
        """Paste a number or expression. Returns False, changing nothing, if
        the text isn't valid. Text like "1/0" is valid and shows its error.
        """
        self.limit_reached = False
        if self._error is not None:
            self._reset()
        cleaned = text.strip()
        if len(cleaned) > MAX_PASTE_LENGTH:
            self.limit_reached = True
            return False
        if not cleaned:
            return False
        try:
            tokens = tokenize(cleaned)
        except CalcError:
            return False
        tokens.extend([TOKEN_RP] * self._count_unclosed(tokens))
        if len(self._tokens) + len(tokens) + 2 > MAX_TOKENS:
            self.limit_reached = True
            return False
        try:
            value = self._evaluate(tokens)
        except (DivideByZeroError, DomainError, NumberTooLargeError) as error:
            self._after_result = False
            self._entry = None
            self._tokens = tokens
            self._fail(str(error))
            return True
        except CalcError:
            return False

        if len(tokens) == 1 and tokens[0].kind == NUM:
            self._insert_value(value)
            return True
        self._insert_value(Decimal(0))
        self._tokens.pop()
        if self._tokens:
            tokens = [TOKEN_LP, *tokens, TOKEN_RP]  # 5 × (pasted expression).
        self._tokens.extend(tokens)
        self._shown = value
        self._replace_operand = self._last_kind() == RP
        return True

    @staticmethod
    def _count_unclosed(tokens: list[Token]) -> int:
        depth = 0
        for token in tokens:
            depth += (token.kind == LP) - (token.kind == RP)
            if depth < 0:
                return 0  # Stray ")": leave it for the parser to reject.
        return depth

    # --- Single entry point used by the UI ----------------------------------

    def press(self, key: str) -> None:
        """Press a key by name: a digit, operator, or an id such as ``sqrt``."""
        self.limit_reached = False
        handlers: dict[str, Callable[[], None]] = {
            ".": self.input_decimal,
            "(": self.open_paren,
            ")": self.close_paren,
            "=": self.equals,
            "%": self.percent,
            "C": self.clear_entry,
            "AC": self.all_clear,
            "backspace": self.backspace,
            "negate": self.toggle_sign,
            "sqrt": self.square_root,
            "square": self.square,
            "reciprocal": self.reciprocal,
            "fact": self.factorial,
            "pow10": lambda: self.raise_base(_num(Decimal(10))),
            "exp": lambda: self.raise_base(CONSTANTS["e"]),
            "pi": lambda: self.insert_constant("pi"),
            "e": lambda: self.insert_constant("e"),
            "MC": self.memory_clear,
            "MR": self.memory_recall,
            "M+": self.memory_add,
            "M-": self.memory_subtract,
        }
        if key in handlers:
            handlers[key]()
        elif key in _FUNCTION_LABELS:
            self.apply_function(key)
        elif key in tuple("0123456789"):
            self.input_digit(key)
        elif key in _OPERATOR_ALIASES:
            self.input_operator(key)
