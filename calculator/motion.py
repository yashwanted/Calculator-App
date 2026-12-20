"""Switching modes, and sliding panels in and out with the window
resizing to match.

A part of ``MainWindow``; see ``ui``."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import (
    QEasingCurve,
    QVariantAnimation,
)
from PySide6.QtWidgets import QWidget

from .widgets import reduced_motion
from .window_constants import (
    VIEW_SCIENTIFIC,
    VIEW_CONVERT,
    VIEW_MODES,
    DEFAULT_SCIENTIFIC_HEIGHT,
    MODE_ANIMATION_MS,
    ROWS_GAP,
    KEYPAD_SHARES,
    SCIENTIFIC_SHARES,
)


class MotionMixin:
    """Switching modes and sliding panels in and out. Mixed into ``ui.MainWindow``."""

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
        # Closing a panel returns the window to the height it had before the
        # panel opened, unless it has been resized since. (The layout shares
        # out spare height with rounding, so subtracting can be a pixel off.)
        sizes = self._heights_around_panels.pop(panel, None)
        if not show and sizes is not None and sizes[1] == self.height():
            base_height = sizes[0]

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
            # Sized before it is shown, so the layout never sees it full height.
            panel.setFixedHeight(offset - opened)
            if not rows and opened >= gap:
                panel.setVisible(True)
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
                if show:
                    self._heights_around_panels[panel] = (base_height, self.height())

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

    def _set_history_open(self, is_open: bool, animate: bool = False) -> None:
        """Show or hide the panel, widening the window rather than the keypad.
        Animated, the panel slides in from the right at its full width."""
        if is_open and self._compact:
            self.set_compact(False)  # The panel doesn't fit in compact mode.
        self._finish_mode_animation()
        panel = self.history_panel
        if is_open == panel.isVisible():
            self._sync_history_controls()
            return
        can_resize = not (self.isMaximized() or self.isFullScreen())
        # Measure first: showing the panel can itself grow the window to fit.
        full = panel.width()
        start, target = (0, full) if is_open else (full, 0)
        base_width = self.width() - start  # The window without the panel.
        box = self._history_box

        def place(offset: int) -> None:
            box.set_reveal(offset)
            if can_resize:
                # The new minimum width must hold first, or a closing panel
                # can't shrink the window until the next frame.
                self.centralWidget().layout().activate()
                self.layout().activate()
                self.resize(base_width + offset, self.height())

        def finish() -> None:
            panel.setVisible(is_open)
            box.set_reveal(None)
            if can_resize:
                # Both layouts must recalculate, or the old minimum still holds.
                self.centralWidget().layout().activate()
                self.layout().activate()
                self.resize(base_width + target, self.height())
            self._sync_history_controls()

        if not animate or not can_resize or reduced_motion() or not self.isVisible():
            finish()
            return
        if is_open:
            box.set_reveal(0)
            panel.setVisible(True)
        self.history_button.setChecked(is_open)
        self.history_action.setChecked(is_open)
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
