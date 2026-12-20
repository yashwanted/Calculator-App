"""What the keys do: key presses, undo and redo, copy and paste, the
scientific keys, and short messages on the display.

A part of ``MainWindow``; see ``ui``."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QGuiApplication,
    QKeyEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
)

from .engine import (
    DEGREES,
    INVALID_INPUT_MESSAGE,
    RADIANS,
    TOO_LONG_MESSAGE,
)
from . import numfmt
from .keys import (
    SPOKEN_NAMES,
    engine_key_for_event,
)
from .window_constants import (
    VIEW_SCIENTIFIC,
    RESULT_SETTLE_MS,
    TRANSIENT_MESSAGE_MS,
    VIEW_CONVERT,
    MAX_UNDO,
)

logger = logging.getLogger(__name__)


class ActionsMixin:
    """What the keys and the Edit menu do. Mixed into ``ui.MainWindow``."""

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
                self.value_label.settle(RESULT_SETTLE_MS)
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

    def announce(self, message: str) -> None:
        """Have VoiceOver (when running) speak a result or message."""
        if QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, message))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        scientific = self._view_mode == VIEW_SCIENTIFIC and not self._compact
        key = engine_key_for_event(event, scientific)
        if key is not None:
            self.press(key)
            if key in self.buttons:
                self.buttons[key].flash()
            return
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if modifiers == Qt.KeyboardModifier.NoModifier:
            if event.key() == Qt.Key.Key_D and scientific:
                self.toggle_angle_mode()
                self.buttons["angle"].flash()
                return
            if event.key() == Qt.Key.Key_H:
                # The menu item's tick changes as a slide starts, so a second
                # press during the slide reverses it rather than being lost.
                self._set_history_open(
                    not self.history_action.isChecked(), animate=True
                )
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

    def _show_feedback(self, message: str) -> None:
        self._show_expression_message(message)
        self.announce(message)
