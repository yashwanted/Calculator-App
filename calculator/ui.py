"""The main window, its menus, and app start-up.

All arithmetic lives in ``calculator.engine``. This module only forwards key
presses to it and renders whatever it reports. The pieces it is built from live
in ``theme``, ``widgets``, ``history_panel``, ``keys`` and ``icon``.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QObject,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QAction,
    QActionGroup,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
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
from . import numfmt, rates, units, updates
from .convert_panel import CONVERT_PANEL_HEIGHT, ConvertPanel
from .update_banner import BANNER_HEIGHT, UpdateBanner
from .history import KIND_CALCULATION, KIND_CONVERSION, HistoryEntry, HistoryStore
from .history_panel import HISTORY_PANEL_WIDTH, HistoryPanel
from .icon import make_app_icon
from .settings_window import MAX_DECIMAL_PLACES, SettingsWindow
from .keys import (
    BUTTON_ROWS,
    KEYBOARD_SHORTCUTS,
    SCIENTIFIC_ROWS,
    SPOKEN_NAMES,
    ScientificKey,
    engine_key_for_event,
)
from .theme import (
    DARK_THEME,
    LIGHT_THEME,
    MODE_DARK,
    MODE_LABELS,
    MODE_LIGHT,
    MODE_SYSTEM,
    THEME_MODES,
    Theme,
    high_contrast,
    ui_font,
)
from .widgets import CalcButton, FitLabel, IconButton, SegmentedControl, reduced_motion

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_SIZE = QSize(380, 640)
TRANSIENT_MESSAGE_MS = 1400
VALUE_TEXT_PIXELS = 76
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


# --- Background work --------------------------------------------------------


class _BackgroundTask(QObject):
    """Runs a function on another thread and hands back its result here.

    Used for the two network requests, so that a slow or missing connection
    can never freeze the window.
    """

    finished = Signal(object, object)  # (result, error); one of them is None.

    def __init__(self, parent: QObject, work, on_done):
        super().__init__(parent)
        self._work = work
        self._on_done = on_done
        # Queued, so that ``_deliver`` runs on the window's thread.
        self.finished.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            outcome = (self._work(), None)
        except Exception as error:  # Reported to the caller, never raised here.
            outcome = (None, error)
        try:
            self.finished.emit(*outcome)
        except RuntimeError:
            pass  # The window closed while this was running.

    def _deliver(self, result: object, error: object) -> None:
        self.deleteLater()
        self._on_done(result, error)


# --- Main window ------------------------------------------------------------


class MainWindow(QMainWindow):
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
        self.number_format = numfmt.format_for(self.settings.value("numberFormat", ""))
        self.always_on_top = self.settings.value("alwaysOnTop", False, type=bool)
        self.auto_updates = self.settings.value("checkUpdates", True, type=bool)
        self.auto_rates = self.settings.value("downloadRates", True, type=bool)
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

    # --- Construction -------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        pane = QVBoxLayout()
        pane.setContentsMargins(14, 10, 14, 14)
        pane.setSpacing(4)
        self.toolbar_widget = self._build_toolbar()
        pane.addWidget(self.toolbar_widget)
        self.update_banner = UpdateBanner()
        self.update_banner.download_requested.connect(self._download_update)
        self.update_banner.skip_requested.connect(self._skip_update)
        self.update_banner.dismissed.connect(self._hide_update_banner)
        self.update_banner.setVisible(False)
        pane.addWidget(self.update_banner)

        self.expression_label = FitLabel(
            max_pixels=17, min_pixels=11, weight=QFont.Weight.Normal
        )
        self.expression_label.setMinimumHeight(24)
        self.expression_label.setMaximumHeight(30)
        self.value_label = FitLabel(
            max_pixels=VALUE_TEXT_PIXELS, min_pixels=13, weight=QFont.Weight.Light
        )
        self.value_label.setMinimumHeight(56)
        pane.addSpacing(2)
        pane.addWidget(self.expression_label)
        pane.addWidget(self.value_label, DISPLAY_STRETCH)
        self.convert_panel = ConvertPanel()
        self.convert_panel.selection_changed.connect(self._conversion_changed)
        self.convert_panel.use_requested.connect(self.use_converted_value)
        self.convert_panel.copy_requested.connect(self.copy_converted_value)
        self.convert_panel.refresh_requested.connect(
            lambda: self.refresh_rates(manual=True)
        )
        self.convert_panel.setVisible(False)
        pane.addWidget(self.convert_panel)
        pane.addSpacing(8)
        # The scientific rows sit above the keypad, sharing its column widths.
        keys = QVBoxLayout()
        keys.setSpacing(ROWS_GAP)
        self.scientific_panel = self._build_scientific_panel()
        self._keypad = self._build_keypad()
        keys.addWidget(self.scientific_panel, SCIENTIFIC_SHARES)
        keys.addLayout(self._keypad, KEYPAD_SHARES)
        pane.addLayout(keys, KEYPAD_SHARES)
        self._pane, self._keys = pane, keys
        root.addLayout(pane, 1)

        self.history_panel = HistoryPanel(self.history)
        self.history_panel.use_result.connect(self._load_history_entry)
        self.history_panel.use_calculation.connect(self._load_history_calculation)
        self.history_panel.message.connect(self._show_feedback)
        self.history_panel.focus_released.connect(self.setFocus)
        self.history_panel.width_requested.connect(self._resize_history_panel)
        self.history_panel.width_settled.connect(self._save_settings)
        self.history_panel.undo_offered.connect(
            lambda: self._undo_stack.append(("history", None))
        )
        root.addWidget(self.history_panel)

    def _build_toolbar(self) -> QWidget:
        self.theme_button = IconButton(MODE_SYSTEM)
        self.theme_button.setAccessibleName("Appearance")
        self.theme_button.clicked.connect(self._cycle_theme_mode)

        self.memory_indicator = QLabel("M")
        self.memory_indicator.setAccessibleName("Memory in use")
        self.memory_indicator.setObjectName("memoryIndicator")
        self.memory_indicator.setFont(ui_font(11, QFont.Weight.Bold))
        self.memory_indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.memory_indicator.setFixedSize(24, 18)
        # Reserve its space, so that nothing shifts when it appears.
        policy = self.memory_indicator.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.memory_indicator.setSizePolicy(policy)

        self.history_button = IconButton("history")
        self.history_button.setAccessibleName("History")
        self.history_button.setCheckable(True)
        self.history_button.setToolTip("Show or hide history  (H)")
        self.history_button.clicked.connect(self._set_history_open)

        container = QWidget()
        toolbar = QHBoxLayout(container)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        toolbar.addWidget(self.theme_button)
        toolbar.addWidget(self.memory_indicator)
        toolbar.addStretch(1)
        self.mode_switch = SegmentedControl(
            [VIEW_LABELS[mode] for mode in VIEW_MODES], "Mode"
        )
        self.mode_switch.changed.connect(
            lambda index: self.set_view_mode(VIEW_MODES[index])
        )
        toolbar.addWidget(self.mode_switch)
        toolbar.addStretch(1)
        # Balances the two controls on the left, so the switch sits centred.
        toolbar.addSpacing(24 + toolbar.spacing())
        toolbar.addWidget(self.history_button)
        return container

    def _build_scientific_panel(self) -> QWidget:
        panel = QWidget()
        grid = QGridLayout(panel)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        for row, keys in enumerate(SCIENTIFIC_ROWS):
            grid.setRowStretch(row, 1)
            for column, spec in enumerate(keys):
                button = CalcButton(spec.label, "scientific", spec.tooltip)
                if spec.key == "second":
                    button.clicked.connect(lambda: self.set_second(not self._second))
                elif spec.key == "angle":
                    button.clicked.connect(self.toggle_angle_mode)
                else:
                    button.clicked.connect(
                        lambda _=False, s=spec: self.press(
                            s.second_key if self._second else s.key
                        )
                    )
                    self.buttons[spec.second_key] = button
                self.buttons[spec.key] = button
                self._scientific_keys.append((button, spec))
                grid.addWidget(button, row, column)
        for column in range(5):
            grid.setColumnStretch(column, 1)
        return panel

    def _build_keypad(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(8)
        for row, buttons in enumerate(BUTTON_ROWS):
            # The memory row is deliberately shorter than the others.
            grid.setRowStretch(row, 3 if row == 0 else 5)
            for column, (label, key, role, tooltip) in enumerate(buttons):
                button = CalcButton(label, role, tooltip)
                button.setAccessibleName(SPOKEN_NAMES.get(key, label))
                button.clicked.connect(lambda _=False, k=key: self.press(k))
                if key == "backspace":
                    button.setAutoRepeat(True)
                    button.setAutoRepeatDelay(400)
                    button.setAutoRepeatInterval(70)
                self.buttons[key] = button
                grid.addWidget(button, row, column)
        for column in range(5):
            grid.setColumnStretch(column, 1)
        return grid

    def _build_menus(self) -> None:
        """Native menu bar, which also owns the Cmd shortcuts."""
        bar = self.menuBar()

        file_menu = bar.addMenu("File")
        export_action = QAction("Export History…", self)
        export_action.setShortcut(QKeySequence("Ctrl+Shift+E"))
        export_action.triggered.connect(self.export_history)
        file_menu.addAction(export_action)
        # Each is greyed out while its menu is open if it can't do anything.
        self._menu_conditions: list[tuple[QAction, Callable[[], bool]]] = [
            (export_action, lambda: bool(self.history.entries)),
        ]

        edit = bar.addMenu("Edit")
        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.undo)
        edit.addAction(self.undo_action)
        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcut(QKeySequence.StandardKey.Redo)
        self.redo_action.triggered.connect(self.redo)
        edit.addAction(self.redo_action)
        edit.addSeparator()
        copy_action = QAction("Copy Result", self)
        copy_action.setShortcut(QKeySequence.StandardKey.Copy)
        copy_action.triggered.connect(self._copy_shortcut)
        edit.addAction(copy_action)
        paste_action = QAction("Paste", self)
        paste_action.setShortcut(QKeySequence.StandardKey.Paste)
        paste_action.triggered.connect(self._paste_shortcut)
        edit.addAction(paste_action)
        edit.addSeparator()
        find_action = QAction("Find in History", self)
        find_action.setShortcut(QKeySequence.StandardKey.Find)
        find_action.triggered.connect(self.find_in_history)
        edit.addAction(find_action)
        clear_action = QAction("Clear History", self)
        clear_action.triggered.connect(self._clear_history)
        edit.addAction(clear_action)
        self._menu_conditions += [
            (self.undo_action, self._can_undo),
            (self.redo_action, lambda: bool(self._redo_stack)),
            (clear_action, lambda: bool(self.history.entries)),
        ]

        view = bar.addMenu("View")
        self.history_action = QAction("Show History", self)
        self.history_action.setCheckable(True)
        self.history_action.setShortcut(QKeySequence("Ctrl+Y"))
        self.history_action.triggered.connect(self._set_history_open)
        view.addAction(self.history_action)

        view.addSeparator()
        mode_group = QActionGroup(self)
        self.view_actions: dict[str, QAction] = {}
        for number, mode in enumerate(VIEW_MODES, start=1):
            action = QAction(VIEW_LABELS[mode], self)
            action.setCheckable(True)
            action.setShortcut(QKeySequence(f"Ctrl+{number}"))
            action.triggered.connect(lambda _=False, m=mode: self.set_view_mode(m))
            mode_group.addAction(action)
            view.addAction(action)
            self.view_actions[mode] = action
        self.compact_action = QAction("Compact", self)
        self.compact_action.setCheckable(True)
        self.compact_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.compact_action.triggered.connect(self.set_compact)
        view.addAction(self.compact_action)
        view.addSeparator()

        appearance = view.addMenu("Appearance")
        group = QActionGroup(self)
        self.mode_actions: dict[str, QAction] = {}
        for mode in THEME_MODES:
            action = QAction(MODE_LABELS[mode], self)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, m=mode: self.set_theme_mode(m))
            group.addAction(action)
            appearance.addAction(action)
            self.mode_actions[mode] = action

        window_menu = bar.addMenu("Window")
        minimize_action = QAction("Minimize", self)
        minimize_action.setShortcut(QKeySequence("Ctrl+M"))
        minimize_action.triggered.connect(self.showMinimized)
        window_menu.addAction(minimize_action)
        close_action = QAction("Close", self)
        close_action.setShortcut(QKeySequence.StandardKey.Close)
        close_action.triggered.connect(self.close)
        window_menu.addAction(close_action)
        window_menu.addSeparator()
        self.always_on_top_action = QAction("Always on Top", self)
        self.always_on_top_action.setCheckable(True)
        self.always_on_top_action.setShortcut(QKeySequence("Ctrl+Shift+T"))
        self.always_on_top_action.triggered.connect(self.set_always_on_top)
        window_menu.addAction(self.always_on_top_action)

        convert = bar.addMenu("Convert")
        for text, shortcut, handler in (
            ("Category…", "Ctrl+Shift+K", lambda: self._in_convert_mode(
                self.convert_panel.choose_category)),
            ("From Unit…", "Ctrl+[", lambda: self._in_convert_mode(
                lambda: self.convert_panel.choose_unit(source=True))),
            ("To Unit…", "Ctrl+]", lambda: self._in_convert_mode(
                lambda: self.convert_panel.choose_unit(source=False))),
            ("Swap Units", "Ctrl+Shift+S", lambda: self._in_convert_mode(
                self.convert_panel.swap)),
            (None, None, None),
            ("Copy Converted Value", "Ctrl+Alt+C", self.copy_converted_value),
            ("Use in Calculator", "Ctrl+Return", self.use_converted_value),
        ):
            if text is None:
                convert.addSeparator()
                continue
            action = QAction(text, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(lambda _=False, run=handler: run())
            convert.addAction(action)
            if handler in (self.copy_converted_value, self.use_converted_value):
                self._menu_conditions.append((action, self._has_converted_value))

        for menu in (file_menu, edit, convert):
            menu.aboutToShow.connect(self._grey_out_menu_items)
            # Enabled again once closed, so that the shortcuts always work.
            menu.aboutToHide.connect(self._enable_menu_items)

        help_menu = bar.addMenu("Help")
        # On macOS, Qt moves this into the app menu, where About belongs.
        about_action = QAction("About Calculator", self)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
        # Likewise moved to the app menu, as "Settings…" with Cmd+comma.
        settings_action = QAction("Settings…", self)
        settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        settings_action.setShortcut(QKeySequence.StandardKey.Preferences)
        settings_action.triggered.connect(self.show_settings)
        help_menu.addAction(settings_action)
        shortcuts_action = QAction("Keyboard Shortcuts", self)
        shortcuts_action.triggered.connect(lambda: self.shortcuts_box().exec())
        help_menu.addAction(shortcuts_action)
        help_menu.addSeparator()
        github_action = QAction("Calculator on GitHub", self)
        github_action.triggered.connect(lambda: open_url(PROJECT_URL))
        help_menu.addAction(github_action)
        updates_action = QAction("Check for Updates…", self)
        updates_action.triggered.connect(lambda: self.check_for_updates(manual=True))
        help_menu.addAction(updates_action)

    # --- Help ---------------------------------------------------------------

    def about_box(self) -> tuple[QMessageBox, QPushButton]:
        """The About window and its "View on GitHub" button, not yet shown."""
        box = QMessageBox(self)
        box.setWindowTitle("About Calculator")
        box.setIconPixmap(make_app_icon().pixmap(96, 96))
        box.setText("Calculator")
        box.setInformativeText(f"Version {__version__}")
        github = box.addButton("View on GitHub", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        return box, github

    def show_about(self) -> None:
        box, github = self.about_box()
        box.exec()
        if box.clickedButton() is github:
            open_url(PROJECT_URL)

    def shortcuts_box(self) -> QMessageBox:
        """The Keyboard Shortcuts window, not yet shown."""
        # Two columns side by side, so the list fits on a small screen.
        half = (len(KEYBOARD_SHORTCUTS) + 1) // 2

        def cells(index: int) -> str:
            if index >= len(KEYBOARD_SHORTCUTS):
                return "<td></td><td></td>"
            action, keys = KEYBOARD_SHORTCUTS[index]
            return (
                f"<td>{action}</td>"
                f"<td style='padding-left:12px; padding-right:28px'><b>{keys}</b></td>"
            )

        rows = "".join(
            f"<tr>{cells(row)}{cells(row + half)}</tr>" for row in range(half)
        )
        box = QMessageBox(self)
        box.setWindowTitle("Keyboard Shortcuts")
        box.setText("Keyboard Shortcuts")
        box.setInformativeText(f"<table>{rows}</table>")
        box.addButton(QMessageBox.StandardButton.Ok)
        return box

    def _restore_geometry(self) -> None:
        geometry = self.settings.value("geometry")
        restored = isinstance(geometry, QByteArray) and self.restoreGeometry(geometry)
        if not restored:
            width = DEFAULT_WINDOW_SIZE.width()
            height = DEFAULT_WINDOW_SIZE.height()
            if self.history_panel.isVisibleTo(self):
                width += self.history_panel.width()
            if self._view_mode == VIEW_SCIENTIFIC:
                height += DEFAULT_SCIENTIFIC_HEIGHT
            elif self._view_mode == VIEW_CONVERT:
                height += CONVERT_PANEL_HEIGHT + self._pane.spacing()
            self.resize(width, height)

    # --- Modes --------------------------------------------------------------

    def set_view_mode(self, mode: str, animate: bool = True) -> None:
        """Switch modes, growing or shrinking the window to fit what they add."""
        if mode not in VIEW_MODES:
            return
        if self._compact:
            self.set_compact(False)  # Choosing a mode leaves compact mode.
        if mode == self._view_mode:
            self._sync_view_controls()
            return
        previous, self._view_mode = self._view_mode, mode
        if mode != VIEW_CONVERT:
            self._calculator_mode = mode
        self.settings.setValue("viewMode", mode)
        self.settings.setValue("calculatorMode", self._calculator_mode)
        self._sync_view_controls()
        leaving, entering = self._mode_panel(previous), self._mode_panel(mode)
        if leaving is not None:
            # When another panel takes its place, only the new one animates.
            self._slide_panel(leaving, False, animate and entering is None)
        if entering is not None:
            self._slide_panel(entering, True, animate)
        self._refresh()

    def _mode_panel(self, mode: str) -> Optional[QWidget]:
        """What a mode adds above the keypad, if anything."""
        if mode == VIEW_SCIENTIFIC:
            return self.scientific_panel
        if mode == VIEW_CONVERT:
            return self.convert_panel
        return None

    def _show_mode_panels(self) -> None:
        """Show just the current mode's panel, without resizing the window."""
        current = None if self._compact else self._mode_panel(self._view_mode)
        for panel in (self.scientific_panel, self.convert_panel):
            panel.setVisible(panel is current)
        self._share_height_with_rows(current is self.scientific_panel)

    def _finish_mode_animation(self) -> None:
        """Jump a mode switch that is still animating straight to its end."""
        if self._mode_animation is not None:
            animation, finish = self._mode_animation
            self._mode_animation = None
            animation.stop()
            finish()

    def _slide_panel(self, panel: QWidget, show: bool, animate: bool) -> None:
        """Show or hide a mode's panel, changing the window height to match.

        The panel and the window are sized together at every step, so the
        keypad below keeps its size throughout.
        """
        self._finish_mode_animation()
        if show != panel.isHidden():
            return
        rows = panel is self.scientific_panel
        if not rows:
            # The convert panel and update notice each have one fixed height.
            height, gap = panel.full_height, self._pane.spacing()
        elif show:
            # The rows get 8 of the keypad's 28 shares of height.
            keypad_height = self._keypad.geometry().height()
            gap = ROWS_GAP
            height = (
                round(keypad_height * SCIENTIFIC_SHARES / KEYPAD_SHARES)
                if keypad_height > 0
                else DEFAULT_SCIENTIFIC_HEIGHT
            )
        else:
            height, gap = panel.height(), ROWS_GAP  # As the layout sized them.
        if self.value_label.height() > 0:
            # Held still until the switch is over, so that all the change in
            # height goes to the panel and none is taken from the keypad.
            self.value_label.setFixedHeight(self.value_label.height())

        can_resize = not (self.isMaximized() or self.isFullScreen())
        total = height + gap
        start, target = (0, total) if show else (total, 0)
        base_height = self.height() - start  # The window without the panel.

        def place(offset: int) -> None:
            # The gap opens first, then the panel: together exactly ``offset``.
            opened = min(gap, offset)
            if rows:
                self._keys.setSpacing(opened)
            elif opened < gap:
                # The layout's gap above this panel can't open part way, so the
                # panel stays out of the layout, and the window keeps its old
                # height, until there is room for the whole gap.
                panel.setVisible(False)
                offset = opened = 0
            else:
                panel.setVisible(True)
            panel.setFixedHeight(offset - opened)
            if can_resize:
                self.resize(self.width(), base_height + offset)

        def finish() -> None:
            place(target)
            if not show:
                panel.setVisible(False)
            if rows:
                self._keys.setSpacing(ROWS_GAP)
                self._share_height_with_rows(show)
            else:
                panel.setFixedHeight(panel.full_height)
            self._release_held_sizes()
            if can_resize:
                # Both layouts must recalculate, or the old minimum still holds.
                self.centralWidget().layout().activate()
                self.layout().activate()
                self.resize(self.width(), base_height + target)

        if show and rows:
            self._keys.setSpacing(0)
            panel.setFixedHeight(0)
            panel.setVisible(True)
        # Other panels are shown by place() once their gap fits.
        if not animate or reduced_motion() or not self.isVisible():
            finish()
            return
        animation = QVariantAnimation(self)
        animation.setDuration(MODE_ANIMATION_MS)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(float(start))
        animation.setEndValue(float(target))
        animation.valueChanged.connect(lambda value: place(round(float(value))))
        animation.finished.connect(self._finish_mode_animation)
        self._mode_animation = (animation, finish)
        animation.start()

    def _share_height_with_rows(self, shown: bool) -> None:
        """Give the keys a larger share of spare height while the rows show,
        so that the display keeps the same share as in Standard mode."""
        shares = KEYPAD_SHARES + (SCIENTIFIC_SHARES if shown else 0)
        self._pane.setStretchFactor(self._keys, shares)

    def _release_held_sizes(self) -> None:
        """Let the layout size things again, after a switch held them fixed."""
        no_maximum = 16777215  # Qt's QWIDGETSIZE_MAX.
        self.scientific_panel.setMinimumHeight(0)
        self.scientific_panel.setMaximumHeight(no_maximum)
        self.value_label.setMinimumHeight(56)
        self.value_label.setMaximumHeight(no_maximum)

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
        self._sync_currency_note()
        if panel.category.key == rates.CATEGORY_KEY:
            self._refresh_rates_if_due()
        self._refresh()

    # --- Currency rates -----------------------------------------------------

    def _run_on_thread(self, work, on_done) -> None:
        _BackgroundTask(self, work, on_done).start()

    def _start_automatic_requests(self) -> None:
        self._refresh_rates_if_due()
        self._check_for_updates_if_due()

    def _check_for_updates_if_due(self) -> None:
        """Check if allowed, and not checked successfully in the last day."""
        last_check = self.settings.value("lastUpdateCheck", 0.0, type=float)
        due = not 0 <= time.time() - last_check < updates.CHECK_INTERVAL_SECONDS
        if self.online and self.auto_updates and due:
            self.check_for_updates()

    def _refresh_rates_if_due(self) -> None:
        """Download rates if allowed, and none were fetched in the last day."""
        if self.online and self.auto_rates and rates.needs_refresh(self.rates_store.rates):
            self.refresh_rates()

    def _apply_rates(self, refresh: bool = True) -> None:
        """Give the Convert view the Currency category for the current rates."""
        current = self.rates_store.rates
        panel = self.convert_panel
        if current is None:
            panel.unavailable[rates.CATEGORY_KEY] = "No exchange rates yet"
        else:
            panel.unavailable.pop(rates.CATEGORY_KEY, None)
        panel.set_categories([*units.CATEGORIES, rates.category(current)])
        if refresh:
            self._sync_currency_note()
            self._refresh()

    def _sync_currency_note(self) -> None:
        """Under a currency conversion, say where and when its rates are from."""
        panel = self.convert_panel
        if panel.category.key != rates.CATEGORY_KEY:
            panel.set_note(None)
        elif self._rates_busy:
            panel.set_note("Downloading exchange rates…")
        else:
            panel.set_note(rates.describe(self.rates_store.rates), can_refresh=True)

    def refresh_rates(self, manual: bool = False) -> None:
        """Download the latest rates in the background.

        Automatic downloads fail silently: the last rates keep working, with
        their date shown. A refresh the user asked for reports how it went.
        """
        if self._rates_busy:
            return
        self._rates_busy = True
        self._sync_currency_note()

        def done(result: object, error: object) -> None:
            self._rates_busy = False
            if error is None and isinstance(result, rates.Rates):
                self.rates_store.save(result)
                self._apply_rates()
                if manual:
                    self._show_feedback("Exchange rates updated")
            else:
                logger.info("Could not download exchange rates: %s", error)
                self._sync_currency_note()
                if manual:
                    self._show_feedback("Couldn't download rates")

        self.run_in_background(lambda: self.fetch_rates(), done)

    # --- Updates ------------------------------------------------------------

    def check_for_updates(self, manual: bool = False) -> None:
        """Ask GitHub for the latest version, in the background.

        The automatic check says nothing unless there is a newer version that
        hasn't been skipped. Help > Check for Updates always reports back.
        """
        if manual:
            self._show_feedback("Checking for updates…")
        if self._update_busy:
            # A check is already running: have it report back when it ends.
            self._manual_update_pending = self._manual_update_pending or manual
            return
        self._update_busy = True
        self._manual_update_pending = manual

        def done(result: object, error: object) -> None:
            self._update_busy = False
            manual = self._manual_update_pending
            self._manual_update_pending = False
            if error is None and isinstance(result, updates.Release):
                # Only a check that worked counts: a failed one is retried.
                self.settings.setValue("lastUpdateCheck", time.time())
            if error is not None or not isinstance(result, updates.Release):
                logger.info("Could not check for updates: %s", error)
                if manual:
                    self._show_feedback("Couldn't check for updates")
                return
            skipped = str(self.settings.value("skippedVersion", ""))
            if not updates.is_newer(result.version, __version__):
                if manual:
                    self._show_feedback("You have the latest version")
            elif manual or result.version != skipped:
                self._offer_update(result)

        self.run_in_background(lambda: self.fetch_release(), done)

    def _offer_update(self, release: updates.Release) -> None:
        self._pending_release = release
        self.update_banner.set_release(release)
        self.announce(f"Calculator version {release.version} is available")
        if not self._compact:
            self._slide_panel(self.update_banner, True, animate=True)

    def _hide_update_banner(self) -> None:
        self._pending_release = None
        self._slide_panel(self.update_banner, False, animate=True)

    def _download_update(self, release: updates.Release) -> None:
        open_url(release.url)
        self._hide_update_banner()

    def _skip_update(self, release: updates.Release) -> None:
        self.settings.setValue("skippedVersion", release.version)
        self._hide_update_banner()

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

    def set_second(self, on: bool) -> None:
        """Turn the scientific keys' second functions on or off."""
        self._second = on
        self._sync_scientific_keys()

    def toggle_angle_mode(self) -> None:
        mode = RADIANS if self.engine.angle_mode == DEGREES else DEGREES
        self.set_angle_mode(mode)
        self.announce("Radians" if mode == RADIANS else "Degrees")

    def set_angle_mode(self, mode: str) -> None:
        if mode not in (DEGREES, RADIANS):
            return
        self.engine.angle_mode = mode
        self.settings.setValue("angleMode", mode)
        self._sync_scientific_keys()
        self._sync_settings_window()

    def _sync_scientific_keys(self) -> None:
        """Update labels, tooltips and spoken names for 2nd and the angle unit."""
        radians = self.engine.angle_mode == RADIANS
        for button, spec in self._scientific_keys:
            if spec.key == "second":
                button.set_active(self._second)
                button.setAccessibleName(
                    "Second functions, on" if self._second else "Second functions"
                )
            elif spec.key == "angle":
                button.set_label("Rad" if radians else "Deg")
                unit = "radians" if radians else "degrees"
                button.setAccessibleName(f"Angle unit, {unit}")
                button.setToolTip(f"Angles are in {unit}  (D to change)")
            else:
                key = spec.second_key if self._second else spec.key
                button.set_label(spec.second_label if self._second else spec.label)
                button.setToolTip(spec.second_tooltip if self._second else spec.tooltip)
                button.setAccessibleName(SPOKEN_NAMES[key])

    # --- Key handling -------------------------------------------------------

    def press(self, key: str) -> None:
        """Forward a key to the engine, then update the screen."""
        if QApplication.focusWidget() in (self.history_panel.search, self.history_panel.list):
            self.setFocus()  # Using the keypad takes the keyboard back to it.
        before = self.engine.snapshot()
        try:
            self.engine.press(key)
            completed = self.engine.take_completed()
            if self._view_mode == VIEW_CONVERT and not self._compact:
                # Here "=" records the conversion, not the sum behind it.
                completed = None
                if key == "=" and self.engine.error is None:
                    self._log_conversion()
            if completed is not None:
                entry = self.history.add(
                    completed.expression, completed.result, completed.value
                )
                self.history_panel.forget_undo()
                self.history_panel.refresh()
                self.announce(entry.result.replace("-", "−"))
            elif self.engine.error is not None:
                self.announce(self.engine.display)
        except Exception:  # A bug must never take down the whole app.
            logger.exception("Unexpected error handling key %r", key)
            self.engine.all_clear()
        self._remember(before)
        self._clear_messages(refresh=False)
        if self.engine.limit_reached:
            self._show_expression_message(TOO_LONG_MESSAGE)
            self.announce(TOO_LONG_MESSAGE)
            return
        self._refresh()

    # --- Undo and redo ------------------------------------------------------

    def _remember(self, before: tuple) -> None:
        """Make the change since ``before`` undoable, if anything changed."""
        if self.engine.snapshot() != before:
            self._undo_stack.append(("engine", before))
            del self._undo_stack[:-MAX_UNDO]
            self._redo_stack.clear()

    def undo(self) -> None:
        """Cmd+Z: step back through what was typed, or put back history that
        was just cleared or deleted, whichever happened last."""
        while self._undo_stack:
            kind, state = self._undo_stack.pop()
            if kind == "history":
                if self.history_panel.undo():
                    return
                continue  # Already undone, or no longer possible: skip it.
            self._redo_stack.append(self.engine.snapshot())
            self.engine.restore(state)
            self._clear_messages(refresh=False)
            self._refresh()
            return

    def redo(self) -> None:
        """Cmd+Shift+Z: reapply the last step that Undo took back."""
        if not self._redo_stack:
            return
        self._undo_stack.append(("engine", self.engine.snapshot()))
        self.engine.restore(self._redo_stack.pop())
        self._clear_messages(refresh=False)
        self._refresh()

    def _can_undo(self) -> bool:
        return any(
            kind == "engine" or self.history_panel.can_undo
            for kind, _state in self._undo_stack
        )

    def _has_converted_value(self) -> bool:
        return self._view_mode == VIEW_CONVERT and self.convert_panel.result is not None

    def _grey_out_menu_items(self) -> None:
        for action, can_act in self._menu_conditions:
            action.setEnabled(can_act())

    def _enable_menu_items(self) -> None:
        for action, _can_act in self._menu_conditions:
            action.setEnabled(True)

    def announce(self, message: str) -> None:
        """Have VoiceOver (when running) speak a result or message."""
        if QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, message))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = engine_key_for_event(event)
        if key is not None:
            self.press(key)
            if key in self.buttons:
                self.buttons[key].flash()
            return
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if modifiers == Qt.KeyboardModifier.NoModifier:
            if event.key() == Qt.Key.Key_D:
                self.toggle_angle_mode()
                self.buttons["angle"].flash()
                return
            if event.key() == Qt.Key.Key_H:
                self._set_history_open(not self.history_panel.isVisible())
                return
            if event.key() == Qt.Key.Key_T:
                self._cycle_theme_mode()
                return
        super().keyPressEvent(event)

    # --- Copy and paste -----------------------------------------------------

    def _copy_shortcut(self) -> None:
        """Cmd+C: in the search box it copies text, otherwise the result."""
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            focused.copy()
        else:
            self.copy_result()

    def _paste_shortcut(self) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            focused.paste()
        else:
            self.paste_clipboard()

    def copy_result(self) -> None:
        # Cmd+C copies the main display, in every mode; Cmd+Option+C copies
        # a converted value. Copied without grouping, but with the chosen decimal separator.
        text = self.engine.copy_text.replace(".", self.number_format.decimal)
        if text:
            QGuiApplication.clipboard().setText(text)
            self._show_expression_message("Copied")
            self.announce("Copied")
        else:
            self._show_feedback("Nothing to copy")

    def paste_clipboard(self) -> None:
        text = numfmt.to_canonical(
            QGuiApplication.clipboard().text(), self.number_format
        )
        before = self.engine.snapshot()
        try:
            accepted = self.engine.paste(text)
        except Exception:
            logger.exception("Unexpected error pasting")
            accepted = False
        self._remember(before)
        if accepted:
            self._clear_messages(refresh=False)
            self._refresh()
        else:
            message = (
                TOO_LONG_MESSAGE if self.engine.limit_reached else INVALID_INPUT_MESSAGE
            )
            self._show_value_message(message)
            self.announce(message)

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

    def set_auto_updates(self, on: bool) -> None:
        self.auto_updates = bool(on)
        self.settings.setValue("checkUpdates", self.auto_updates)
        self._check_for_updates_if_due()  # Straight away, as rates do.
        self._sync_settings_window()

    def set_auto_rates(self, on: bool) -> None:
        self.auto_rates = bool(on)
        self.settings.setValue("downloadRates", self.auto_rates)
        self._refresh_rates_if_due()
        self._sync_settings_window()

    def reset_settings(self) -> None:
        """Back to how the app first starts. History and memory are kept."""
        self.set_theme_mode(MODE_SYSTEM)
        self.set_number_format(numfmt.DEFAULT_FORMAT.key)
        self.set_decimal_places(None)
        self.set_angle_mode(DEGREES)
        self.set_always_on_top(False)
        self.set_auto_updates(True)
        self.set_auto_rates(True)
        self._sync_settings_window()

    # --- Compact mode -------------------------------------------------------

    def set_compact(self, on: bool) -> None:
        """Show just the display and keypad in a small window, or go back."""
        on = bool(on)
        self.compact_action.setChecked(on)
        if on == self._compact:
            return
        self._compact = on
        self._finish_mode_animation()
        if on:
            # Put the update notice away first, so the saved size leaves it
            # out. Leaving compact mode slides it back in, adding its height.
            self._slide_panel(self.update_banner, False, animate=False)
            self._normal_state = (
                self.saveGeometry(),
                self.history_panel.isVisibleTo(self),
            )
            self.toolbar_widget.setVisible(False)
            self.update_banner.setVisible(False)
            self.history_panel.setVisible(False)
            self._show_mode_panels()
            self.centralWidget().layout().activate()
            self.layout().activate()
            self.resize(COMPACT_SIZE)
        else:
            geometry, history_open = self._normal_state or (None, False)
            self.toolbar_widget.setVisible(True)
            self.history_panel.setVisible(history_open)
            self._show_mode_panels()
            self._normal_state = None
            # A notice that arrived while compact appears once back to normal.
            show_notice = self._pending_release is not None
            self.centralWidget().layout().activate()
            self.layout().activate()
            if geometry is not None:
                self.restoreGeometry(geometry)
            if show_notice:
                self._slide_panel(self.update_banner, True, animate=False)
        self._sync_history_controls()
        self.settings.setValue("compact", on)

    def _show_value_message(self, message: str) -> None:
        self._value_message = message
        self._message_timer.start(TRANSIENT_MESSAGE_MS)
        self._refresh()

    def _show_expression_message(self, message: str) -> None:
        self._expression_message = message
        self._message_timer.start(TRANSIENT_MESSAGE_MS)
        self._refresh()

    def _clear_messages(self, refresh: bool = True) -> None:
        self._message_timer.stop()
        self._value_message = None
        self._expression_message = None
        if refresh:
            self._refresh()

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

    def _show_feedback(self, message: str) -> None:
        self._show_expression_message(message)
        self.announce(message)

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

    def _resize_history_panel(self, width: int) -> None:
        """Dragging the panel's edge: widen the window, not squeeze the keypad."""
        panel = self.history_panel
        before = panel.width()
        after = panel.set_panel_width(width)
        if after != before and not (self.isMaximized() or self.isFullScreen()):
            # The edge being dragged is the panel's left one, so the window
            # grows to the left and the keypad stays the same size.
            geometry = self.geometry()
            geometry.setLeft(geometry.left() - (after - before))
            self.centralWidget().layout().activate()
            self.layout().activate()
            self.setGeometry(geometry)

    def _set_history_open(self, is_open: bool) -> None:
        """Show or hide the panel, widening the window rather than the keypad."""
        if is_open and self._compact:
            self.set_compact(False)  # The panel doesn't fit in compact mode.
        if is_open == self.history_panel.isVisible():
            self._sync_history_controls()
            return
        can_resize = not (self.isMaximized() or self.isFullScreen())
        # Measure first: showing the panel can itself grow the window to fit.
        panel_width = self.history_panel.width()
        delta = panel_width if is_open else -panel_width
        target_width = self.width() + delta
        self.history_panel.setVisible(is_open)
        if can_resize:
            # Both layouts must recalculate, or the old minimum width still holds.
            self.centralWidget().layout().activate()
            self.layout().activate()
            self.resize(target_width, self.height())
        self._sync_history_controls()

    def _sync_history_controls(self) -> None:
        is_open = self.history_panel.isVisibleTo(self)
        self.history_button.setChecked(is_open)
        self.history_action.setChecked(is_open)

    # --- Themes -------------------------------------------------------------

    def set_theme_mode(self, mode: str) -> None:
        if mode not in THEME_MODES:
            return
        self._theme_mode = mode
        self.settings.setValue("theme", mode)
        self._apply_theme_mode()
        self._sync_settings_window()

    def _cycle_theme_mode(self) -> None:
        index = THEME_MODES.index(self._theme_mode)
        self.set_theme_mode(THEME_MODES[(index + 1) % len(THEME_MODES)])

    def _apply_theme_mode(self) -> None:
        # Telling Qt about the mode also switches the native title bar to match.
        scheme = {
            MODE_SYSTEM: Qt.ColorScheme.Unknown,
            MODE_LIGHT: Qt.ColorScheme.Light,
            MODE_DARK: Qt.ColorScheme.Dark,
        }[self._theme_mode]
        self._applying_mode = True
        try:
            QGuiApplication.styleHints().setColorScheme(scheme)
        finally:
            self._applying_mode = False
        self._refresh_theme()

    def _resolved_theme(self) -> Theme:
        hints = QGuiApplication.styleHints()
        if self._theme_mode == MODE_LIGHT:
            theme = LIGHT_THEME
        elif self._theme_mode == MODE_DARK:
            theme = DARK_THEME
        elif hints.colorScheme() == Qt.ColorScheme.Dark:
            theme = DARK_THEME
        else:
            theme = LIGHT_THEME
        contrast = hints.accessibility().contrastPreference()
        if contrast == Qt.ContrastPreference.HighContrast:
            theme = high_contrast(theme)
        return theme

    def _refresh_theme(self) -> None:
        if self._applying_mode:
            return  # Called straight afterwards, by _apply_theme_mode.
        self.theme = self._resolved_theme()
        theme = self.theme
        self.setStyleSheet(
            f"""
            #mainWindow, #central {{ background: {theme.window}; }}
            #historyPanel {{
                background: {theme.panel};
                border-left: 1px solid {theme.divider};
            }}
            #historyTitle {{ color: {theme.text}; background: transparent; }}
            #historyEmpty {{ color: {theme.muted}; background: transparent; }}
            #convertCategory, #convertUnit, #convertSwap, #convertAction {{
                color: {theme.text};
                background: {theme.row_hover};
                border: none;
                border-radius: 8px;
                padding: 0 10px;
            }}
            #convertCategory, #convertUnit {{ text-align: left; }}
            #convertCategory {{ color: {theme.accent}; background: {theme.accent_soft}; }}
            #convertCategory:hover, #convertUnit:hover, #convertSwap:hover,
            #convertAction:hover {{ background: {theme.divider}; }}
            #convertAction:disabled {{ color: {theme.muted}; }}
            #convertNote {{ color: {theme.muted}; background: transparent; }}
            #convertLink {{
                color: {theme.accent}; background: transparent; border: none;
            }}
            #unitPicker {{
                background: {theme.panel};
                border: 1px solid {theme.divider};
                border-radius: 10px;
            }}
            #unitSearch {{
                color: {theme.text};
                background: {theme.row_hover};
                border: 1px solid transparent;
                border-radius: 8px;
                padding: 4px 8px;
            }}
            #unitSearch:focus {{ border-color: {theme.accent}; }}
            #unitList {{ color: {theme.text}; background: transparent; outline: none; }}
            #unitList::item {{ padding: 5px 8px; border-radius: 6px; }}
            #unitList::item:selected {{
                color: {theme.text}; background: {theme.accent_soft};
            }}
            #updateBanner {{ background: {theme.accent_soft}; border-radius: 8px; }}
            #updateText {{ color: {theme.text}; background: transparent; }}
            #updateAction {{
                color: {theme.equals.text};
                background: {theme.equals.background};
                border: none;
                border-radius: 6px;
                padding: 0 10px;
            }}
            #updateLink {{
                color: {theme.accent}; background: transparent; border: none;
                padding: 0 6px;
            }}
            #historyUndoLabel {{ color: {theme.muted}; background: transparent; }}
            #historyUndo {{
                color: {theme.accent}; background: transparent; border: none;
                padding: 0 6px;
            }}
            #historySearch {{
                color: {theme.text};
                background: {theme.row_hover};
                border: 1px solid transparent;
                border-radius: 8px;
                padding: 0 8px;
                selection-background-color: {theme.accent_soft};
                selection-color: {theme.text};
            }}
            #historySearch:focus {{ border-color: {theme.accent}; }}
            #historySearch:disabled {{ color: {theme.muted}; }}
            #historyList {{ background: transparent; outline: none; }}
            #historyList QScrollBar:vertical {{
                background: transparent; width: 8px; margin: 2px;
            }}
            #historyList QScrollBar::handle:vertical {{
                background: {theme.divider}; border-radius: 2px; min-height: 28px;
            }}
            #historyList QScrollBar::add-line:vertical,
            #historyList QScrollBar::sub-line:vertical {{ height: 0; }}
            #historyList QScrollBar::add-page:vertical,
            #historyList QScrollBar::sub-page:vertical {{ background: transparent; }}
            #clearHistory {{
                color: {theme.text};
                background: {theme.row_hover};
                border: none;
                border-radius: 10px;
            }}
            #clearHistory:hover {{ background: {theme.divider}; }}
            #clearHistory:pressed {{ background: {theme.accent_soft}; }}
            #clearHistory:disabled {{ color: {theme.muted}; background: transparent; }}
            #memoryIndicator {{
                color: {theme.accent};
                background: {theme.accent_soft};
                border-radius: 6px;
            }}
            """
        )
        for button in self.buttons.values():
            button.apply_theme(theme)
        self.mode_switch.apply_theme(theme)
        self.convert_panel.apply_theme(theme)
        self.theme_button.apply_theme(theme)
        self.history_button.apply_theme(theme)
        self.history_panel.apply_theme(theme)

        self.theme_button.set_glyph(self._theme_mode)
        self.theme_button.setToolTip(
            f"Appearance: {MODE_LABELS[self._theme_mode]}  (T to change)"
        )
        self.mode_actions[self._theme_mode].setChecked(True)
        self._refresh()

    # --- Persistence --------------------------------------------------------

    def _save_settings(self) -> None:
        # A mode switch still sliding would save a half-grown window.
        self._finish_mode_animation()
        if self._compact and self._normal_state is not None:
            # Save what compact mode put away, so leaving it later restores it.
            geometry, history_open = self._normal_state
        else:
            geometry = self._geometry_without_notice()
            history_open = self.history_panel.isVisibleTo(self)
        self.settings.setValue("geometry", geometry)
        self.settings.setValue("historyOpen", history_open)
        self.settings.setValue("compact", self._compact)
        self.settings.setValue("historyWidth", self.history_panel.width())
        self.settings.setValue("theme", self._theme_mode)
        self.settings.setValue("viewMode", self._view_mode)
        self.settings.setValue("angleMode", self.engine.angle_mode)
        self.settings.sync()

    def _geometry_without_notice(self) -> QByteArray:
        """The window's geometry as if the update notice weren't showing. The
        notice isn't shown at start-up, and adds its own height when it is."""
        if self.update_banner.isHidden():
            return self.saveGeometry()
        self._slide_panel(self.update_banner, False, animate=False)
        geometry = self.saveGeometry()
        self._slide_panel(self.update_banner, True, animate=False)
        return geometry

    def closeEvent(self, event: QEvent) -> None:
        self._save_settings()
        super().closeEvent(event)

    # --- Zoomed and full screen ---------------------------------------------

    def _is_filling_screen(self) -> bool:
        return self.isMaximized() or self.isFullScreen()

    def _layout_parts(self) -> dict[str, bool]:
        """Which optional parts are showing, each of which sizes the window."""
        return {
            "rows": self.scientific_panel.isVisibleTo(self),
            "convert": self.convert_panel.isVisibleTo(self),
            "notice": self.update_banner.isVisibleTo(self),
            "history": self.history_panel.isVisibleTo(self),
        }

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            # Coming back to the app, perhaps the next day.
            self.history_panel.refresh_if_new_day()
        if event.type() != QEvent.Type.WindowStateChange:
            return
        if self._is_filling_screen() and self._parts_before_zoom is None:
            # While zoomed, switching modes or opening history can't resize
            # the window. Note what it holds now, to adjust its normal size
            # for whatever changes in the meantime.
            self._finish_mode_animation()
            self._parts_before_zoom = (
                self._layout_parts(),
                self._keypad.geometry().height(),
                self.scientific_panel.height(),
                self.normalGeometry().size(),
            )
        elif not self._is_filling_screen() and self._parts_before_zoom is not None:
            before = self._parts_before_zoom
            self._parts_before_zoom = None
            # macOS restores the normal geometry after this event: adjust then.
            QTimer.singleShot(0, lambda: self._fit_after_zoom(*before))

    def _fit_after_zoom(
        self, parts: dict[str, bool], keypad: int, rows: int, normal: QSize
    ) -> None:
        if self._is_filling_screen():
            return
        now = self._layout_parts()
        if now == parts:
            return  # Nothing changed: the normal size is still right.
        spacing = self._pane.spacing()
        # Worked out from the size before zooming, not the current one, which
        # the new parts' minimum size may already have stretched.
        width, height = normal.width(), normal.height()
        if now["history"] != parts["history"]:
            width += self.history_panel.width() * (1 if now["history"] else -1)
        for name, size in (
            ("convert", CONVERT_PANEL_HEIGHT + spacing),
            ("notice", BANNER_HEIGHT + spacing),
        ):
            if now[name] != parts[name]:
                height += size if now[name] else -size
        if now["rows"] != parts["rows"]:
            if now["rows"]:
                height += round(keypad * SCIENTIFIC_SHARES / KEYPAD_SHARES) + ROWS_GAP
            else:
                height -= rows + ROWS_GAP
        if (width, height) != (self.width(), self.height()):
            self.centralWidget().layout().activate()
            self.layout().activate()
            self.resize(width, height)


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
