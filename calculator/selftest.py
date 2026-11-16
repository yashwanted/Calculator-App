"""Checks that a built app really works, run by build_app.sh after each build.

``Calculator --self-test result.json`` starts the real UI from inside the
bundle, types a calculation with real key events, tries each mode, and checks
saving and restoring. It uses a temporary folder, so your own history and
settings are never read or changed. The window is on screen only for a moment.

It also makes one real HTTPS request, to prove that the bundled certificates
work. Being offline is not a failure, since that says nothing about the build;
a certificate that can't be verified is.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import (
    QElapsedTimer,
    QEvent,
    QObject,
    QSettings,
    Qt,
    qInstallMessageHandler,
)
from PySide6.QtGui import QAction, QKeyEvent

from . import __version__, net, updates
from .history import HistoryStore, default_history_path
from .ui import (
    VIEW_CONVERT,
    VIEW_SCIENTIFIC,
    VIEW_STANDARD,
    MainWindow,
    create_application,
)

_KEYS = {
    "2": Qt.Key.Key_2,
    "3": Qt.Key.Key_3,
    "4": Qt.Key.Key_4,
    "+": Qt.Key.Key_Plus,
    "*": Qt.Key.Key_Asterisk,
    "=": Qt.Key.Key_Equal,
}


def _wait(app, milliseconds: int) -> None:
    timer = QElapsedTimer()
    timer.start()
    while timer.elapsed() < milliseconds:
        app.processEvents()


def _type(app, window: MainWindow, text: str) -> None:
    for char in text:
        event = QKeyEvent(
            QEvent.Type.KeyPress, _KEYS[char], Qt.KeyboardModifier.NoModifier, char
        )
        app.sendEvent(window, event)


class _IgnoreRealInput(QObject):
    """Drops keyboard and mouse events that come from the user.

    The test drives the window with events it sends itself. Anything typed or
    clicked for real while a build runs must not reach it: a stray E would put
    the constant e on the display and fail a perfectly good build.
    """

    _INPUT = (
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
        QEvent.Type.ShortcutOverride,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.Wheel,
    )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # "Spontaneous" events are the ones that came from the window system.
        return event.type() in self._INPUT and event.spontaneous()


def _show_quietly(window: MainWindow) -> None:
    """Show the window without giving it keyboard focus.

    Otherwise keys typed in another app while a build runs could land here:
    a stray T or H would change the theme or history panel mid-test.
    """
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    window.show()


def _check_saved_state(app, folder: Path) -> list[str]:
    """Use the window, close it, and confirm that a new window restores it all."""
    problems: list[str] = []
    settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
    history_path = folder / "history.json"

    window = MainWindow(settings, HistoryStore(history_path))
    _show_quietly(window)
    _wait(app, 200)
    _type(app, window, "2+3*4=")
    if window.value_label.text() != "14":
        problems.append(f"2+3*4 displayed {window.value_label.text()!r}")
    for mode in ("light", "dark"):
        window.set_theme_mode(mode)
        _wait(app, 50)
        if window.grab().isNull():
            problems.append(f"could not render the {mode} theme")
    titles = {action.text() for action in window.findChildren(QAction)}
    for title in ("About Calculator", "Keyboard Shortcuts", "Minimize"):
        if title not in titles:
            problems.append(f"menu item {title!r} is missing")
    box, _github = window.about_box()
    if __version__ not in box.informativeText():
        problems.append("the About window doesn't show the version")
    problems += _check_modes(app, window)
    problems += _check_settings(app, window)
    window._set_history_open(True)
    _wait(app, 50)
    window.close()

    restored = MainWindow(settings, HistoryStore(history_path))
    _show_quietly(restored)
    _wait(app, 100)
    results = [entry.result for entry in restored.history.entries]
    if results != ["8.04672 km", "0.5", "14"]:
        problems.append(f"history was not restored: {results}")
    if not restored.history_panel.isVisible():
        problems.append("history panel state was not restored")
    if restored._theme_mode != "dark":
        problems.append("theme was not restored")
    if restored.number_format.key != "dot-comma" or restored.engine.decimal_places != 2:
        problems.append("number settings were not restored")
    if restored.value_label.text() != "0,00":
        problems.append(f"number format not applied: {restored.value_label.text()!r}")
    if restored._view_mode != VIEW_STANDARD:
        problems.append("mode was not restored")
    restored.close()
    return problems


def _check_modes(app, window: MainWindow) -> list[str]:
    """Try Scientific and Convert mode with a known answer each."""
    problems: list[str] = []
    window.set_view_mode(VIEW_SCIENTIFIC, animate=False)
    _wait(app, 50)
    for key in ("AC", "3", "0", "sin", "="):
        window.press(key)
    if window.value_label.text() != "0.5" or not window.scientific_panel.isVisible():
        problems.append(f"sin(30) displayed {window.value_label.text()!r}")

    window.set_view_mode(VIEW_CONVERT, animate=False)
    _wait(app, 50)
    panel = window.convert_panel
    panel.set_category("length")
    panel.set_units("mi", "km")
    for key in ("AC", "5", "="):
        window.press(key)
    if panel.result_label.text() != "= 8.04672 km" or not panel.isVisible():
        problems.append(f"5 mi converted to {panel.result_label.text()!r}")
    if window.grab().isNull():
        problems.append("could not render Convert mode")

    window.set_view_mode(VIEW_STANDARD, animate=False)
    _wait(app, 50)
    window.press("AC")
    return problems


def _check_settings(app, window: MainWindow) -> list[str]:
    """Open the Settings window and change the number format through it."""
    problems: list[str] = []
    window.show_settings()
    dialog = window._settings_window
    _wait(app, 50)
    if dialog is None or dialog.grab().isNull():
        return ["could not show the Settings window"]
    window.set_number_format("dot-comma")
    window.set_decimal_places(2)
    if dialog.number_format.currentData() != "dot-comma":
        problems.append("the Settings window didn't follow a change")
    dialog.close()
    return problems


def _check_https() -> tuple[str, list[str]]:
    """One real request, to prove HTTPS and the bundled certificates work.

    Returns what happened, and any problems. Only a failure to verify the
    server counts as a problem.
    """
    try:
        updates.latest_release()
    except net.CertificateError as error:
        return "certificate error", [f"HTTPS certificates don't work: {error}"]
    except net.NetworkError as error:
        return f"offline or unavailable ({error})", []
    return "ok", []


def run_self_test(output_path: str) -> int:
    """Write a JSON report to ``output_path``; return 0 if everything passed."""
    report: dict = {"version": __version__, "frozen": hasattr(sys, "frozen")}
    problems: list[str] = []
    qt_messages: list[str] = []
    try:
        qInstallMessageHandler(lambda _type, _context, text: qt_messages.append(text))
        app = create_application(["Calculator"])
        input_filter = _IgnoreRealInput(app)
        app.installEventFilter(input_filter)
        report["platform"] = app.platformName()
        report["settings_file"] = QSettings().fileName()
        report["history_file"] = str(default_history_path())

        if app.platformName() != "cocoa":
            problems.append(f"unexpected platform {app.platformName()}")
        if report["frozen"]:
            bundle = Path(sys.executable).resolve().parents[2]
            report["bundle"] = str(bundle)
            for key in ("settings_file", "history_file"):
                if Path(report[key]).resolve().is_relative_to(bundle):
                    problems.append(f"{key} is inside the app bundle")
        with tempfile.TemporaryDirectory() as folder:
            problems += _check_saved_state(app, Path(folder))
        report["https"], https_problems = _check_https()
        problems += https_problems
        problems += [f"Qt: {message}" for message in qt_messages]
    except Exception as error:  # The report must be written whatever goes wrong.
        problems.append(f"{type(error).__name__}: {error}")

    report["problems"] = problems
    report["passed"] = not problems
    Path(output_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if not problems else 1
