"""Tests for history storage and the history panel: search, pins, day groups,
the right-click menu, undo, keyboard navigation, export and resizing."""

import csv
import io
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from calculator import history, ui  # noqa: E402
from calculator.engine import Calculator  # noqa: E402
from calculator.history import HistoryEntry, HistoryStore  # noqa: E402
from calculator.history_panel import (  # noqa: E402
    HISTORY_PANEL_WIDTH,
    MAX_PANEL_WIDTH,
    MIN_PANEL_WIDTH,
)

NOON = datetime(2026, 11, 14, 12, 0).timestamp()
DAY = 24 * 60 * 60
TODAY = date(2026, 11, 14)


# --- Storage -------------------------------------------------------------------


def test_new_entries_get_a_timestamp_and_are_saved_as_version_2(tmp_path):
    path = tmp_path / "history.json"
    store = HistoryStore(path)
    entry = store.add("1 + 1 =", "2", "2")
    assert entry.timestamp is not None and not entry.pinned
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 2
    assert data["entries"][0]["expression"] == "1 + 1 ="
    assert "pinned" not in data["entries"][0]
    assert HistoryStore(path).entries == [entry]


def test_version_1_files_still_load_and_are_backed_up_on_first_save(tmp_path):
    path = tmp_path / "history.json"
    old = [
        {"expression": "2 + 3 =", "result": "5", "value": "5"},
        {"expression": "4 × 5 =", "result": "20", "value": "20"},
    ]
    path.write_text(json.dumps(old), encoding="utf-8")
    store = HistoryStore(path)
    assert [entry.result for entry in store.entries] == ["5", "20"]
    assert all(entry.timestamp is None for entry in store.entries)
    backup = tmp_path / "history-v1-backup.json"
    assert not backup.exists()  # Reading alone changes nothing on disk.
    assert json.loads(path.read_text(encoding="utf-8")) == old

    store.add("1 + 1 =", "2", "2")
    assert json.loads(backup.read_text(encoding="utf-8")) == old
    reloaded = HistoryStore(path)
    assert [entry.result for entry in reloaded.entries] == ["2", "5", "20"]


@pytest.mark.parametrize(
    "content",
    [
        '{"version": 2}',
        '{"version": 2, "entries": "nope"}',
        '{"version": 99, "entries": [{"expression": 1}]}',
        "42",
    ],
)
def test_malformed_files_give_an_empty_history(tmp_path, content):
    path = tmp_path / "history.json"
    path.write_text(content, encoding="utf-8")
    assert HistoryStore(path).entries == []


def test_bad_fields_fall_back_to_defaults(tmp_path):
    path = tmp_path / "history.json"
    entry = {
        "expression": "1 + 1 =", "result": "2", "value": "2",
        "timestamp": "yesterday", "pinned": "yes", "kind": "mystery",
    }  # fmt: skip
    path.write_text(json.dumps({"version": 2, "entries": [entry]}), encoding="utf-8")
    loaded = HistoryStore(path).entries[0]
    assert loaded.timestamp is None and not loaded.pinned
    assert loaded.kind == history.KIND_CALCULATION


def test_pinned_entries_survive_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_ENTRIES", 3)
    store = HistoryStore(tmp_path / "history.json")
    keep = store.set_pinned(store.add("keep =", "1", "1"), True)
    for number in range(6):
        store.add(f"{number} =", str(number), str(number))
    assert keep in store.entries
    assert [entry.result for entry in store.entries if not entry.pinned] == ["5", "4", "3"]
    reloaded = HistoryStore(store.path)
    assert reloaded.entries == store.entries

    store.set_pinned(keep, False)  # Unpinned, it stays until room is needed.
    assert [entry.result for entry in store.entries] == ["5", "4", "3", "1"]
    store.add("6 =", "6", "6")
    assert [entry.result for entry in store.entries] == ["6", "5", "4"]


def test_remove_targets_the_exact_entry_among_duplicates(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    first = store.add("1 + 1 =", "2", "2", timestamp=NOON)
    second = store.add("1 + 1 =", "2", "2", timestamp=NOON)
    assert first == second and first is not second
    store.remove(first)
    assert len(store.entries) == 1 and store.entries[0] is second


@pytest.mark.parametrize(
    "query, found",
    [
        ("1250", True),
        ("1,250", True),
        ("1250*1.08", True),
        ("1250 × 1.08", True),
        ("1350", True),
        ("=1350", True),
        ("08=", True),
        ("999", False),
        ("", True),
        ("   ", True),
    ],
)
def test_search_ignores_separators_spaces_and_operator_spelling(query, found):
    entry = HistoryEntry("1,250 × 1.08 =", "1,350", "1350")
    assert history.matches(entry, query) is found


def test_search_matches_minus_and_function_names():
    entry = HistoryEntry("sin(30) − 2 =", "-1.5", "-1.5")
    assert history.matches(entry, "SIN(30)-2")
    assert history.matches(entry, "-1.5")


def test_day_labels():
    def entry(days_ago):
        return HistoryEntry("1 =", "1", "1", timestamp=NOON - days_ago * DAY)

    assert history.day_label(entry(0), TODAY) == "Today"
    assert history.day_label(entry(1), TODAY) == "Yesterday"
    assert history.day_label(entry(2), TODAY) == "Thursday 12 November"
    assert history.day_label(entry(400), TODAY) == "Friday 10 October 2025"
    assert history.day_label(HistoryEntry("1 =", "1", "1"), TODAY) == "Earlier"
    assert history.time_label(entry(0)) == "14 November 2026, 12:00"
    assert history.time_label(HistoryEntry("1 =", "1", "1")) == ""


def test_export_formats():
    entries = [
        HistoryEntry("1,250 × 1.08 =", "1,350", "1350", timestamp=NOON, pinned=True),
        HistoryEntry('2 "quoted", + 3 =', "5", "5"),
    ]
    assert history.to_csv(entries).splitlines() == [
        "Date,Time,Calculation,Result,Unit,Pinned",
        '2026-11-14,12:00:00,"1,250 × 1.08",1350,,yes',
        ',,"2 ""quoted"", + 3",5,,',
    ]
    assert history.to_text(entries) == (
        '2026-11-14 12:00  1,250 × 1.08 = 1,350\n2 "quoted", + 3 = 5\n'
    )
    assert history.to_text([]) == ""


# --- Putting a calculation back ------------------------------------------------


@pytest.mark.parametrize(
    "text, expression, display, result",
    [
        ("12 + 3 =", "12 + 3", "3", "15"),
        ("1,250 × 1.08 =", "1,250 × 1.08", "1.08", "1,350"),
        ("sin(30) + 2³ =", "sin(30) + 2³", "3", "8.5"),
        ("8 ʸ√ 3 =", "8 ʸ√ 3", "3", "2"),
        ("(10³) =", "(10³)", "1,000", "1,000"),
        ("2 × π =", "2 × π", "3.141592653589793", "6.283185307179586"),
        ("200 + 10% =", "200 + 10%", "0.1", "220"),
        ("1 ÷ 0 =", "1 ÷ 0", "0", "Can't divide by zero"),
    ],
)
def test_load_expression_puts_it_back_ready_to_edit(text, expression, display, result):
    calculator = Calculator()
    assert calculator.load_expression(text)
    assert calculator.expression == expression
    assert calculator.display == display
    calculator.press("=")
    assert calculator.display == result


def test_loaded_expression_can_be_edited():
    calculator = Calculator()
    calculator.load_expression("12 + 3 =")
    calculator.press("backspace")
    calculator.press("5")
    calculator.press("=")
    assert calculator.expression == "12 + 5 ="
    assert calculator.display == "17"


def test_load_expression_rejects_nonsense_and_changes_nothing():
    calculator = Calculator()
    calculator.press("7")
    assert not calculator.load_expression("5 mi = 8.04672 km")
    assert not calculator.load_expression("")
    assert calculator.display == "7"


# --- The panel ------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_window(folder):
    settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
    window = ui.MainWindow(settings, HistoryStore(folder / "history.json"))
    window.history_panel.today = lambda: TODAY
    window.show()
    QApplication.processEvents()
    return window


@pytest.fixture
def window(app, tmp_path):
    window = make_window(tmp_path)
    yield window
    window.close()


@pytest.fixture
def filled(window):
    """A window whose history spans several days, with the panel open."""
    store = window.history
    store.add("9 − 20 =", "-11", "-11", timestamp=NOON - 40 * DAY)
    store.add("4 × 5 =", "20", "20", timestamp=NOON - 2 * DAY)
    store.add("1,250 × 1.08 =", "1,350", "1350", timestamp=NOON - DAY)
    store.add("12 + 3 =", "15", "15", timestamp=NOON - 60)
    store.add("sin(30) =", "0.5", "0.5", timestamp=NOON)
    window._set_history_open(True)
    window.history_panel.refresh()
    QApplication.processEvents()
    return window


def results(panel):
    return [entry.result for entry in panel.shown_entries()]


def entry_with(window, result):
    return next(entry for entry in window.history.entries if entry.result == result)


def run(panel, entry, action_text):
    menu = panel.menu_for(entry)
    action = next(action for action in menu.actions() if action.text() == action_text)
    assert action.isEnabled(), action_text
    action.trigger()


def test_entries_are_grouped_by_day(filled):
    panel = filled.history_panel
    assert panel.headings() == [
        "Today",
        "Yesterday",
        "Thursday 12 November",
        "Monday 5 October",
    ]
    assert results(panel) == ["0.5", "15", "1,350", "20", "-11"]


def test_tooltip_shows_the_exact_time(filled):
    panel = filled.history_panel
    item = panel.item_for(entry_with(filled, "0.5"))
    assert "14 November 2026, 12:00" in item.toolTip()


def test_search_filters_as_you_type(filled):
    panel = filled.history_panel
    QTest.keyClicks(panel.search, "1250")
    assert results(panel) == ["1,350"]
    assert panel.headings() == ["Yesterday"]
    panel.search.clear()
    QTest.keyClicks(panel.search, "zzz")
    assert results(panel) == []
    assert not panel.list.isVisible()
    assert "No matches" in panel._empty.text()
    panel.search.clear()
    assert len(results(panel)) == 5


def test_menu_has_every_action(filled):
    panel = filled.history_panel
    texts = [action.text() for action in panel.menu_for(entry_with(filled, "15")).actions()]
    assert [text for text in texts if text] == [
        "Use Result",
        "Use Calculation",
        "Copy Result",
        "Copy Calculation",
        "Pin",
        "Delete",
    ]


def test_menu_use_result_and_use_calculation(filled):
    panel = filled.history_panel
    run(panel, entry_with(filled, "1,350"), "Use Result")
    assert filled.value_label.text() == "1,350"
    run(panel, entry_with(filled, "15"), "Use Calculation")
    assert filled.expression_label.text() == "12 + 3"
    QTest.keyClick(filled, Qt.Key.Key_Backspace)
    QTest.keyClicks(filled, "5=")
    assert filled.value_label.text() == "17"


def test_menu_copy(filled):
    panel = filled.history_panel
    run(panel, entry_with(filled, "1,350"), "Copy Result")
    assert QGuiApplication.clipboard().text() == "1350"
    assert filled.expression_label.text() == "Copied"
    run(panel, entry_with(filled, "1,350"), "Copy Calculation")
    assert QGuiApplication.clipboard().text() == "1,250 × 1.08 = 1,350"


def test_pinning_moves_an_entry_to_the_top_and_survives_restart(app, tmp_path):
    first = make_window(tmp_path)
    first.history_panel.today = date.today  # These entries are made right now.
    for keys in ("1+1=", "2+2=", "3+3="):
        QTest.keyClicks(first, keys)
    panel = first.history_panel
    run(panel, entry_with(first, "2"), "Pin")
    assert panel.headings() == ["Pinned", "Today"]
    assert results(panel) == ["2", "6", "4"]
    assert entry_with(first, "2").pinned
    menu_texts = [a.text() for a in panel.menu_for(entry_with(first, "2")).actions()]
    assert "Unpin" in menu_texts and "Pin" not in menu_texts
    first.close()

    second = make_window(tmp_path)
    try:
        second.history_panel.today = date.today
        second.history_panel.refresh()
        assert second.history_panel.headings() == ["Pinned", "Today"]
        run(second.history_panel, entry_with(second, "2"), "Unpin")
        assert second.history_panel.headings() == ["Today"]
        assert results(second.history_panel) == ["6", "4", "2"]
    finally:
        second.close()


def test_delete_one_entry_then_undo(filled):
    panel = filled.history_panel
    run(panel, entry_with(filled, "15"), "Delete")
    assert results(panel) == ["0.5", "1,350", "20", "-11"]
    assert panel.undo_bar.isVisible() and not panel.clear_button.isVisible()
    QTest.mouseClick(panel.undo_button, Qt.MouseButton.LeftButton)
    assert results(panel) == ["0.5", "15", "1,350", "20", "-11"]
    assert not panel.undo_bar.isVisible() and panel.clear_button.isVisible()
    assert len(HistoryStore(filled.history.path).entries) == 5


def test_clear_then_undo_with_the_bar_and_with_cmd_z(filled):
    panel = filled.history_panel
    QTest.mouseClick(panel.clear_button, Qt.MouseButton.LeftButton)
    assert filled.history.entries == []
    assert panel.undo_bar.isVisible()
    QTest.mouseClick(panel.undo_button, Qt.MouseButton.LeftButton)
    assert len(filled.history.entries) == 5

    filled._clear_history()
    assert filled.history.entries == []
    filled.undo_action.trigger()  # Cmd+Z.
    assert len(filled.history.entries) == 5
    assert results(panel) == ["0.5", "15", "1,350", "20", "-11"]


def test_undo_bar_goes_away_but_cmd_z_still_works_until_something_new(filled):
    panel = filled.history_panel
    filled._clear_history()
    panel._hide_undo_bar()  # As the timer does after a few seconds.
    assert panel.clear_button.isVisible() and panel.can_undo
    QTest.keyClicks(filled, "1+1=")  # A new calculation: nothing left to undo.
    assert not panel.can_undo
    filled.undo_action.trigger()
    assert [entry.result for entry in filled.history.entries] == ["2"]


def test_clearing_asks_first_when_several_entries_are_pinned(filled):
    panel = filled.history_panel
    for result in ("15", "20", "-11"):
        panel.toggle_pin(entry_with(filled, result))
    asked = []
    panel.confirm_clear = lambda pinned: asked.append(pinned) or False
    assert not panel.clear_history()
    assert asked == [3] and len(filled.history.entries) == 5
    panel.confirm_clear = lambda pinned: True
    assert panel.clear_history()
    assert filled.history.entries == []


def test_clearing_does_not_ask_with_few_pins(filled):
    panel = filled.history_panel
    panel.toggle_pin(entry_with(filled, "15"))
    panel.confirm_clear = lambda pinned: pytest.fail("should not ask")
    assert panel.clear_history()


def test_clicking_a_row_uses_its_result(filled):
    panel = filled.history_panel
    item = panel.item_for(entry_with(filled, "20"))
    QTest.mouseClick(
        panel.list.viewport(),
        Qt.MouseButton.LeftButton,
        pos=panel.list.visualItemRect(item).center(),
    )
    assert filled.value_label.text() == "20"


def test_clicking_a_heading_does_nothing(filled):
    panel = filled.history_panel
    QTest.keyClicks(filled, "7")
    QTest.mouseClick(panel.list.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(40, 12))
    assert filled.value_label.text() == "7"


# --- Keyboard -------------------------------------------------------------------


def test_cmd_f_opens_the_panel_and_focuses_search(window):
    QTest.keyClicks(window, "1+1=")
    window._set_history_open(False)
    window.activateWindow()
    window.find_in_history()
    QApplication.processEvents()
    assert window.history_panel.isVisible()
    assert QApplication.focusWidget() is window.history_panel.search


def test_arrow_keys_enter_delete_and_escape(filled):
    panel = filled.history_panel
    filled.activateWindow()
    filled.find_in_history()
    QTest.keyClick(panel.search, Qt.Key.Key_Down)
    assert QApplication.focusWidget() is panel.list
    assert panel.selected_entry().result == "0.5"
    QTest.keyClick(panel.list, Qt.Key.Key_Down)
    assert panel.selected_entry().result == "15"  # Headings are skipped.
    QTest.keyClick(panel.list, Qt.Key.Key_Down)
    assert panel.selected_entry().result == "1,350"

    QTest.keyClick(panel.list, Qt.Key.Key_Delete)
    assert results(panel) == ["0.5", "15", "20", "-11"]
    assert panel.selected_entry().result == "20"

    QTest.keyClick(panel.list, Qt.Key.Key_Return)
    assert filled.value_label.text() == "20"
    assert QApplication.focusWidget() is filled
    assert panel.selected_entry() is None


def test_escape_returns_the_keyboard_to_the_keypad(filled):
    panel = filled.history_panel
    filled.activateWindow()
    filled.find_in_history()
    QTest.keyClicks(panel.search, "12")
    QTest.keyClick(panel.search, Qt.Key.Key_Escape)  # First clears the search.
    assert panel.search.text() == "" and QApplication.focusWidget() is panel.search
    QTest.keyClick(panel.search, Qt.Key.Key_Escape)
    assert QApplication.focusWidget() is filled

    filled.find_in_history()
    QTest.keyClick(panel.search, Qt.Key.Key_Down)
    QTest.keyClick(panel.list, Qt.Key.Key_Up)  # Up from the first row: search.
    assert QApplication.focusWidget() is panel.search
    QTest.keyClick(panel.search, Qt.Key.Key_Down)
    QTest.keyClick(panel.list, Qt.Key.Key_Escape)
    assert QApplication.focusWidget() is filled
    QTest.keyClicks(filled, "8")
    assert filled.value_label.text() == "8"


def test_using_the_keypad_takes_the_keyboard_back_from_search(filled):
    panel = filled.history_panel
    filled.activateWindow()
    filled.find_in_history()
    QTest.mouseClick(filled.buttons["7"], Qt.MouseButton.LeftButton)
    assert QApplication.focusWidget() is filled
    QTest.keyClicks(filled, "5")
    assert filled.value_label.text() == "75"
    assert panel.search.text() == ""


def test_copy_and_paste_shortcuts_act_on_the_search_box_when_it_has_focus(filled):
    panel = filled.history_panel
    filled.activateWindow()
    QGuiApplication.clipboard().setText("1250")
    filled.find_in_history()
    filled._paste_shortcut()
    assert panel.search.text() == "1250"
    assert filled.value_label.text() == "0"  # The calculator is untouched.
    panel.search.selectAll()
    QGuiApplication.clipboard().setText("")
    filled._copy_shortcut()
    assert QGuiApplication.clipboard().text() == "1250"


# --- Export ---------------------------------------------------------------------


def test_export_writes_csv_or_text_by_extension(filled, tmp_path):
    csv_path = tmp_path / "out.csv"
    assert filled.write_history_export(str(csv_path))
    assert csv_path.read_bytes().startswith(b"\xef\xbb\xbf")  # Excel reads UTF-8.
    lines = csv_path.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "Date,Time,Calculation,Result,Unit,Pinned"
    assert lines[1] == "2026-11-14,12:00:00,sin(30),0.5,,"
    assert len(lines) == 6
    text_path = tmp_path / "out.TXT"
    assert filled.write_history_export(str(text_path))
    assert text_path.read_text(encoding="utf-8").splitlines()[0] == (
        "2026-11-14 12:00  sin(30) = 0.5"
    )
    assert filled.expression_label.text() == "History exported"


def test_export_failure_is_reported_not_raised(filled, tmp_path):
    assert not filled.write_history_export(str(tmp_path / "missing" / "out.csv"))
    assert filled.expression_label.text() == "Couldn't save the file"


# --- Resizing -------------------------------------------------------------------


def test_dragging_the_edge_widens_the_window_not_the_keypad(filled):
    panel = filled.history_panel
    filled.move(600, 100)  # Leave room on the left for the window to grow into.
    QApplication.processEvents()
    keypad_width = filled.buttons["7"].width()
    window_width = filled.width()
    right_edge = filled.geometry().right()
    assert panel.width() == HISTORY_PANEL_WIDTH
    panel.grip._on_drag(0)
    panel.grip._on_drag(60)  # Dragged 60 px to the left.
    QApplication.processEvents()
    assert panel.width() == HISTORY_PANEL_WIDTH + 60
    assert filled.width() == window_width + 60
    assert filled.geometry().right() == right_edge
    assert filled.buttons["7"].width() == keypad_width

    panel.grip._on_drag(10_000)
    assert panel.width() == MAX_PANEL_WIDTH
    panel.grip._on_drag(-10_000)
    assert panel.width() == MIN_PANEL_WIDTH
    QApplication.processEvents()
    assert filled.buttons["7"].width() == keypad_width


def test_panel_width_is_remembered_and_used_when_toggling(app, tmp_path):
    first = make_window(tmp_path)
    first._set_history_open(True)
    first.history_panel.grip._on_drag(0)
    first.history_panel.grip._on_drag(40)
    QApplication.processEvents()
    first.close()

    second = make_window(tmp_path)
    try:
        assert second.history_panel.width() == HISTORY_PANEL_WIDTH + 40
        width = second.width()
        second._set_history_open(False)
        assert second.width() == width - (HISTORY_PANEL_WIDTH + 40)
        second._set_history_open(True)
        assert second.width() == width
    finally:
        second.close()


def test_history_draws_with_pins_selection_and_search(filled):
    panel = filled.history_panel
    panel.toggle_pin(entry_with(filled, "15"))
    panel.focus_list()
    for mode in ("light", "dark"):
        filled.set_theme_mode(mode)
        assert not filled.grab().isNull()


def test_history_rows_say_when_they_are_pinned(filled):
    panel = filled.history_panel
    panel.toggle_pin(entry_with(filled, "15"))
    item = panel.item_for(entry_with(filled, "15"))
    assert item.data(Qt.ItemDataRole.AccessibleTextRole) == "12 + 3 = 15, pinned"


def test_a_long_history_stays_fast(window):
    import time

    store = window.history
    for number in range(500):
        store.entries.append(
            HistoryEntry(f"{number} + 1 =", str(number + 1), str(number + 1),
                         timestamp=NOON - number * 3600)
        )  # fmt: skip
    start = time.perf_counter()
    window.history_panel.refresh()
    QTest.keyClicks(window, "2+2=")
    assert time.perf_counter() - start < 0.5
    assert len(window.history_panel.shown_entries()) == 500


# --- 1.1.1 fixes ----------------------------------------------------------------


def test_unpinning_an_old_entry_keeps_it(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    old = store.set_pinned(store.add("1 + 1 =", "2", "2"), True)
    for number in range(history.MAX_ENTRIES):
        store.add(f"{number} + 0 =", str(number), str(number))
    store.set_pinned(old, False)
    assert any(entry.expression == "1 + 1 =" for entry in store.entries)
    # It goes only when a new calculation needs the room.
    store.add("2 + 2 =", "4", "4")
    assert not any(entry.expression == "1 + 1 =" for entry in store.entries)


@pytest.mark.parametrize(
    "content",
    [
        '{"version": 2, "entries": [{"expression": "1 + 1 =", "result": "2"',
        '{"version": 3, "entries": [{"expression": "1 =", "result": "1", "value": "1"}]}',
        '{"version": "two", "entries": []}',
        '{"unexpected": true}',
        b"\xff\xfe not text",
    ],
)
def test_an_unreadable_file_is_kept_not_overwritten(tmp_path, content):
    path = tmp_path / "history.json"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    original = path.read_bytes()
    store = HistoryStore(path)
    assert store.entries == []
    store.add("2 + 2 =", "4", "4")
    kept = list(tmp_path.glob("history-unreadable-*.json"))
    assert len(kept) == 1 and kept[0].read_bytes() == original
    assert json.loads(path.read_text(encoding="utf-8"))["entries"][0]["result"] == "4"


def test_a_failed_v1_backup_does_not_stop_saving(tmp_path):
    path = tmp_path / "history.json"
    path.write_text('[{"expression": "1 =", "result": "1", "value": "1"}]', encoding="utf-8")
    store = HistoryStore(path)
    path.unlink()  # Moved away while the app was running.
    store.add("2 + 2 =", "4", "4")
    assert len(json.loads(path.read_text(encoding="utf-8"))["entries"]) == 2


def test_each_cmd_z_puts_back_one_more_delete(filled):
    panel = filled.history_panel
    QTest.keyClicks(filled, "99")
    run(panel, entry_with(filled, "15"), "Delete")
    run(panel, entry_with(filled, "20"), "Delete")
    filled.undo_action.trigger()
    assert results(panel) == ["0.5", "1,350", "20", "-11"]
    filled.undo_action.trigger()
    assert results(panel) == ["0.5", "15", "1,350", "20", "-11"]
    assert filled.value_label.text() == "99"  # Typing wasn't undone instead.


def test_pinning_after_a_delete_is_not_undone_with_it(filled):
    panel = filled.history_panel
    run(panel, entry_with(filled, "15"), "Delete")
    run(panel, entry_with(filled, "20"), "Pin")
    filled.undo_action.trigger()
    assert entry_with(filled, "20").pinned


def test_using_a_search_result_gives_the_keyboard_back(filled):
    panel = filled.history_panel
    filled.activateWindow()
    filled.find_in_history()
    QTest.keyClicks(panel.search, "15")
    panel.use_result.emit(entry_with(filled, "15"))
    assert QApplication.focusWidget() is filled
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_7)
    assert filled.value_label.text() == "7"
    assert panel.search.text() == "15"


def test_csv_cells_are_never_run_as_formulas():
    entries = [
        HistoryEntry("−40 °C =", "-40 °F", "-40", kind=history.KIND_CONVERSION),
        HistoryEntry("=HYPERLINK(1) =", "@x", "1"),
        HistoryEntry("9 − 20 =", "-11", "-11"),
    ]
    rows = history.to_csv(entries).splitlines()[1:]
    assert rows[0].endswith(",−40 °C,-40,°F,")  # A plain number, and its unit.
    assert rows[1].endswith(",'=HYPERLINK(1),'@x,,")
    assert rows[2].endswith(",9 − 20,-11,,")  # A negative number stays a number.


def test_csv_puts_a_conversions_unit_in_its_own_column():
    entries = [
        HistoryEntry("5 mi =", "8.04672 km", "8.04672", kind=history.KIND_CONVERSION),
        HistoryEntry("2 cups =", "1,000.5 fl oz", "1000.5", kind=history.KIND_CONVERSION),
        HistoryEntry("1,000 + 24 =", "1,024", "1024"),
    ]
    rows = list(csv.reader(io.StringIO(history.to_csv(entries))))
    assert rows[0][3:5] == ["Result", "Unit"]
    assert rows[1][3:5] == ["8.04672", "km"]
    assert rows[2][3:5] == ["1000.5", "fl oz"]
    assert rows[3][3:5] == ["1024", ""]


def test_headings_follow_the_date_after_midnight(filled):
    panel = filled.history_panel
    assert "Today" in panel.headings()
    panel.today = lambda: date.fromtimestamp(NOON) + timedelta(days=1)
    panel.refresh_if_new_day()
    assert "Today" not in panel.headings() and "Yesterday" in panel.headings()


def test_search_x_finds_times_and_return_uses_a_single_match(filled):
    panel = filled.history_panel
    filled.history.add("1,250 × 2 =", "2,500", "2500")
    panel.refresh()
    filled.activateWindow()
    filled.find_in_history()
    QTest.keyClicks(panel.search, "1250x2")
    assert results(panel) == ["2,500"]
    QTest.keyClick(panel.search, Qt.Key.Key_Return)
    assert filled.value_label.text() == "2,500"
    assert QApplication.focusWidget() is filled


def test_menus_grey_out_what_cannot_act_but_shortcuts_still_work(window):
    edit = next(a.menu() for a in window.menuBar().actions() if a.text() == "Edit")
    actions = {action.text(): action for action in edit.actions()}
    edit.aboutToShow.emit()
    assert not actions["Undo"].isEnabled() and not actions["Redo"].isEnabled()
    assert not actions["Clear History"].isEnabled()
    edit.aboutToHide.emit()
    assert actions["Undo"].isEnabled()  # So Cmd+Z keeps working.
    QTest.keyClicks(window, "5")
    edit.aboutToShow.emit()
    assert actions["Undo"].isEnabled() and not actions["Redo"].isEnabled()
    edit.aboutToHide.emit()


def test_copy_during_an_error_says_there_is_nothing_to_copy(window):
    QTest.keyClicks(window, "1/0=")
    window.copy_result()
    assert window.expression_label.text() == "Nothing to copy"


# --- Two copies of the app ------------------------------------------------------


def test_a_second_store_on_the_same_file_never_writes(tmp_path):
    path = tmp_path / "history.json"
    first = HistoryStore(path)
    first.add("1 + 1 =", "2", "2")
    second = HistoryStore(path)
    assert not first.locked_out and second.locked_out
    assert [entry.result for entry in second.entries] == ["2"]  # It can read.
    second.add("5 + 5 =", "10", "10")
    second.clear()
    first.add("2 + 2 =", "4", "4")
    on_disk = HistoryStore.__new__(HistoryStore)
    on_disk.path = path
    assert [entry.result for entry in on_disk._load()] == ["4", "2"]
    first.close()
    second.close()


def test_the_lock_is_freed_when_the_first_store_closes(tmp_path):
    path = tmp_path / "history.json"
    first = HistoryStore(path)
    assert (tmp_path / history.LOCK_FILE_NAME).exists()
    first.close()
    first.add("1 + 1 =", "2", "2")  # Closed: no longer saves.
    later = HistoryStore(path)
    assert not later.locked_out and later.entries == []
    later.add("3 + 3 =", "6", "6")
    later.close()
    assert [entry.result for entry in HistoryStore(path).entries] == ["6"]


def test_a_second_window_says_its_history_isnt_kept(window, tmp_path):
    assert window.history_panel.notice.isHidden()
    second = ui.MainWindow(
        QSettings(str(tmp_path / "other.ini"), QSettings.Format.IniFormat),
        HistoryStore(tmp_path / "history.json"),
    )
    assert second.history.locked_out
    notice = second.history_panel.notice
    assert not notice.isHidden()  # Shown whenever the panel is.
    assert "aren't kept" in notice.text()
    second.close()
    window.close()  # Quitting the first copy frees the history.
    assert not HistoryStore(tmp_path / "history.json").locked_out
