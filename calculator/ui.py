"""The main window, its menus, and app start-up.

All arithmetic lives in ``calculator.engine``. This module only forwards key
presses to it and renders whatever it reports. The pieces it is built from live
in ``theme``, ``widgets``, ``history_panel``, ``keys`` and ``icon``.
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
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
)
from . import history as history_module
from .history import HistoryEntry, HistoryStore
from .history_panel import HISTORY_PANEL_WIDTH, HistoryPanel
from .icon import make_app_icon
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
VIEW_STANDARD, VIEW_SCIENTIFIC = "standard", "scientific"
VIEW_MODES = (VIEW_STANDARD, VIEW_SCIENTIFIC)
VIEW_LABELS = {VIEW_STANDARD: "Standard", VIEW_SCIENTIFIC: "Scientific"}
# Height of the scientific rows before the window has been laid out.
DEFAULT_SCIENTIFIC_HEIGHT = 116
MODE_ANIMATION_MS = 180
ROWS_GAP = 8  # The spacing between the scientific rows and the keypad.
# Shares of spare height. The keypad's six rows are 3 + 5 × 5 = 28 shares (in
# quarters, to keep these whole numbers), the two scientific rows 8, and the
# display takes a quarter as much as the keypad.
KEYPAD_SHARES = 28 * 4
SCIENTIFIC_SHARES = 8 * 4
DISPLAY_STRETCH = 28

PROJECT_URL = "https://github.com/yashwanted/Calculator-App"
LATEST_RELEASE_URL = f"{PROJECT_URL}/releases/latest"


# --- Main window ------------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(
        self,
        settings: Optional[QSettings] = None,
        history: Optional[HistoryStore] = None,
    ):
        super().__init__()
        self.setWindowTitle("Calculator")
        self.setObjectName("mainWindow")

        self.engine = Calculator()
        self.settings = settings if settings is not None else QSettings()
        self.history = history if history is not None else HistoryStore()
        self.theme = DARK_THEME
        self.buttons: dict[str, CalcButton] = {}
        self._applying_mode = False
        self._view_mode = VIEW_STANDARD
        self._second = False  # Whether the scientific keys show their 2nd functions.
        self._scientific_keys: list[tuple[CalcButton, ScientificKey]] = []
        self._mode_animation: Optional[QVariantAnimation] = None
        self._rows_height = 0  # Height of the scientific rows, set on switching.
        self._rows_offset = 0  # How much taller the window currently is for them.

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
        self.scientific_panel.setVisible(self._view_mode == VIEW_SCIENTIFIC)
        self._share_height_with_rows(self._view_mode == VIEW_SCIENTIFIC)
        self._sync_view_controls()
        self._sync_scientific_keys()
        self._restore_geometry()
        self._refresh()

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
        pane.addLayout(self._build_toolbar())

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
        root.addWidget(self.history_panel)

    def _build_toolbar(self) -> QHBoxLayout:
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

        toolbar = QHBoxLayout()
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
        return toolbar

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

        edit = bar.addMenu("Edit")
        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.undo)
        edit.addAction(self.undo_action)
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

        help_menu = bar.addMenu("Help")
        # On macOS, Qt moves this into the app menu, where About belongs.
        about_action = QAction("About Calculator", self)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
        shortcuts_action = QAction("Keyboard Shortcuts", self)
        shortcuts_action.triggered.connect(lambda: self.shortcuts_box().exec())
        help_menu.addAction(shortcuts_action)
        help_menu.addSeparator()
        github_action = QAction("Calculator on GitHub", self)
        github_action.triggered.connect(lambda: open_url(PROJECT_URL))
        help_menu.addAction(github_action)
        updates_action = QAction("Check for Updates…", self)
        updates_action.triggered.connect(lambda: open_url(LATEST_RELEASE_URL))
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
        rows = "".join(
            f"<tr><td>{action}</td><td style='padding-left:16px'><b>{keys}</b></td></tr>"
            for action, keys in KEYBOARD_SHORTCUTS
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
            self.resize(width, height)

    # --- Modes --------------------------------------------------------------

    def set_view_mode(self, mode: str, animate: bool = True) -> None:
        """Switch keypads, growing or shrinking the window to fit the rows."""
        if mode not in VIEW_MODES:
            return
        if mode == self._view_mode:
            self._sync_view_controls()
            return
        self._view_mode = mode
        self.settings.setValue("viewMode", mode)
        self._sync_view_controls()
        self._show_scientific_rows(mode == VIEW_SCIENTIFIC, animate)

    def _show_scientific_rows(self, show: bool, animate: bool) -> None:
        """Show or hide the rows, changing the window height by their height.

        The rows and the window are sized together at every step, so the keypad
        below keeps its size throughout.
        """
        panel = self.scientific_panel
        interrupted = self._mode_animation is not None
        if interrupted:
            self._mode_animation.stop()
            self._mode_animation = None
        elif show == panel.isVisible():
            return
        elif panel.isVisible():
            # Leaving: the rows are whatever height the layout gave them.
            self._rows_height = panel.height()
            self._rows_offset = self._rows_height + ROWS_GAP
        else:
            # Entering: the rows get 8 of the keypad's 28 shares of height.
            keypad_height = self._keypad.geometry().height()
            self._rows_height = (
                round(keypad_height * SCIENTIFIC_SHARES / KEYPAD_SHARES)
                if keypad_height > 0
                else DEFAULT_SCIENTIFIC_HEIGHT
            )
            self._rows_offset = 0
        if not interrupted and self.value_label.height() > 0:
            # Held still until the switch is over, so that all the change in
            # height goes to the rows and none is taken from the keypad.
            self.value_label.setFixedHeight(self.value_label.height())

        can_resize = not (self.isMaximized() or self.isFullScreen())
        start = self._rows_offset
        target = self._rows_height + ROWS_GAP if show else 0
        base_height = self.height() - start  # The window without the rows.

        def place(offset: int) -> None:
            self._rows_offset = offset
            panel.setFixedHeight(max(0, offset - ROWS_GAP))
            if can_resize:
                self.resize(self.width(), base_height + offset)

        def finish() -> None:
            self._mode_animation = None
            place(target)
            if not show:
                panel.setVisible(False)
            self._share_height_with_rows(show)
            self._release_scientific_panel()
            if can_resize:
                # Both layouts must recalculate, or the old minimum still holds.
                self.centralWidget().layout().activate()
                self.layout().activate()
                self.resize(self.width(), base_height + target)

        if show and not panel.isVisible():
            panel.setFixedHeight(0)
            panel.setVisible(True)
        if not animate or reduced_motion() or not self.isVisible():
            finish()
            return
        animation = QVariantAnimation(self)
        animation.setDuration(MODE_ANIMATION_MS)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(float(start))
        animation.setEndValue(float(target))
        animation.valueChanged.connect(lambda value: place(round(float(value))))
        animation.finished.connect(finish)
        self._mode_animation = animation
        animation.start()

    def _share_height_with_rows(self, shown: bool) -> None:
        """Give the keys a larger share of spare height while the rows show,
        so that the display keeps the same share as in Standard mode."""
        shares = KEYPAD_SHARES + (SCIENTIFIC_SHARES if shown else 0)
        self._pane.setStretchFactor(self._keys, shares)

    def _release_scientific_panel(self) -> None:
        """Let the layout size things again, after a switch held them fixed."""
        no_maximum = 16777215  # Qt's QWIDGETSIZE_MAX.
        self.scientific_panel.setMinimumHeight(0)
        self.scientific_panel.setMaximumHeight(no_maximum)
        self.value_label.setMinimumHeight(56)
        self.value_label.setMaximumHeight(no_maximum)

    def _sync_view_controls(self) -> None:
        self.mode_switch.set_index(VIEW_MODES.index(self._view_mode))
        self.view_actions[self._view_mode].setChecked(True)

    def set_second(self, on: bool) -> None:
        """Turn the scientific keys' second functions on or off."""
        self._second = on
        self._sync_scientific_keys()

    def toggle_angle_mode(self) -> None:
        mode = RADIANS if self.engine.angle_mode == DEGREES else DEGREES
        self.engine.angle_mode = mode
        self.settings.setValue("angleMode", mode)
        self._sync_scientific_keys()
        self.announce("Radians" if mode == RADIANS else "Degrees")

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
        try:
            self.engine.press(key)
            completed = self.engine.take_completed()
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
        self._clear_messages(refresh=False)
        if self.engine.limit_reached:
            self._show_expression_message(TOO_LONG_MESSAGE)
            self.announce(TOO_LONG_MESSAGE)
            return
        self._refresh()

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
        text = self.engine.copy_text
        if text:
            QGuiApplication.clipboard().setText(text)
            self._show_expression_message("Copied")
            self.announce("Copied")

    def paste_clipboard(self) -> None:
        text = QGuiApplication.clipboard().text()
        try:
            accepted = self.engine.paste(text)
        except Exception:
            logger.exception("Unexpected error pasting")
            accepted = False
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
        value = self._value_message or engine.display.replace("-", "−")
        is_error = self._value_message is not None or engine.error is not None
        self.value_label.set_text(value)
        self.value_label.set_color(self.theme.error if is_error else self.theme.text)
        self.value_label.set_max_pixels(
            ERROR_TEXT_PIXELS if is_error else VALUE_TEXT_PIXELS
        )
        self.value_label.setAccessibleName(value if is_error else f"Result {value}")

        expression = self._expression_message or engine.expression
        self.expression_label.set_text(expression)
        self.expression_label.setToolTip(engine.expression)
        self.expression_label.setAccessibleName(expression)
        self.expression_label.set_color(
            self.theme.accent if self._expression_message else self.theme.muted
        )

        self.memory_indicator.setVisible(engine.has_memory)
        self.memory_indicator.setToolTip(
            f"Memory: {engine.memory_display.replace('-', '−')}"
        )
        self.buttons["MC"].setEnabled(engine.has_memory)
        self.buttons["MR"].setEnabled(engine.has_memory)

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
        self.engine.load_value(entry.value)
        self._clear_messages(refresh=False)
        self._refresh()

    def _load_history_calculation(self, entry: HistoryEntry) -> None:
        """Put a past calculation back in the display, ready to edit."""
        if self.engine.load_expression(entry.calculation):
            self._clear_messages(refresh=False)
            self._refresh()
        else:
            self._show_feedback("Can't reuse this one")

    def _show_feedback(self, message: str) -> None:
        self._show_expression_message(message)
        self.announce(message)

    def _clear_history(self) -> None:
        self.history_panel.clear_history()

    def undo(self) -> None:
        """Cmd+Z: put back a history clear or delete."""
        self.history_panel.undo()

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
        else:
            text = history_module.to_csv(entries)
        try:
            with open(path, "w", encoding="utf-8", newline="") as file:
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
        self._theme_mode = mode
        self.settings.setValue("theme", mode)
        self._apply_theme_mode()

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
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("historyOpen", self.history_panel.isVisibleTo(self))
        self.settings.setValue("historyWidth", self.history_panel.width())
        self.settings.setValue("theme", self._theme_mode)
        self.settings.setValue("viewMode", self._view_mode)
        self.settings.setValue("angleMode", self.engine.angle_mode)
        self.settings.sync()

    def closeEvent(self, event: QEvent) -> None:
        self._save_settings()
        super().closeEvent(event)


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
    window = MainWindow()
    window.show()
    return app.exec()
