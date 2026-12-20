"""Sizes, timings and names shared by the main window's modules."""

from PySide6.QtCore import QSize

DEFAULT_WINDOW_SIZE = QSize(380, 640)
TRANSIENT_MESSAGE_MS = 1400
VALUE_TEXT_PIXELS = 76
PREVIEW_TEXT_PIXELS = 20  # The grey answer shown while typing.
PREVIEW_HEIGHT = 24
ERROR_TEXT_PIXELS = 32  # Errors should be readable, not shouted.

# The keypads the window can show, in the order of the mode switch.
VIEW_STANDARD, VIEW_SCIENTIFIC, VIEW_CONVERT = "standard", "scientific", "convert"
VIEW_MODES = (VIEW_STANDARD, VIEW_SCIENTIFIC, VIEW_CONVERT)
VIEW_LABELS = {
    VIEW_STANDARD: "Standard",
    VIEW_SCIENTIFIC: "Scientific",
    VIEW_CONVERT: "Convert",
}
# Height of the scientific rows before the window has been laid out.
DEFAULT_SCIENTIFIC_HEIGHT = 116
MODE_ANIMATION_MS = 180
RESULT_SETTLE_MS = 160  # A new result fading and rising into place.
ROWS_GAP = 8  # The spacing between the scientific rows and the keypad.
MAX_UNDO = 200  # Steps of Undo kept.
COMPACT_SIZE = QSize(300, 430)
# Shares of spare height. The keypad's six rows are 3 + 5 × 5 = 28 shares (in
# quarters, to keep these whole numbers), the two scientific rows 8, and the
# display takes a quarter as much as the keypad.
KEYPAD_SHARES = 28 * 4
SCIENTIFIC_SHARES = 8 * 4
DISPLAY_STRETCH = 28

PROJECT_URL = "https://github.com/yashwanted/Calculator-App"
LATEST_RELEASE_URL = f"{PROJECT_URL}/releases/latest"
