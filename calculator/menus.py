"""The menu bar, the About and Keyboard Shortcuts windows, and greying
out menu items that can't act.

A part of ``MainWindow``; see ``ui``."""

from __future__ import annotations

from typing import Callable

from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QMessageBox,
    QPushButton,
)

from . import __version__
from .icon import make_app_icon
from .keys import KEYBOARD_SHORTCUTS
from .theme import (
    MODE_LABELS,
    THEME_MODES,
)
from .window_constants import (
    VIEW_CONVERT,
    VIEW_MODES,
    VIEW_LABELS,
    PROJECT_URL,
)


class MenusMixin:
    """The menu bar and the Help windows. Mixed into ``ui.MainWindow``."""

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
        self.history_action.triggered.connect(
            lambda checked: self._set_history_open(checked, animate=True)
        )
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
        github_action.triggered.connect(lambda: self._open_url(PROJECT_URL))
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
            self._open_url(PROJECT_URL)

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
