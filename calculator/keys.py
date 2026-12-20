"""The keypad layout, keyboard shortcuts and key-event translation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent


# Each entry: (label, engine key, colour role, tooltip).
BUTTON_ROWS: tuple[tuple[tuple[str, str, str, str], ...], ...] = (
    (
        ("MC", "MC", "memory", "Clear memory  (L)"),
        ("MR", "MR", "memory", "Recall memory  (K)"),
        ("M+", "M+", "memory", "Add to memory  (M)"),
        ("M−", "M-", "memory", "Subtract from memory  (Shift+M)"),
        ("⌫", "backspace", "memory", "Delete  (Backspace)"),
    ),
    (
        ("AC", "AC", "function", "All clear  (A)"),
        ("C", "C", "function", "Clear entry  (Esc or C)"),
        ("(", "(", "function", "Open parenthesis, key: ("),
        (")", ")", "function", "Close parenthesis, key: )"),
        ("÷", "/", "operator", "Divide  (/)"),
    ),
    (
        ("√", "sqrt", "function", "Square root  (R)"),
        ("7", "7", "digit", ""),
        ("8", "8", "digit", ""),
        ("9", "9", "digit", ""),
        ("×", "*", "operator", "Multiply  (* or X)"),
    ),
    (
        ("x²", "square", "function", "Square  (Q)"),
        ("4", "4", "digit", ""),
        ("5", "5", "digit", ""),
        ("6", "6", "digit", ""),
        ("−", "-", "operator", "Subtract  (-)"),
    ),
    (
        ("¹⁄ₓ", "reciprocal", "function", "Reciprocal, 1/x  (I)"),
        ("1", "1", "digit", ""),
        ("2", "2", "digit", ""),
        ("3", "3", "digit", ""),
        ("+", "+", "operator", "Add  (+)"),
    ),
    (
        ("%", "%", "function", "Percent  (%)"),
        ("±", "negate", "function", "Change sign  (N)"),
        ("0", "0", "digit", ""),
        (".", ".", "digit", ""),
        ("=", "=", "equals", "Equals  (Enter or =)"),
    ),
)



@dataclass(frozen=True)
class ScientificKey:
    """A scientific button, with the function it becomes while 2nd is on."""

    label: str
    key: str
    tooltip: str
    second_label: str = ""
    second_key: str = ""
    second_tooltip: str = ""


# "second" and "angle" are handled by the window, not the engine.
SCIENTIFIC_ROWS: tuple[tuple[ScientificKey, ...], ...] = (
    (
        ScientificKey("2nd", "second", "More functions"),
        ScientificKey("sin", "sin", "Sine  (S)", "sin⁻¹", "asin", "Inverse sine  (Shift+S)"),
        ScientificKey("cos", "cos", "Cosine  (O)", "cos⁻¹", "acos", "Inverse cosine  (Shift+O)"),
        ScientificKey("tan", "tan", "Tangent  (G)", "tan⁻¹", "atan", "Inverse tangent  (Shift+G)"),
        ScientificKey("Deg", "angle", "Degrees or radians  (D)"),
    ),
    (
        ScientificKey("log", "log", "Log base 10", "10ˣ", "pow10", "10 to the power"),
        ScientificKey("ln", "ln", "Natural log", "eˣ", "exp", "e to the power"),
        ScientificKey("xʸ", "^", "Power  (^)", "ʸ√x", "root", "Root: x, then this, then y"),
        ScientificKey("n!", "fact", "Factorial  (!)", "∛x", "cbrt", "Cube root"),
        ScientificKey("π", "pi", "Pi  (P)", "e", "e", "Euler's number  (E)"),
    ),
)

# Keys identified by the text they type.
TEXT_KEYS = {
    **{digit: digit for digit in "0123456789"},
    ".": ".",
    ",": ".",
    "+": "+",
    "-": "-",
    "−": "-",
    "*": "*",
    "×": "*",
    "x": "*",
    "X": "*",
    "/": "/",
    "÷": "/",
    "=": "=",
    "%": "%",
    "(": "(",
    ")": ")",
    "^": "^",
    "!": "fact",
}

# Letter shortcuts. The Shift state is checked first, for M- versus M+.
LETTER_KEYS = {
    Qt.Key.Key_A: "AC",
    Qt.Key.Key_C: "C",
    Qt.Key.Key_N: "negate",
    Qt.Key.Key_R: "sqrt",
    Qt.Key.Key_Q: "square",
    Qt.Key.Key_I: "reciprocal",
    Qt.Key.Key_M: "M+",
    Qt.Key.Key_K: "MR",
    Qt.Key.Key_L: "MC",
    Qt.Key.Key_S: "sin",
    Qt.Key.Key_O: "cos",
    Qt.Key.Key_G: "tan",
    Qt.Key.Key_P: "pi",
    Qt.Key.Key_E: "e",
}

# The same letters with Shift held.
SHIFT_LETTER_KEYS = {
    Qt.Key.Key_M: "M-",
    Qt.Key.Key_S: "asin",
    Qt.Key.Key_O: "acos",
    Qt.Key.Key_G: "atan",
}

# Letters for keys found only on the scientific rows. In other modes they do
# nothing, so a stray key can't change the calculation out of sight.
SCIENTIFIC_LETTERS = {Qt.Key.Key_S, Qt.Key.Key_O, Qt.Key.Key_G, Qt.Key.Key_P, Qt.Key.Key_E}

SPECIAL_KEYS = {
    Qt.Key.Key_Return: "=",
    Qt.Key.Key_Enter: "=",
    Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Delete: "backspace",
    Qt.Key.Key_Escape: "C",
}


def engine_key_for_event(event: QKeyEvent, scientific: bool = True) -> Optional[str]:
    """Translate a key event to an engine key, or None if it isn't one.
    Without ``scientific``, the letters for the scientific rows are ignored."""
    modifiers = event.modifiers()
    # On macOS, Qt's ControlModifier is Cmd. Those belong to the menu bar.
    command_like = (
        Qt.KeyboardModifier.ControlModifier
        | Qt.KeyboardModifier.MetaModifier
        | Qt.KeyboardModifier.AltModifier
    )
    if modifiers & command_like:
        return None
    key = Qt.Key(event.key())
    if key in SPECIAL_KEYS:
        return SPECIAL_KEYS[key]
    if not scientific and key in SCIENTIFIC_LETTERS:
        return None
    if modifiers & Qt.KeyboardModifier.ShiftModifier and key in SHIFT_LETTER_KEYS:
        return SHIFT_LETTER_KEYS[key]
    if event.text() in TEXT_KEYS:
        return TEXT_KEYS[event.text()]
    return LETTER_KEYS.get(key)


# Shown by Help > Keyboard Shortcuts. Keep in step with the README.
KEYBOARD_SHORTCUTS = (
    ("Digits, decimal point", "0–9, ."),
    ("Add, subtract", "+, -"),
    ("Multiply, divide", "* or X, /"),
    ("Equals", "Enter or ="),
    ("Parentheses", "(, )"),
    ("Percent", "%"),
    ("Delete last character", "Backspace"),
    ("Clear entry", "Esc or C"),
    ("All clear", "A"),
    ("Change sign", "N"),
    ("Square root", "R"),
    ("Square", "Q"),
    ("Reciprocal (1/x)", "I"),
    ("Memory add, subtract", "M, Shift+M"),
    ("Memory recall, clear", "K, L"),
    ("Power, factorial", "^, !"),
    ("Scientific: sin, cos, tan", "S, O, G"),
    ("Scientific: inverse sin, cos, tan", "Shift+S, Shift+O, Shift+G"),
    ("Scientific: pi, Euler's number", "P, E"),
    ("Scientific: degrees or radians", "D"),
    ("Standard, Scientific, Convert mode", "Cmd+1, Cmd+2, Cmd+3"),
    ("Convert: category", "Cmd+Shift+K"),
    ("Convert: from unit, to unit", "Cmd+[, Cmd+]"),
    ("Convert: swap units", "Cmd+Shift+S"),
    ("Convert: copy converted value", "Cmd+Option+C"),
    ("Convert: use in calculator", "Cmd+Enter"),
    ("Compact mode", "Cmd+Shift+C"),
    ("Always on top", "Cmd+Shift+T"),
    ("Settings", "Cmd+,"),
    ("Copy result", "Cmd+C"),
    ("Paste number or expression", "Cmd+V"),
    ("Show or hide history", "H or Cmd+Y"),
    ("Find in history", "Cmd+F"),
    ("Undo, redo", "Cmd+Z, Cmd+Shift+Z"),
    ("Export history", "Cmd+Shift+E"),
    ("Change appearance", "T"),
    ("Minimize window", "Cmd+M"),
    ("Close window", "Cmd+W"),
)


# What VoiceOver says for each keypad button. Digits are read as they are.
SPOKEN_NAMES = {
    "MC": "Memory clear",
    "MR": "Memory recall",
    "M+": "Memory add",
    "M-": "Memory subtract",
    "backspace": "Delete",
    "AC": "All clear",
    "C": "Clear",
    "(": "Open parenthesis",
    ")": "Close parenthesis",
    "/": "Divide",
    "*": "Multiply",
    "-": "Subtract",
    "+": "Add",
    "=": "Equals",
    "sqrt": "Square root",
    "square": "Square",
    "reciprocal": "Reciprocal",
    "%": "Percent",
    "negate": "Change sign",
    ".": "Decimal point",
    "sin": "Sine",
    "cos": "Cosine",
    "tan": "Tangent",
    "asin": "Inverse sine",
    "acos": "Inverse cosine",
    "atan": "Inverse tangent",
    "log": "Log base ten",
    "ln": "Natural log",
    "pow10": "Ten to the power",
    "exp": "e to the power",
    "^": "Power",
    "root": "Root",
    "fact": "Factorial",
    "cbrt": "Cube root",
    "pi": "Pi",
    "e": "Eulers number",
    "second": "Second functions",
}
