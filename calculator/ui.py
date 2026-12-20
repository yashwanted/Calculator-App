"""The main window and app start-up.

All arithmetic lives in ``calculator.engine``. The window only forwards key
presses to it and renders whatever it reports. ``MainWindow`` is put together
from mixins, one per area: ``window_layout`` (widgets, sizes, themes),
``motion`` (modes and sliding panels), ``menus``, ``actions`` (keys, undo,
copy and paste) and ``online`` (currency rates and updates). This module keeps
the window's state, the display, converting, history and settings.
"""

from __future__ import annotations

import json
import logging
import sys
from decimal import Decimal, InvalidOperation
from typing import Optional

from PySide6.QtCore import (
    QByteArray,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QDesktopServices,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMainWindow,
    QWidget,
)

from . import __version__
from .engine import (
    DEGREES,
    INVALID_INPUT_MESSAGE,
    RADIANS,
    TOO_LONG_MESSAGE,
    Calculator,
    format_number,
    plain_number,
)
from . import history as history_module
from . import numfmt, rates, updates
from .convert_panel import RECENT_UNITS
from .history import KIND_CALCULATION, KIND_CONVERSION, HistoryEntry, HistoryStore
from .history_panel import HISTORY_PANEL_WIDTH
from .icon import make_app_icon
from .settings_window import MAX_DECIMAL_PLACES, SettingsWindow
from .keys import ScientificKey
from .theme import (
    DARK_THEME,
    MODE_SYSTEM,
    THEME_MODES,
)
from .widgets import CalcButton

from .window_constants import (
    COMPACT_SIZE,
    RESULT_SETTLE_MS,
    VALUE_TEXT_PIXELS,
    ERROR_TEXT_PIXELS,
    VIEW_STANDARD,
    VIEW_SCIENTIFIC,
    VIEW_CONVERT,
    VIEW_MODES,
    MODE_ANIMATION_MS,
    PROJECT_URL,
)
from .window_layout import LayoutMixin
from .motion import MotionMixin
from .menus import MenusMixin
from .actions import ActionsMixin
from .online import OnlineMixin

# What other modules, the tests and the packaging scripts take from here.
__all__ = [
    "COMPACT_SIZE",
    "INVALID_INPUT_MESSAGE",
    "MODE_ANIMATION_MS",
    "PROJECT_URL",
    "RESULT_SETTLE_MS",
    "TOO_LONG_MESSAGE",
    "VIEW_CONVERT",
    "VIEW_SCIENTIFIC",
    "VIEW_STANDARD",
    "MainWindow",
    "create_application",
    "open_url",
    "run",
]

logger = logging.getLogger(__name__)


# --- Main window ------------------------------------------------------------


class MainWindow(
    LayoutMixin, MotionMixin, MenusMixin, ActionsMixin, OnlineMixin, QMainWindow
):
    def __init__(
        self,
        settings: Optional[QSettings] = None,
        history: Optional[HistoryStore] = None,
        online: bool = False,
    ):
        """``online`` allows the automatic network requests (currency rates and
        the update check) that Settings also controls. It is off by default so
        that tests, and anything else creating a window, never use the network
        unasked; ``run`` turns it on."""
        super().__init__()
        self.setWindowTitle("Calculator")
        self.setObjectName("mainWindow")

        self.engine = Calculator()
        self.settings = settings if settings is not None else QSettings()
        self.history = history if history is not None else HistoryStore()
        self.online = online
        # Exchange rates are cached beside the history file.
        self.rates_store = rates.RatesStore(self.history.path.parent / "rates.json")
        # Replaceable in tests: how the network is reached, and how work is
        # moved off the window's thread.
        self.fetch_rates = rates.download
        self.fetch_release = updates.latest_release
        self.run_in_background = self._run_on_thread
        self._rates_busy = False
        self._update_busy = False
        self._manual_update_pending = False  # Help > Check for Updates waits.
        self._pending_release: Optional[updates.Release] = None
        self.theme = DARK_THEME
        self.buttons: dict[str, CalcButton] = {}
        self._applying_mode = False
        self._view_mode = VIEW_STANDARD
        # The keypad mode to return to from Convert's "Use in Calculator".
        self._calculator_mode = VIEW_STANDARD
        self._second = False  # Whether the scientific keys show their 2nd functions.
        self._scientific_keys: list[tuple[CalcButton, ScientificKey]] = []
        # A mode switch in progress: (the animation, what to do when it ends).
        self._mode_animation: Optional[tuple[QVariantAnimation, object]] = None
        # For each open panel: the window's height before and after it opened.
        self._heights_around_panels: dict[QWidget, tuple[int, int]] = {}
        self.number_format = numfmt.format_for(self.settings.value("numberFormat", ""))
        self.always_on_top = self.settings.value("alwaysOnTop", False, type=bool)
        self.auto_updates = self.settings.value("checkUpdates", True, type=bool)
        self.auto_rates = self.settings.value("downloadRates", True, type=bool)
        # Whether the answer so far shows, in grey, while typing.
        self.live_answer = self.settings.value("liveAnswer", True, type=bool)
        self._compact = False
        # What compact mode put away: (geometry, history open).
        self._normal_state: Optional[tuple[QByteArray, bool]] = None
        # While zoomed or full screen: what showed, and the keypad's height.
        self._parts_before_zoom: Optional[tuple[dict[str, bool], int, int, QSize]] = None
        # Undo and redo. Each undo step is ("engine", snapshot) or ("history", None).
        self._undo_stack: list[tuple[str, Optional[tuple]]] = []
        self._redo_stack: list[tuple] = []
        self._settings_window: Optional[SettingsWindow] = None
        places = self.settings.value("decimalPlaces", -1, type=int)
        self.engine.decimal_places = (
            places if 0 <= places <= MAX_DECIMAL_PLACES else None
        )
        self.engine.memory = self._read_saved_memory()
        self._saved_memory = self.engine.memory

        # Short-lived messages shown in place of the normal display text.
        self._value_message: Optional[str] = None
        self._expression_message: Optional[str] = None
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(self._clear_messages)

        self._build_ui()
        self._build_menus()
        self.history_panel.set_panel_width(
            self.settings.value("historyWidth", HISTORY_PANEL_WIDTH, type=int)
        )

        # Everything is restored from settings before the window first appears.
        mode = str(self.settings.value("theme", MODE_SYSTEM))
        self._theme_mode = mode if mode in THEME_MODES else MODE_SYSTEM
        self._apply_theme_mode()
        hints = QGuiApplication.styleHints()
        hints.colorSchemeChanged.connect(lambda _scheme: self._refresh_theme())
        hints.accessibility().contrastPreferenceChanged.connect(
            lambda _preference: self._refresh_theme()
        )
        self.history_panel.setVisible(
            self.settings.value("historyOpen", False, type=bool)
        )
        self._sync_history_controls()
        angle = str(self.settings.value("angleMode", DEGREES))
        self.engine.angle_mode = angle if angle in (DEGREES, RADIANS) else DEGREES
        view = str(self.settings.value("viewMode", VIEW_STANDARD))
        self._view_mode = view if view in VIEW_MODES else VIEW_STANDARD
        calculator_mode = str(self.settings.value("calculatorMode", self._view_mode))
        if calculator_mode in (VIEW_STANDARD, VIEW_SCIENTIFIC):
            self._calculator_mode = calculator_mode
        self._apply_rates(refresh=False)
        self._restore_conversion()
        self._sync_currency_note()
        self._show_mode_panels()
        self._sync_view_controls()
        self._sync_scientific_keys()
        self._apply_number_format()
        if self.always_on_top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.always_on_top_action.setChecked(self.always_on_top)
        self._restore_geometry()
        if self.settings.value("compact", False, type=bool):
            self.set_compact(True)
        self._refresh()
        if self.online:
            # After the window is up: neither request may delay start-up.
            QTimer.singleShot(0, self._start_automatic_requests)

    def _open_url(self, url: str) -> None:
        open_url(url)  # Looked up when called, so tests can replace it.

    def _read_saved_memory(self) -> Optional[Decimal]:
        text = str(self.settings.value("memory", ""))
        try:
            value = Decimal(text) if text else None
        except InvalidOperation:
            return None
        return value if value is not None and value.is_finite() else None

    @property
    def theme_mode(self) -> str:
        return self._theme_mode

    # --- Converting ---------------------------------------------------------

    def _restore_conversion(self) -> None:
        """Bring back the last category, and the units used in each one."""
        panel = self.convert_panel
        try:
            saved = json.loads(str(self.settings.value("convertPairs", "{}")))
        except ValueError:
            saved = {}
        if isinstance(saved, dict):
            for key, pair in saved.items():
                if isinstance(pair, list) and len(pair) == 2:
                    panel.pairs[str(key)] = (str(pair[0]), str(pair[1]))
        try:
            recent = json.loads(str(self.settings.value("convertRecent", "{}")))
        except ValueError:
            recent = {}
        if isinstance(recent, dict):
            for key, unit_keys in recent.items():
                if isinstance(unit_keys, list):
                    panel.recent[str(key)] = [str(unit) for unit in unit_keys][:RECENT_UNITS]
        saved_category = self.settings.value("convertCategory", panel.category.key)
        panel.set_category(saved_category, notify=False, remember=False)
        if panel.category.key != saved_category:
            # Unknown category: still pick up the saved units for this one.
            panel.set_category(panel.category.key, notify=False, remember=False)

    def _conversion_changed(self) -> None:
        panel = self.convert_panel
        if not panel.substituted:
            panel.pairs[panel.category.key] = (panel.source.key, panel.target.key)
        self.settings.setValue("convertCategory", panel.category.key)
        self.settings.setValue("convertPairs", json.dumps(panel.pairs))
        self.settings.setValue("convertRecent", json.dumps(panel.recent))
        self._sync_currency_note()
        if panel.category.key == rates.CATEGORY_KEY:
            self._refresh_rates_if_due()
        self._refresh()

    def _in_convert_mode(self, action) -> None:
        """Run a Convert menu command, switching to Convert mode first."""
        if self._view_mode != VIEW_CONVERT or self._compact:
            # Also leaves compact mode, which hides the converter.
            self.set_view_mode(VIEW_CONVERT, animate=False)
        action()

    def _log_conversion(self) -> None:
        """Add the conversion on screen to the history, once."""
        panel = self.convert_panel
        panel.set_value(self.engine.live_value())
        if panel.value is None or panel.result is None:
            return
        places = panel.target.places
        # With the typographic minus, as calculations have: −40 °C. (A plain
        # hyphen also makes spreadsheets read an exported "-40 °C" as a formula.)
        value = format_number(panel.value).replace("-", "−")
        converted = format_number(panel.shown_result(), places).replace("-", "−")
        expression = f"{value} {panel.source.symbol} ="
        result = f"{converted} {panel.target.symbol}"
        latest = self.history.entries[0] if self.history.entries else None
        if (
            latest is not None
            and latest.kind == KIND_CONVERSION
            and (latest.expression, latest.result) == (expression, result)
        ):
            return  # Pressing "=" again on the same conversion.
        self.history.add(expression, result, str(panel.result), kind=KIND_CONVERSION)
        self.history_panel.forget_undo()
        self.history_panel.refresh()
        self.announce(f"{panel.source_text()} is {panel.result_text()}")

    def copy_converted_value(self) -> None:
        """Copy the converted number, without its unit or digit grouping."""
        result = self.convert_panel.result
        if self._view_mode != VIEW_CONVERT or result is None:
            return
        panel = self.convert_panel
        text = format_number(panel.shown_result(), panel.target.places).replace(",", "")
        QGuiApplication.clipboard().setText(
            text.replace(".", self.number_format.decimal)
        )
        self._show_feedback("Copied")

    def use_converted_value(self) -> None:
        """Take the converted value back to the calculator as a new number."""
        result = self.convert_panel.result
        if self._view_mode != VIEW_CONVERT or result is None:
            return
        before = self.engine.snapshot()
        self.engine.all_clear()
        self.engine.load_value(str(result))
        self._remember(before)
        self.set_view_mode(self._calculator_mode)
        self._clear_messages(refresh=False)
        self._refresh()

    def _sync_view_controls(self) -> None:
        self.mode_switch.set_index(VIEW_MODES.index(self._view_mode))
        self.view_actions[self._view_mode].setChecked(True)

    # --- Rendering ----------------------------------------------------------

    def _refresh(self) -> None:
        """Copy the engine's state to the screen."""
        engine = self.engine
        shown = engine.display if engine.error else self._localized(engine.display)
        value = self._value_message or shown.replace("-", "−")
        is_error = self._value_message is not None or engine.error is not None
        self.value_label.set_text(value)
        self.value_label.set_color(self.theme.error if is_error else self.theme.text)
        self.value_label.set_max_pixels(
            ERROR_TEXT_PIXELS if is_error else VALUE_TEXT_PIXELS
        )
        self.value_label.setAccessibleName(value if is_error else f"Result {value}")

        full_expression = self._localized(engine.expression)
        expression = self._expression_message or full_expression
        self.expression_label.set_text(expression)
        self.expression_label.setToolTip(full_expression)
        self.expression_label.setAccessibleName(expression)
        self.expression_label.set_color(
            self.theme.accent if self._expression_message else self.theme.muted
        )

        self._refresh_preview()

        self.memory_indicator.setVisible(engine.has_memory)
        memory = self._localized(engine.memory_display).replace("-", "−")
        self.memory_indicator.setToolTip(f"Memory: {memory}")
        self.buttons["MC"].setEnabled(engine.has_memory)
        self.buttons["MR"].setEnabled(engine.has_memory)
        if self._view_mode == VIEW_CONVERT:
            self.convert_panel.set_value(engine.live_value())
        if engine.memory != self._saved_memory:
            # Kept between launches, so saved as soon as it changes.
            self._saved_memory = engine.memory
            self.settings.setValue(
                "memory", "" if engine.memory is None else str(engine.memory)
            )

    def _refresh_preview(self) -> None:
        """The grey answer under the display: what "=" would give so far.
        Not in Convert, which shows its own result, nor during a message."""
        preview = None
        if (
            self.live_answer
            and self._view_mode != VIEW_CONVERT
            and self._value_message is None
        ):
            preview = self.engine.preview_value()
        if preview is None:
            text = ""
        else:
            shown = format_number(preview, self.engine.decimal_places)
            text = "= " + self._localized(shown).replace("-", "−")
        self.preview_label.set_text(text)
        self.preview_label.set_color(self.theme.muted)
        self.preview_label.setAccessibleName(f"Answer so far {text[2:]}" if text else "")

    # --- Number format ------------------------------------------------------

    def _localized(self, text: str) -> str:
        """Engine text, rewritten with the chosen separators."""
        return numfmt.localize(text, self.number_format)

    def _history_result(self, entry: HistoryEntry) -> str:
        """An entry's result, in the current number format and decimal places."""
        if entry.kind == KIND_CALCULATION:
            try:
                value = Decimal(entry.value)
            except InvalidOperation:
                return self._localized(entry.result)
            return self._localized(format_number(value, self.engine.decimal_places))
        return self._localized(entry.result)

    def _history_copy_text(self, entry: HistoryEntry) -> str:
        """What Copy Result puts on the clipboard: no grouping, full value."""
        if entry.kind == KIND_CALCULATION:
            try:
                text = plain_number(Decimal(entry.value))
            except InvalidOperation:
                text = entry.result.replace(",", "")
            return text.replace(".", self.number_format.decimal)
        return self._localized(entry.result)

    def _format_converted(self, value: Decimal, places: Optional[int]) -> str:
        """A converted value: its unit's own decimal places if it has them
        (money), otherwise the Decimal places setting."""
        if places is None:
            places = self.engine.decimal_places
            if places is not None and not value.is_zero():
                if Decimal(format_number(value, places).replace(",", "")).is_zero():
                    places = None  # 1 mm in miles is not 0.00: show its digits.
        return self._localized(format_number(value, places))

    def _apply_number_format(self) -> None:
        """Bring everything showing numbers in line with the settings."""
        panel = self.history_panel
        panel.format_expression = self._localized
        panel.format_result = self._history_result
        panel.copy_result_text = self._history_copy_text
        panel.canonical_query = lambda text: numfmt.to_canonical(
            text, self.number_format
        )
        panel.refresh()
        self.convert_panel.format_value = self._format_converted
        self.buttons["."].set_label(self.number_format.decimal)
        self._refresh()

    def set_number_format(self, key: str) -> None:
        self.number_format = numfmt.format_for(key)
        self.settings.setValue("numberFormat", self.number_format.key)
        self._apply_number_format()
        self._sync_settings_window()

    def set_decimal_places(self, places: Optional[int]) -> None:
        """Fix the decimal places shown for results; None is automatic."""
        valid = places is not None and 0 <= places <= MAX_DECIMAL_PLACES
        self.engine.decimal_places = places if valid else None
        self.settings.setValue("decimalPlaces", places if valid else -1)
        self._apply_number_format()
        self._sync_settings_window()

    # --- Settings -----------------------------------------------------------

    def show_settings(self) -> None:
        if self._settings_window is None:
            self._settings_window = SettingsWindow(self)
        self._settings_window.sync()
        self._settings_window.show()
        self._settings_window.raise_()
        self._settings_window.activateWindow()

    def _sync_settings_window(self) -> None:
        if self._settings_window is not None:
            self._settings_window.sync()

    def set_always_on_top(self, on: bool) -> None:
        self.always_on_top = bool(on)
        self.settings.setValue("alwaysOnTop", self.always_on_top)
        self.always_on_top_action.setChecked(self.always_on_top)
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.always_on_top)
        if was_visible:
            self.show()  # Changing a window flag hides the window.
        self._sync_settings_window()

    def set_live_answer(self, on: bool) -> None:
        self.live_answer = bool(on)
        self.settings.setValue("liveAnswer", self.live_answer)
        self.preview_label.setVisible(self.live_answer and not self._compact)
        self._refresh()
        self._sync_settings_window()

    def reset_settings(self) -> None:
        """Back to how the app first starts. History and memory are kept."""
        self.set_theme_mode(MODE_SYSTEM)
        self.set_number_format(numfmt.DEFAULT_FORMAT.key)
        self.set_decimal_places(None)
        self.set_angle_mode(DEGREES)
        self.set_always_on_top(False)
        self.set_live_answer(True)
        self.set_auto_updates(True)
        self.set_auto_rates(True)
        self._sync_settings_window()

    # --- History ------------------------------------------------------------

    def _load_history_entry(self, entry: HistoryEntry) -> None:
        before = self.engine.snapshot()
        self.engine.load_value(entry.value)
        self._remember(before)
        self.setFocus()  # Typing carries on in the calculator, not the search.
        self._clear_messages(refresh=False)
        self._refresh()

    def _load_history_calculation(self, entry: HistoryEntry) -> None:
        """Put a past calculation back in the display, ready to edit."""
        before = self.engine.snapshot()
        if self.engine.load_expression(entry.calculation):
            self._remember(before)
            self.setFocus()
            self._clear_messages(refresh=False)
            self._refresh()
        else:
            self._show_feedback("Can't reuse this one")

    def _clear_history(self) -> None:
        self.history_panel.clear_history()

    def find_in_history(self) -> None:
        """Cmd+F: open the history panel and put the keyboard in its search."""
        self._set_history_open(True)
        self.history_panel.focus_search()

    def export_history(self) -> None:
        """Ask where to save, then write the history as CSV or plain text."""
        if not self.history.entries:
            self._show_feedback("No history to export")
            return
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Export History",
            "Calculator History.csv",
            "Spreadsheet, CSV (*.csv);;Plain text (*.txt)",
        )
        if path:
            self.write_history_export(path)

    def write_history_export(self, path: str) -> bool:
        """Write the history to ``path``: plain text for .txt, otherwise CSV."""
        entries = self.history.entries
        if path.lower().endswith(".txt"):
            text = history_module.to_text(entries)
            encoding = "utf-8"
        else:
            text = history_module.to_csv(entries)
            # The marker at the start tells Excel the file is UTF-8, so that
            # ×, ÷, −, ° and µ don't come out garbled.
            encoding = "utf-8-sig"
        try:
            with open(path, "w", encoding=encoding, newline="") as file:
                file.write(text)
        except OSError:
            logger.warning("Could not export the history to %s", path)
            self._show_feedback("Couldn't save the file")
            return False
        self._show_feedback("History exported")
        return True


def open_url(url: str) -> None:
    """Open a web page in the default browser."""
    if not QDesktopServices.openUrl(QUrl(url)):
        logger.warning("Could not open %s", url)


def set_macos_app_name(name: str) -> None:
    """Make the macOS menu bar say ``name`` rather than "Python".

    macOS reads the name from the running bundle's info dictionary, so it is
    updated here using the Objective-C runtime. Purely cosmetic: failure is fine.
    The packaged app doesn't need this, as its Info.plist already has the name.
    """
    if sys.platform != "darwin" or hasattr(sys, "frozen"):
        return
    try:
        import ctypes
        import ctypes.util

        ctypes.cdll.LoadLibrary(ctypes.util.find_library("Foundation"))
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send_address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        pointer = ctypes.c_void_p
        send = ctypes.CFUNCTYPE(pointer, pointer, pointer)(send_address)
        send_string = ctypes.CFUNCTYPE(pointer, pointer, pointer, ctypes.c_char_p)(
            send_address
        )
        send_pair = ctypes.CFUNCTYPE(pointer, pointer, pointer, pointer, pointer)(
            send_address
        )

        select = objc.sel_registerName
        ns_string = objc.objc_getClass(b"NSString")
        make_string = select(b"stringWithUTF8String:")
        bundle = send(objc.objc_getClass(b"NSBundle"), select(b"mainBundle"))
        info = send(bundle, select(b"infoDictionary"))
        send_pair(
            info,
            select(b"setObject:forKey:"),
            send_string(ns_string, make_string, name.encode()),
            send_string(ns_string, make_string, b"CFBundleName"),
        )
    except Exception:
        logger.debug("Could not set the macOS app name", exc_info=True)


def create_application(arguments: list[str]) -> QApplication:
    """Create the QApplication with the identity that QSettings relies on."""
    set_macos_app_name("Calculator")
    app = QApplication(arguments)
    app.setApplicationName("Calculator")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Calculator")
    app.setOrganizationDomain("calculator.local")
    app.setWindowIcon(make_app_icon())
    return app


def run() -> int:
    """Create the application and run it until the window closes."""
    app = create_application(sys.argv)
    window = MainWindow(online=True)
    window.show()
    return app.exec()
