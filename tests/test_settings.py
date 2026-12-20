"""Tests for undo and redo, number formats, decimal places, the Settings
window, Always on Top, compact mode and saved memory."""

import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from calculator import actions, numfmt, ui, widgets  # noqa: E402
from calculator.engine import DEGREES, RADIANS, Calculator, format_number  # noqa: E402
from calculator.history import HistoryStore  # noqa: E402

THIN = " "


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


def type_text(window, text):
    QTest.keyClicks(window, text)


def value(window):
    return window.value_label.text()


def expression(window):
    return window.expression_label.text()


# --- Engine pieces -------------------------------------------------------------


@pytest.mark.parametrize(
    "number, places, expected",
    [
        ("3.14159", 2, "3.14"),
        ("2.5", 0, "3"),
        ("0.125", 2, "0.13"),
        ("1234.5", 2, "1,234.50"),
        ("-1234.565", 2, "-1,234.57"),
        ("-0.001", 2, "0.00"),
        ("0", 3, "0.000"),
        ("0.1", 10, "0.1000000000"),
        ("1e20", 2, "1e+20"),
        ("5", None, "5"),
        ("0", None, "0"),
    ],
)
def test_fixed_decimal_places(number, places, expected):
    assert format_number(Decimal(number), places) == expected


def test_snapshot_and_restore_return_to_the_exact_state():
    calculator = Calculator()
    for key in ["1", "2", "+", "3", "M+"]:
        calculator.press(key)
    state = calculator.snapshot()
    shown = (calculator.display, calculator.expression, calculator.memory)
    for key in ["=", "sqrt", "MC", "(", "9"]:
        calculator.press(key)
    assert (calculator.display, calculator.expression, calculator.memory) != shown
    calculator.restore(state)
    assert (calculator.display, calculator.expression, calculator.memory) == shown
    assert calculator.snapshot() == state
    calculator.press("=")
    assert calculator.display == "15"


@pytest.mark.parametrize(
    "key, shown, back",
    [
        ("comma-dot", "1,250.5 × 1.08", "1,250.5 × 1.08"),
        ("dot-comma", "1.250,5 × 1,08", "1250.5 × 1.08"),
        ("space-comma", f"1{THIN}250,5 × 1,08", "1250.5 × 1.08"),
        ("plain", "1250.5 × 1.08", "1250.5 × 1.08"),
    ],
)
def test_number_formats_round_trip(key, shown, back):
    number_format = numfmt.format_for(key)
    assert numfmt.localize("1,250.5 × 1.08", number_format) == shown
    assert numfmt.to_canonical(shown, number_format) == back


def test_pasted_text_in_the_other_convention_is_recognised():
    comma = numfmt.format_for("dot-comma")
    assert numfmt.to_canonical("1,234.5", comma) == "1,234.5"
    assert numfmt.to_canonical("3,5", comma) == "3.5"
    assert numfmt.to_canonical("1.234", comma) == "1234"
    spaced = numfmt.format_for("space-comma")
    assert numfmt.to_canonical("1 234,5 + 2", spaced) == "1234.5 + 2"
    assert numfmt.to_canonical("1\u00a0234,5", comma) == "1234.5"
    assert numfmt.format_for("nonsense") is numfmt.DEFAULT_FORMAT


# --- Undo and redo -------------------------------------------------------------


def test_undo_steps_back_through_typing_and_redo_returns(window):
    type_text(window, "12+3")
    window.undo()
    assert expression(window) == "12 +" and value(window) == "12"
    window.undo()
    assert expression(window) == "" and value(window) == "12"
    window.undo()
    assert value(window) == "1"
    window.undo()
    assert value(window) == "0"
    window.undo()  # Nothing left: harmless.
    assert value(window) == "0"
    for _ in range(4):
        window.redo()
    assert expression(window) == "12 + 3" and value(window) == "3"
    window.redo()  # Nothing left: harmless.
    type_text(window, "=")
    assert value(window) == "15"


def test_all_clear_equals_and_backspace_are_undoable(window):
    type_text(window, "7*6=")
    QTest.keyClick(window, Qt.Key.Key_A)  # All clear.
    assert value(window) == "0"
    window.undo()
    assert value(window) == "42" and expression(window) == "7 × 6 ="
    window.undo()
    assert expression(window) == "7 × 6"
    QTest.keyClick(window, Qt.Key.Key_Backspace)
    assert expression(window) == "7 ×"
    window.undo()
    assert expression(window) == "7 × 6"


def test_new_input_clears_redo(window):
    type_text(window, "12")
    window.undo()
    type_text(window, "9")
    window.redo()
    assert value(window) == "19"


def test_paste_and_history_loads_are_undoable(window):
    type_text(window, "5+")
    QGuiApplication.clipboard().setText("(2+3)*4")
    window.paste_clipboard()
    assert value(window) == "20"
    window.undo()
    assert expression(window) == "5 +"
    type_text(window, "1=")
    entry = window.history.entries[0]
    QTest.keyClick(window, Qt.Key.Key_A)
    type_text(window, "9")
    window.history_panel.use_result.emit(entry)
    assert value(window) == "6"
    window.undo()
    assert value(window) == "9"
    window.history_panel.use_calculation.emit(entry)
    assert expression(window) == "5 + 1"
    window.undo()
    assert value(window) == "9"


def test_keys_that_change_nothing_add_no_undo_step(window):
    type_text(window, "5")
    QTest.keyClick(window, Qt.Key.Key_ParenRight)  # No bracket to close.
    window.undo()
    assert value(window) == "0"


def test_undo_stack_is_bounded(window, monkeypatch):
    monkeypatch.setattr(actions, "MAX_UNDO", 5)
    type_text(window, "123456789")
    assert len(window._undo_stack) == 5
    for _ in range(10):
        window.undo()
    assert value(window) == "1,234"


def test_memory_changes_are_undoable(window):
    type_text(window, "5")
    QTest.keyClick(window, Qt.Key.Key_M)
    assert window.engine.has_memory
    window.undo()
    assert not window.engine.has_memory
    assert not window.memory_indicator.isVisibleTo(window)


def test_undo_puts_back_whichever_happened_last(window):
    type_text(window, "1+1=")
    type_text(window, "2+2=")
    type_text(window, "7")
    window._clear_history()
    assert window.history.entries == []
    type_text(window, "8")
    window.undo()  # The 8.
    assert value(window) == "7" and window.history.entries == []
    window.undo()  # Then clearing the history.
    assert len(window.history.entries) == 2 and value(window) == "7"
    window.undo()  # Then the 7.
    assert value(window) == "4"


def test_undo_and_redo_menu_shortcuts(window):
    assert window.undo_action.shortcut() == QKeySequence(QKeySequence.StandardKey.Undo)
    assert window.redo_action.shortcut() == QKeySequence(QKeySequence.StandardKey.Redo)
    type_text(window, "5")
    window.undo_action.trigger()
    assert value(window) == "0"
    window.redo_action.trigger()
    assert value(window) == "5"


# --- Number format --------------------------------------------------------------


def test_number_format_applies_everywhere(window):
    type_text(window, "1250.5*2=")
    window._set_history_open(True)
    window.set_number_format("dot-comma")
    assert value(window) == "2.501"
    assert expression(window) == "1.250,5 × 2 ="
    assert window.buttons["."].label == ","
    panel = window.history_panel
    item = panel.item_for(panel.shown_entries()[0])
    assert item.data(Qt.ItemDataRole.AccessibleTextRole) == "1.250,5 × 2 = 2.501"

    window.set_number_format("space-comma")
    assert value(window) == f"2{THIN}501"
    window.set_number_format("plain")
    assert value(window) == "2501" and expression(window) == "1250.5 × 2 ="
    assert window.buttons["."].label == "."


def test_typing_copying_and_pasting_follow_the_format(window):
    window.set_number_format("dot-comma")
    type_text(window, "1234,5")  # The comma key is the decimal point.
    assert value(window) == "1.234,5"
    window.copy_result()
    assert QGuiApplication.clipboard().text() == "1234,5"
    QTest.keyClick(window, Qt.Key.Key_A)
    QGuiApplication.clipboard().setText("1.000,25 + 2,5")
    window.paste_clipboard()
    type_text(window, "=")
    assert value(window) == "1.002,75"
    QTest.keyClick(window, Qt.Key.Key_A)
    QGuiApplication.clipboard().setText("1,234.5")  # Clearly the other style.
    window.paste_clipboard()
    assert value(window) == "1.234,5"


def test_history_search_and_copy_follow_the_format(window):
    type_text(window, "1250.5*2=")
    type_text(window, "3+4=")
    window.set_number_format("dot-comma")
    panel = window.history_panel
    panel.search.setText("1250,5")
    assert [entry.result for entry in panel.shown_entries()] == ["2,501"]
    entry = panel.shown_entries()[0]
    assert window._history_copy_text(entry) == "2501"
    panel.search.setText("")
    type_text(window, "1/8=")
    assert window._history_copy_text(window.history.entries[0]) == "0,125"


def test_error_messages_are_not_reformatted(window):
    window.set_number_format("dot-comma")
    type_text(window, "1/0=")
    assert value(window) == "Can't divide by zero"


# --- Decimal places -------------------------------------------------------------


def test_decimal_places_round_the_display_but_not_the_value(window):
    type_text(window, "2/3=")
    window._set_history_open(True)
    window.set_decimal_places(2)
    assert value(window) == "0.67"
    panel = window.history_panel
    item = panel.item_for(panel.shown_entries()[0])
    assert item.data(Qt.ItemDataRole.AccessibleTextRole) == "2 ÷ 3 = 0.67"
    window.copy_result()
    assert QGuiApplication.clipboard().text() == "0.6666666666666667"
    type_text(window, "*3=")
    assert value(window) == "2.00"  # The full value was kept.
    type_text(window, "1.5")
    assert value(window) == "1.5"  # What you type is shown as typed.
    window.set_decimal_places(None)
    type_text(window, "=")
    assert value(window) == "1.5"


@pytest.mark.parametrize("places", [-1, 11, 99])
def test_out_of_range_decimal_places_mean_automatic(window, places):
    window.set_decimal_places(places)
    assert window.engine.decimal_places is None


# --- Settings window ------------------------------------------------------------


def test_settings_window_shows_and_changes_settings(window):
    window.show_settings()
    dialog = window._settings_window
    assert dialog.isVisible()
    assert dialog.appearance.currentData() == window.theme_mode
    assert dialog.number_format.currentData() == "comma-dot"
    assert dialog.decimal_places.currentData() is None
    assert dialog.angle_unit.currentData() == DEGREES
    assert not dialog.always_on_top.isChecked()
    assert dialog.check_updates.isChecked() and dialog.download_rates.isChecked()

    def choose(combo, data):
        combo.setCurrentIndex(combo.findData(data))
        combo.activated.emit(combo.currentIndex())

    choose(dialog.appearance, "dark")
    choose(dialog.number_format, "dot-comma")
    choose(dialog.decimal_places, 3)
    choose(dialog.angle_unit, RADIANS)
    dialog.always_on_top.click()
    dialog.check_updates.click()
    dialog.download_rates.click()
    assert window.theme_mode == "dark"
    assert window.number_format.key == "dot-comma"
    assert window.engine.decimal_places == 3
    assert window.engine.angle_mode == RADIANS
    assert window.buttons["angle"].label == "Rad"
    assert window.always_on_top and not window.auto_updates and not window.auto_rates


def test_settings_window_follows_changes_made_elsewhere(window):
    window.show_settings()
    dialog = window._settings_window
    # Checked one at a time: each change must update the window by itself.
    window.toggle_angle_mode()
    assert dialog.angle_unit.currentData() == RADIANS
    QTest.keyClick(window, Qt.Key.Key_T)
    assert dialog.appearance.currentData() == window.theme_mode == "light"
    window.always_on_top_action.trigger()
    assert dialog.always_on_top.isChecked()
    window.set_number_format("plain")
    assert dialog.number_format.currentData() == "plain"
    window.set_decimal_places(3)
    assert dialog.decimal_places.currentData() == 3
    window.set_auto_updates(False)
    assert not dialog.check_updates.isChecked()
    window.set_auto_rates(False)
    assert not dialog.download_rates.isChecked()


def test_reset_all_settings_keeps_history_and_memory(window):
    type_text(window, "5")
    QTest.keyClick(window, Qt.Key.Key_M)
    type_text(window, "+1=")
    window.set_theme_mode("dark")
    window.set_number_format("plain")
    window.set_decimal_places(4)
    window.set_angle_mode(RADIANS)
    window.set_always_on_top(True)
    window.set_auto_updates(False)
    window.set_auto_rates(False)
    window.show_settings()
    window._settings_window.reset_button.click()
    assert window.theme_mode == "system"
    assert window.number_format is numfmt.DEFAULT_FORMAT
    assert window.engine.decimal_places is None
    assert window.engine.angle_mode == DEGREES
    assert not window.always_on_top and window.auto_updates and window.auto_rates
    assert window._settings_window.decimal_places.currentData() is None
    assert window.engine.has_memory and len(window.history.entries) == 1


def test_settings_menu_item_is_the_standard_one(window):
    actions = {action.text(): action for action in window.findChildren(QAction)}
    settings = actions["Settings…"]
    assert settings.menuRole() == QAction.MenuRole.PreferencesRole
    assert settings.shortcut() == QKeySequence(QKeySequence.StandardKey.Preferences)
    settings.trigger()
    assert window._settings_window.isVisible()


def test_every_setting_and_memory_survive_a_restart(app, tmp_path):
    first = make_window(tmp_path)
    first.set_number_format("space-comma")
    first.set_decimal_places(2)
    first.set_always_on_top(True)
    first.set_auto_updates(False)
    first.set_auto_rates(False)
    type_text(first, "12.5")
    QTest.keyClick(first, Qt.Key.Key_M)
    first.close()

    second = make_window(tmp_path)
    try:
        assert second.number_format.key == "space-comma"
        assert second.engine.decimal_places == 2
        assert second.always_on_top and second.always_on_top_action.isChecked()
        assert second.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        assert not second.auto_updates and not second.auto_rates
        assert second.engine.memory == Decimal("12.5")
        assert second.memory_indicator.isVisibleTo(second)
        assert second.buttons["."].label == ","
        QTest.keyClick(second, Qt.Key.Key_L)  # Memory clear is saved too.
        second.close()
        third = make_window(tmp_path)
        assert not third.engine.has_memory
        third.close()
    finally:
        second.close()


def test_corrupt_saved_memory_is_ignored(app, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("memory", "not a number")
    settings.setValue("decimalPlaces", 500)
    settings.setValue("numberFormat", "martian")
    settings.sync()
    window = make_window(tmp_path)
    try:
        assert not window.engine.has_memory
        assert window.engine.decimal_places is None
        assert window.number_format is numfmt.DEFAULT_FORMAT
    finally:
        window.close()


# --- Always on Top --------------------------------------------------------------


def test_always_on_top_sets_the_window_flag_and_keeps_the_window_shown(window):
    geometry = window.geometry()
    window.always_on_top_action.trigger()
    QApplication.processEvents()
    assert window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert window.isVisible() and window.geometry().size() == geometry.size()
    window.set_always_on_top(False)
    assert not window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert window.isVisible() and not window.always_on_top_action.isChecked()


# --- Compact mode ---------------------------------------------------------------


def test_compact_mode_shows_only_display_and_keypad_then_restores(window):
    window._set_history_open(True)
    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    type_text(window, "12+3")
    QApplication.processEvents()
    size = window.size()

    window.compact_action.trigger()
    QApplication.processEvents()
    assert not window.toolbar_widget.isVisible()
    assert not window.history_panel.isVisible()
    assert not window.scientific_panel.isVisible()
    assert window.value_label.isVisible() and window.buttons["7"].isVisible()
    assert window.width() <= 340 and window.height() <= 480
    assert expression(window) == "12 + 3"
    type_text(window, "=")
    assert value(window) == "15"  # Still a working calculator.

    window.compact_action.trigger()
    QApplication.processEvents()
    assert window.toolbar_widget.isVisible()
    assert window.history_panel.isVisible()
    assert window.scientific_panel.isVisible()
    assert window.size() == size
    assert window.history_button.isChecked()


def test_choosing_a_mode_or_history_leaves_compact_mode(window):
    window.set_compact(True)
    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    QApplication.processEvents()
    assert not window._compact and not window.compact_action.isChecked()
    assert window.toolbar_widget.isVisible() and window.scientific_panel.isVisible()
    window.set_compact(True)
    QTest.keyClick(window, Qt.Key.Key_H)
    assert not window._compact and window.history_panel.isVisible()


def test_compact_mode_is_remembered_with_the_normal_layout_behind_it(app, tmp_path):
    first = make_window(tmp_path)
    first._set_history_open(True)
    QApplication.processEvents()
    normal = first.size()
    first.set_compact(True)
    first.close()

    second = make_window(tmp_path)
    try:
        assert second._compact and not second.toolbar_widget.isVisible()
        assert second.width() <= 340
        second.set_compact(False)
        QApplication.processEvents()
        assert second.size() == normal and second.history_panel.isVisible()
    finally:
        second.close()


def test_compact_and_settings_draw_in_both_themes(window):
    window.show_settings()
    for mode in ("light", "dark"):
        window.set_theme_mode(mode)
        window.set_compact(mode == "dark")
        assert not window.grab().isNull()
        assert not window._settings_window.grab().isNull()


# --- The answer shown while typing ---------------------------------------------


def preview(window):
    return window.preview_label.text()


def test_answer_shows_while_typing(window):
    type_text(window, "2+3*4")
    assert value(window) == "4"
    assert preview(window) == "= 14"
    type_text(window, "=")
    assert value(window) == "14" and preview(window) == ""


def test_no_answer_for_a_lone_number_or_an_error(window):
    type_text(window, "12")
    assert preview(window) == ""
    type_text(window, "/0")
    assert preview(window) == ""
    type_text(window, "=")
    assert preview(window) == ""


def test_answer_uses_the_number_format_and_decimal_places(window):
    window.set_number_format("dot-comma")
    type_text(window, "1000+0.5")
    assert preview(window) == "= 1.000,5"
    window.set_decimal_places(2)
    assert preview(window) == "= 1.000,50"


def test_answer_hidden_in_convert(window):
    type_text(window, "2+3")
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    assert preview(window) == ""
    window.set_view_mode(ui.VIEW_STANDARD, animate=False)
    assert preview(window) == "= 5"


def test_answer_setting_is_saved_and_reset(window, tmp_path):
    window.show_settings()
    checkbox = window._settings_window.live_answer
    assert checkbox.isChecked()
    checkbox.click()
    assert not window.live_answer and not window.preview_label.isVisibleTo(window)
    type_text(window, "2+3")
    assert preview(window) == ""
    window.settings.sync()
    second = make_window(tmp_path)
    assert second.live_answer is False  # Kept between launches.
    assert not second.preview_label.isVisibleTo(second)
    second.close()
    window._settings_window.reset_button.click()
    assert window.live_answer and checkbox.isChecked()
    assert preview(window) == "= 5"


def test_a_new_result_settles_into_place(window):
    type_text(window, "2+3")
    assert not window.value_label.settling  # Typing doesn't animate.
    type_text(window, "=")
    assert window.value_label.settling
    QTest.qWait(ui.RESULT_SETTLE_MS + 150)
    assert not window.value_label.settling and value(window) == "5"


def test_result_appears_at_once_with_reduce_motion(window, monkeypatch):
    monkeypatch.setattr(widgets, "reduced_motion", lambda: True)
    type_text(window, "2+3=")
    assert not window.value_label.settling and value(window) == "5"


def test_compact_mode_hides_the_answer_and_keeps_its_size(window):
    type_text(window, "2+3")
    window.set_compact(True)
    QApplication.processEvents()
    assert window.preview_label.isHidden()
    assert window.height() == ui.COMPACT_SIZE.height()
    window.set_live_answer(False)
    window.set_live_answer(True)  # Turned on while compact: still hidden.
    assert window.preview_label.isHidden()
    window.set_compact(False)
    assert not window.preview_label.isHidden() and preview(window) == "= 5"
