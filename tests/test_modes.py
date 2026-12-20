"""Tests for the mode switch and the scientific keypad."""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QAccessible  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from calculator import motion, ui  # noqa: E402
from calculator.engine import DEGREES, RADIANS  # noqa: E402
from calculator.history import HistoryStore  # noqa: E402
from calculator.keys import SCIENTIFIC_ROWS  # noqa: E402

SHIFT = Qt.KeyboardModifier.ShiftModifier


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_window(folder):
    settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
    window = ui.MainWindow(settings, HistoryStore(folder / "history.json"))
    window.show()
    QApplication.processEvents()
    return window


@pytest.fixture
def window(app, tmp_path):
    window = make_window(tmp_path)
    yield window
    window.close()


@pytest.fixture
def scientific(window):
    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    QApplication.processEvents()
    return window


def click(window, *keys):
    for key in keys:
        QTest.mouseClick(window.buttons[key], Qt.MouseButton.LeftButton)


def type_text(window, text):
    for char in text:
        QTest.keyClick(window, char)


def spoken(widget):
    return QAccessible.queryAccessibleInterface(widget).text(QAccessible.Text.Name)


# --- Switching modes -----------------------------------------------------------


def test_starts_in_standard_mode_with_scientific_rows_hidden(window):
    assert window._view_mode == ui.VIEW_STANDARD
    assert not window.scientific_panel.isVisible()
    assert window.mode_switch.index() == 0
    assert window.view_actions[ui.VIEW_STANDARD].isChecked()


def test_switching_grows_the_window_and_never_squeezes_the_keypad(window):
    height = window.height()
    key_height = window.buttons["7"].height()
    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    QApplication.processEvents()
    assert window.scientific_panel.isVisible()
    assert window.height() > height + 80
    assert abs(window.buttons["7"].height() - key_height) <= 1
    assert window.buttons["sin"].height() >= 28

    window.set_view_mode(ui.VIEW_STANDARD, animate=False)
    QApplication.processEvents()
    assert not window.scientific_panel.isVisible()
    assert window.height() == height
    assert abs(window.buttons["7"].height() - key_height) <= 1


def test_animated_switch_ends_at_the_same_size(window):
    height = window.height()
    window.set_view_mode(ui.VIEW_SCIENTIFIC)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    grown = window.height()
    assert window.scientific_panel.isVisible() and grown > height + 80
    window.set_view_mode(ui.VIEW_STANDARD)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert not window.scientific_panel.isVisible()
    assert window.height() == height

    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    QApplication.processEvents()
    assert window.height() == grown


def test_keypad_holds_still_during_the_animation(window):
    key_height = window.buttons["7"].height()
    display_height = window.value_label.height()
    window.set_view_mode(ui.VIEW_SCIENTIFIC)
    for _ in range(4):
        QTest.qWait(30)
        assert abs(window.buttons["7"].height() - key_height) <= 1
        assert window.value_label.height() == display_height
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert abs(window.buttons["7"].height() - key_height) <= 1


def test_switching_back_mid_animation_does_not_drift(window):
    height = window.height()
    window.set_view_mode(ui.VIEW_SCIENTIFIC)
    QTest.qWait(40)
    window.set_view_mode(ui.VIEW_STANDARD)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert not window.scientific_panel.isVisible()
    assert abs(window.height() - height) <= 2


def test_mode_switch_control_and_menu_shortcuts(window):
    QTest.mouseClick(window.mode_switch.segments[1], Qt.MouseButton.LeftButton)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert window._view_mode == ui.VIEW_SCIENTIFIC
    assert window.view_actions[ui.VIEW_SCIENTIFIC].isChecked()
    window.view_actions[ui.VIEW_STANDARD].trigger()
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert window._view_mode == ui.VIEW_STANDARD
    assert window.mode_switch.index() == 0
    assert window.view_actions[ui.VIEW_SCIENTIFIC].shortcut().toString() == "Ctrl+2"


def test_calculation_memory_and_history_survive_a_mode_switch(window):
    type_text(window, "2*3=")
    type_text(window, "12+")
    click(window, "M+")
    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    assert window.expression_label.text() == "12 +"
    assert window.engine.has_memory
    assert len(window.history.entries) == 1
    type_text(window, "3=")
    assert window.value_label.text() == "15"


def test_mode_and_angle_unit_are_remembered(app, tmp_path):
    first = make_window(tmp_path)
    first.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    first.toggle_angle_mode()
    QApplication.processEvents()
    size = first.size()
    first.close()

    second = make_window(tmp_path)
    try:
        assert second._view_mode == ui.VIEW_SCIENTIFIC
        assert second.scientific_panel.isVisible()
        assert second.engine.angle_mode == RADIANS
        assert second.buttons["angle"].label == "Rad"
        assert second.size() == size
    finally:
        second.close()


# --- Scientific keys -----------------------------------------------------------


def test_clicking_scientific_keys(scientific):
    type_text(scientific, "30")
    click(scientific, "sin")
    assert scientific.value_label.text() == "0.5"
    assert scientific.expression_label.text() == "sin(30)"
    click(scientific, "AC", "2", "^", "1", "0", "=")
    assert scientific.value_label.text() == "1,024"
    click(scientific, "AC", "5", "fact")
    assert scientific.value_label.text() == "120"
    click(scientific, "AC", "pi")
    assert scientific.value_label.text() == "3.141592653589793"


def test_second_changes_what_the_keys_do(scientific):
    assert scientific.buttons["sin"].label == "sin"
    click(scientific, "second")
    assert scientific.buttons["sin"].label == "sin⁻¹"
    assert scientific.buttons["log"].label == "10ˣ"
    assert scientific.buttons["pi"].label == "e"
    type_text(scientific, "1")
    click(scientific, "sin")  # Now inverse sine.
    assert scientific.value_label.text() == "90"
    click(scientific, "AC", "3", "log")  # Now 10ˣ.
    assert scientific.value_label.text() == "1,000"
    click(scientific, "second")
    assert scientific.buttons["sin"].label == "sin"
    click(scientific, "AC", "9", "0", "sin")
    assert scientific.value_label.text() == "1"


def test_root_key(scientific):
    click(scientific, "second")
    click(scientific, "8", "root", "3", "=")
    assert scientific.value_label.text() == "2"
    assert scientific.expression_label.text() == "8 ʸ√ 3 ="


def test_angle_unit_button_and_key(scientific):
    assert scientific.buttons["angle"].label == "Deg"
    click(scientific, "angle")
    assert scientific.engine.angle_mode == RADIANS
    assert scientific.buttons["angle"].label == "Rad"
    click(scientific, "pi", "sin")
    assert scientific.value_label.text() == "0"
    QTest.keyClick(scientific, Qt.Key.Key_D)
    assert scientific.engine.angle_mode == DEGREES
    assert scientific.buttons["angle"].label == "Deg"


def test_power_and_factorial_keys_work_in_every_mode(window):
    # Typed symbols, so they work in Standard mode too.
    type_text(window, "2^10=")
    assert window.value_label.text() == "1,024"
    type_text(window, "5!")
    assert window.value_label.text() == "120"


def test_scientific_letter_keys(scientific):
    type_text(scientific, "30")
    QTest.keyClick(scientific, Qt.Key.Key_S)
    assert scientific.value_label.text() == "0.5"
    QTest.keyClick(scientific, Qt.Key.Key_S, SHIFT)
    assert scientific.value_label.text() == "30"
    QTest.keyClick(scientific, Qt.Key.Key_P)
    assert scientific.value_label.text() == "3.141592653589793"
    QTest.keyClick(scientific, Qt.Key.Key_E)
    assert scientific.value_label.text() == "2.718281828459045"
    QTest.keyClick(scientific, Qt.Key.Key_D)
    assert scientific.engine.angle_mode == RADIANS


@pytest.mark.parametrize("mode", [ui.VIEW_STANDARD, ui.VIEW_CONVERT])
@pytest.mark.parametrize(
    "key, shift",
    [
        (Qt.Key.Key_S, False), (Qt.Key.Key_O, False), (Qt.Key.Key_G, False),
        (Qt.Key.Key_P, False), (Qt.Key.Key_E, False), (Qt.Key.Key_S, True),
        (Qt.Key.Key_O, True), (Qt.Key.Key_G, True), (Qt.Key.Key_D, False),
    ],
)
def test_scientific_letters_do_nothing_in_other_modes(window, mode, key, shift):
    window.set_view_mode(mode, animate=False)
    type_text(window, "30")
    before = window.engine.snapshot(), window.engine.angle_mode
    QTest.keyClick(window, key, SHIFT if shift else Qt.KeyboardModifier.NoModifier)
    assert (window.engine.snapshot(), window.engine.angle_mode) == before
    assert window.value_label.text() == "30"


def test_scientific_letters_do_nothing_in_compact_mode(scientific):
    scientific.set_compact(True)
    type_text(scientific, "30")
    QTest.keyClick(scientific, Qt.Key.Key_S)
    assert scientific.value_label.text() == "30"


def test_domain_errors_show_a_friendly_message(scientific):
    type_text(scientific, "90")
    click(scientific, "tan")
    assert scientific.value_label.text() == "Not defined"
    type_text(scientific, "5")
    assert scientific.value_label.text() == "5"


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_scientific_mode_draws_in_both_themes(scientific, mode):
    scientific.set_theme_mode(mode)
    scientific.set_second(True)
    assert not scientific.grab().isNull()


# --- Accessibility -------------------------------------------------------------


def test_scientific_keys_have_spoken_names_that_follow_second(scientific):
    for row in SCIENTIFIC_ROWS:
        for spec in row:
            name = spoken(scientific.buttons[spec.key])
            assert name and name.replace(" ", "").replace(",", "").isalnum(), spec.key
    assert spoken(scientific.buttons["sin"]) == "Sine"
    assert spoken(scientific.buttons["angle"]) == "Angle unit, degrees"
    scientific.set_second(True)
    assert spoken(scientific.buttons["sin"]) == "Inverse sine"
    assert spoken(scientific.buttons["second"]) == "Second functions, on"
    scientific.toggle_angle_mode()
    assert spoken(scientific.buttons["angle"]) == "Angle unit, radians"


def test_mode_switch_is_named(window):
    assert spoken(window.mode_switch) == "Mode"
    assert [spoken(segment) for segment in window.mode_switch.segments] == [
        "Standard",
        "Scientific",
        "Convert",
    ]


def test_reduce_motion_switches_instantly(window, monkeypatch):
    monkeypatch.setattr(motion, "reduced_motion", lambda: True)
    height = window.height()
    window.set_view_mode(ui.VIEW_SCIENTIFIC)
    QApplication.processEvents()
    assert window._mode_animation is None
    assert window.scientific_panel.isVisible()
    assert window.height() > height + 80
