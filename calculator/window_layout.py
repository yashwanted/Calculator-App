"""The window's widgets, sizes and colours: building the layout, compact
mode, the history panel's width, zoom and full screen, themes, and saving
the window's state.

A part of ``MainWindow``; see ``ui``."""

from __future__ import annotations


from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QFont,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .convert_panel import CONVERT_PANEL_HEIGHT, ConvertPanel
from .update_banner import BANNER_HEIGHT, UpdateBanner
from .history_panel import HistoryPanel
from .keys import (
    BUTTON_ROWS,
    SCIENTIFIC_ROWS,
    SPOKEN_NAMES,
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
from .widgets import CalcButton, FitLabel, IconButton, SegmentedControl
from .window_constants import (
    PREVIEW_HEIGHT,
    PREVIEW_TEXT_PIXELS,
    DEFAULT_WINDOW_SIZE,
    VALUE_TEXT_PIXELS,
    VIEW_SCIENTIFIC,
    VIEW_CONVERT,
    VIEW_MODES,
    VIEW_LABELS,
    DEFAULT_SCIENTIFIC_HEIGHT,
    ROWS_GAP,
    COMPACT_SIZE,
    KEYPAD_SHARES,
    SCIENTIFIC_SHARES,
    DISPLAY_STRETCH,
)


class LayoutMixin:
    """The window's widgets, sizes and colours. Mixed into ``ui.MainWindow``."""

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
        # The answer so far, in grey, while a calculation is being typed.
        self.preview_label = FitLabel(
            max_pixels=PREVIEW_TEXT_PIXELS, min_pixels=11, weight=QFont.Weight.Normal
        )
        self.preview_label.setFixedHeight(PREVIEW_HEIGHT)
        self.preview_label.setVisible(self.live_answer)
        pane.addSpacing(2)
        pane.addWidget(self.expression_label)
        pane.addWidget(self.value_label, DISPLAY_STRETCH)
        pane.addWidget(self.preview_label)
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
