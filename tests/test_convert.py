"""Tests for unit conversion: the units themselves and Convert mode."""

import itertools
import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QAccessible, QAction, QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from calculator import ui, units  # noqa: E402
from calculator.convert_panel import CONVERT_PANEL_HEIGHT  # noqa: E402
from calculator.engine import Calculator  # noqa: E402
from calculator.history import KIND_CONVERSION, HistoryStore  # noqa: E402


def convert(category, source, target, value):
    chosen = units.category(category)
    return units.convert(Decimal(value), chosen.unit(source), chosen.unit(target))


# --- Units ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "category, source, target, value, expected",
    [
        ("length", "mi", "km", "5", "8.04672"),
        ("length", "in", "cm", "1", "2.54"),
        ("length", "ft", "m", "1", "0.3048"),
        ("length", "km", "mi", "1.609344", "1"),
        ("length", "nmi", "km", "1", "1.852"),
        ("area", "acre", "m2", "1", "4046.8564224"),
        ("area", "mi2", "acre", "1", "640"),
        ("area", "ha", "m2", "1", "10000"),
        ("volume", "gal_us", "l", "1", "3.785411784"),
        ("volume", "gal_uk", "l", "1", "4.54609"),
        ("volume", "cup_us", "ml", "1", "236.5882365"),
        ("volume", "m3", "l", "1", "1000"),
        ("mass", "lb", "kg", "1", "0.45359237"),
        ("mass", "kg", "lb", "0.45359237", "1"),
        ("mass", "st", "lb", "1", "14"),
        ("mass", "oz", "g", "1", "28.349523125"),
        ("temperature", "c", "f", "100", "212"),
        ("temperature", "f", "c", "32", "0"),
        ("temperature", "c", "k", "0", "273.15"),
        ("temperature", "f", "c", "-40", "-40"),
        ("temperature", "k", "f", "0", "-459.67"),
        ("temperature", "c", "f", "36.6", "97.88"),
        ("speed", "kmh", "ms", "36", "10"),
        ("speed", "mph", "kmh", "60", "96.56064"),
        ("speed", "kn", "kmh", "1", "1.852"),
        ("time", "h", "min", "1.5", "90"),
        ("time", "wk", "d", "2", "14"),
        ("time", "yr", "d", "1", "365.25"),
        ("data", "gb", "mb", "1", "1000"),
        ("data", "gib", "mib", "1", "1024"),
        ("data", "gb", "gib", "1", "0.931322574615478515625"),
        ("data", "byte", "bit", "1", "8"),
        ("data", "mbit", "mb", "8", "1"),
        ("pressure", "atm", "pa", "1", "101325"),
        ("pressure", "atm", "torr", "1", "760"),
        ("pressure", "bar", "kpa", "1", "100"),
        ("energy", "kcal", "kj", "1", "4.184"),
        ("energy", "kwh", "j", "1", "3600000"),
        ("power", "kw", "w", "1", "1000"),
        ("power", "ps", "w", "1", "735.49875"),
        ("angle", "turn", "deg", "1", "360"),
        ("angle", "deg", "arcmin", "1", "60"),
        ("angle", "deg", "grad", "90", "100"),
        ("angle", "rad", "deg", "3.14159265358979323846264338327950288", "180"),
        ("fuel", "l100km", "kml", "5", "20"),
        ("fuel", "kml", "l100km", "20", "5"),
        ("fuel", "mpg_us", "mpg_us", "30", "30"),
    ],
)
def test_exact_conversions(category, source, target, value, expected):
    assert convert(category, source, target, value) == Decimal(expected)


def test_inexact_conversions_are_right_to_many_digits():
    assert str(convert("fuel", "mpg_us", "l100km", "30")).startswith("7.84048611111")
    assert str(convert("fuel", "l100km", "mpg_us", "8")).startswith("29.4018229166")
    assert str(convert("pressure", "bar", "psi", "1")).startswith("14.503773773")
    assert str(convert("power", "kw", "hp", "1")).startswith("1.3410220895")
    assert str(convert("angle", "deg", "rad", "180")).startswith(
        "3.14159265358979323846264338327950"
    )


def test_every_pair_of_units_converts_there_and_back():
    value = Decimal("12.5")
    for category in units.CATEGORIES:
        for source, target in itertools.permutations(category.units, 2):
            back = units.convert(units.convert(value, source, target), target, source)
            assert abs(back - value) < Decimal("1e-28"), (source.key, target.key)


def test_categories_are_well_formed():
    assert [category.key for category in units.CATEGORIES] == [
        "length", "area", "volume", "mass", "temperature", "speed", "time",
        "data", "pressure", "energy", "power", "angle", "fuel",
    ]  # fmt: skip
    for category in units.CATEGORIES:
        keys = [unit.key for unit in category.units]
        assert len(keys) == len(set(keys)), category.key
        assert category.unit(category.default_from) is not None
        assert category.unit(category.default_to) is not None
        for unit in category.units:
            # A comma or point in a symbol would be mangled by number formats.
            assert "," not in unit.symbol and "." not in unit.symbol, unit.key
            assert unit.factor > 0


def test_impossible_conversions_raise():
    with pytest.raises(units.ConversionError):
        convert("fuel", "l100km", "mpg_us", "0")
    with pytest.raises(units.ConversionError):
        convert("fuel", "mpg_us", "l100km", "0")
    with pytest.raises(units.ConversionError):
        convert("length", "km", "nm", "1e9995")


def test_round_for_display_keeps_ten_significant_digits():
    assert units.round_for_display(Decimal("3.280839895013123")) == Decimal("3.280839895")
    assert units.round_for_display(Decimal("8.04672")) == Decimal("8.04672")
    assert units.round_for_display(Decimal("0")) == 0


def test_unit_search():
    length = units.category("length").units

    def found(text, among=length):
        return [unit.key for unit in units.search(among, text)]

    assert found("mi")[0] == "mi"  # The exact symbol beats "millimetres".
    assert found("foot") == ["ft"]
    assert found("METER")[:1] == ["m"]
    assert found("naut") == ["nmi"]
    assert found("zzz") == []
    assert found("") == [unit.key for unit in length]
    assert found("uk", units.category("volume").units) == ["gal_uk", "pt_uk", "floz_uk"]


# --- The engine's live value ------------------------------------------------------


@pytest.mark.parametrize(
    "keys, expected",
    [
        ("5", "5"),
        ("12*3", "36"),
        ("12*", "12"),
        ("2*(3+4", "14"),
        ("2*(", "2"),
        ("12*3=", "36"),
        ("", "0"),
        ("1/0", None),
    ],
)
def test_live_value(keys, expected):
    calculator = Calculator()
    for key in keys:
        calculator.press(key)
    state = calculator.snapshot()
    value = calculator.live_value()
    assert value == (None if expected is None else Decimal(expected))
    assert calculator.snapshot() == state  # Looking changes nothing.


def test_live_value_is_none_during_an_error():
    calculator = Calculator()
    for key in "1/0=":
        calculator.press(key)
    assert calculator.live_value() is None


# --- Convert mode -----------------------------------------------------------------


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
def converting(window):
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    QApplication.processEvents()
    return window


def shown(window):
    return window.convert_panel.result_label.text()


def spoken(widget):
    return QAccessible.queryAccessibleInterface(widget).text(QAccessible.Text.Name)


def test_typing_converts_live_with_the_default_units(converting):
    panel = converting.convert_panel
    assert (panel.category.key, panel.source.key, panel.target.key) == ("length", "mi", "km")
    assert shown(converting) == "= 0 km"
    QTest.keyClicks(converting, "5")
    assert shown(converting) == "= 8.04672 km"
    QTest.keyClicks(converting, "0")
    assert shown(converting) == "= 80.4672 km"
    QTest.keyClick(converting, Qt.Key.Key_Backspace)
    assert shown(converting) == "= 8.04672 km"


def test_an_expression_can_be_the_value(converting):
    QTest.keyClicks(converting, "12*3")
    assert converting.expression_label.text() == "12 × 3"
    assert shown(converting) == "= 57.936384 km"
    QTest.keyClicks(converting, "+")
    assert shown(converting) == "= 57.936384 km"  # An unfinished tail is ignored.


def test_keypad_buttons_work_in_convert_mode(converting):
    for key in ("1", "0", "0"):
        QTest.mouseClick(converting.buttons[key], Qt.MouseButton.LeftButton)
    converting.convert_panel.set_category("temperature")
    assert shown(converting) == "= 212 °F"


def test_changing_category_and_units(converting):
    panel = converting.convert_panel
    QTest.keyClicks(converting, "100")
    actions = {action.text(): action for action in panel.category_menu().actions()}
    names = [category.name for category in units.CATEGORIES]
    assert list(actions) == [*names, "Currency"]
    assert actions["Length"].isChecked()
    actions["Temperature"].trigger()
    assert panel.category.key == "temperature" and shown(converting) == "= 212 °F"
    assert panel.category_button.text().startswith("Temperature")
    panel.set_units("c", "k")
    assert shown(converting) == "= 373.15 K"
    assert panel.target_button.text().startswith("Kelvin (K)")


def test_swap(converting):
    panel = converting.convert_panel
    QTest.keyClicks(converting, "8.04672")
    QTest.mouseClick(panel.swap_button, Qt.MouseButton.LeftButton)
    assert (panel.source.key, panel.target.key) == ("km", "mi")
    assert shown(converting) == "= 5 mi"


def test_unit_picker_searches_and_chooses(converting):
    panel = converting.convert_panel
    QTest.keyClicks(converting, "1")
    panel.choose_unit(source=False)
    picker = panel.picker
    assert picker.isVisible()
    assert [unit.key for unit in picker.shown_units()][:3] == ["m", "km", "cm"]
    QTest.keyClicks(picker.search, "feet")
    assert [unit.key for unit in picker.shown_units()] == ["ft"]
    QTest.keyClick(picker.search, Qt.Key.Key_Return)
    assert not picker.isVisible()
    assert panel.target.key == "ft" and shown(converting) == "= 5,280 ft"

    panel.choose_unit(source=True)
    QTest.keyClicks(picker.search, "m")
    QTest.keyClick(picker.search, Qt.Key.Key_Down)
    QTest.keyClick(picker.search, Qt.Key.Key_Up)
    QTest.keyClick(picker.search, Qt.Key.Key_Escape)
    assert not picker.isVisible() and panel.source.key == "mi"  # Escape cancels.


def pick(panel, source, key):
    panel.choose_unit(source=source)
    panel.picker.chosen.emit(panel.category.unit(key))


def test_recent_units_come_first_in_the_picker(converting):
    panel = converting.convert_panel
    panel.choose_unit(source=False)
    assert panel.picker.headings() == []  # Nothing picked yet.
    panel.picker.hide()
    pick(panel, False, "ft")
    pick(panel, True, "cm")
    panel.choose_unit(source=False)
    picker = panel.picker
    assert picker.headings() == ["Recent", "All units"]
    keys = [unit.key for unit in picker.shown_units()]
    assert keys[:2] == ["cm", "ft"]  # Newest first, from either side.
    assert keys[2:] == [unit.key for unit in panel.category.units]
    assert picker.list.currentItem().data(Qt.ItemDataRole.UserRole + 1).key == "ft"
    QTest.keyClicks(picker.search, "f")
    assert picker.headings() == []  # Searching lists plain matches.
    picker.hide()


def test_at_most_five_recent_units_per_category(converting):
    panel = converting.convert_panel
    for key in ("ft", "cm", "km", "in", "yd", "m"):
        pick(panel, False, key)
    assert panel.recent["length"] == ["m", "yd", "in", "km", "cm"]
    pick(panel, False, "km")  # Picking one again moves it to the front.
    assert panel.recent["length"] == ["km", "m", "yd", "in", "cm"]
    panel.set_category("mass")
    assert panel.recent_units() == []


def test_recent_units_skip_ones_that_no_longer_exist(converting):
    panel = converting.convert_panel
    panel.recent["length"] = ["gone", "ft"]
    assert [unit.key for unit in panel.recent_units()] == ["ft"]


def test_arrow_keys_pass_over_the_headings(converting):
    panel = converting.convert_panel
    pick(panel, False, "ft")
    panel.choose_unit(source=True)
    picker = panel.picker
    picker.list.setCurrentRow(1)  # The one recent unit, under its heading.
    QTest.keyClick(picker.search, Qt.Key.Key_Up)
    assert picker.list.currentRow() == 1  # No unit above it to move to.
    QTest.keyClick(picker.search, Qt.Key.Key_Down)
    assert picker.list.currentRow() == 3  # Over the "All units" heading.
    picker.hide()


def test_clicking_a_heading_chooses_nothing(converting):
    panel = converting.convert_panel
    pick(panel, False, "ft")
    panel.choose_unit(source=True)
    picker = panel.picker
    chosen = []
    picker.chosen.connect(chosen.append)
    heading = picker.list.item(0)
    assert heading.text() == "Recent"
    QTest.mouseClick(
        picker.list.viewport(),
        Qt.MouseButton.LeftButton,
        pos=picker.list.visualItemRect(heading).center(),
    )
    assert chosen == [] and picker.isVisible()
    picker.hide()


def test_recent_units_are_kept_between_launches(converting, tmp_path):
    pick(converting.convert_panel, False, "ft")
    converting.settings.sync()
    second = make_window(tmp_path)
    assert second.convert_panel.recent == {"length": ["ft"]}
    second.close()


def test_picking_the_other_sides_unit_swaps_them(converting):
    panel = converting.convert_panel
    panel.choose_unit(source=True)
    panel.picker.chosen.emit(panel.category.unit("km"))
    assert (panel.source.key, panel.target.key) == ("km", "mi")


def test_units_are_remembered_per_category_and_across_restarts(app, tmp_path):
    first = make_window(tmp_path)
    first.set_view_mode(ui.VIEW_CONVERT, animate=False)
    panel = first.convert_panel
    panel.set_units("ft", "m")
    panel.set_category("mass")
    panel.set_units("oz", "g")
    panel.set_category("length")
    assert (panel.source.key, panel.target.key) == ("ft", "m")
    panel.set_category("mass")
    first.close()

    second = make_window(tmp_path)
    try:
        panel = second.convert_panel
        assert second._view_mode == ui.VIEW_CONVERT and panel.isVisible()
        assert (panel.category.key, panel.source.key, panel.target.key) == ("mass", "oz", "g")
        panel.set_category("length")
        assert (panel.source.key, panel.target.key) == ("ft", "m")
    finally:
        second.close()


def test_equals_adds_the_conversion_to_history_once(converting):
    QTest.keyClicks(converting, "5=")
    entries = converting.history.entries
    assert [(e.expression, e.result, e.kind) for e in entries] == [
        ("5 mi =", "8.04672 km", KIND_CONVERSION)
    ]
    assert Decimal(entries[0].value) == Decimal("8.04672")
    QTest.keyClicks(converting, "=")
    assert len(converting.history.entries) == 1  # Same conversion: not repeated.
    converting.convert_panel.swap()
    QTest.keyClicks(converting, "=")
    assert converting.history.entries[0].expression == "5 km ="


def test_an_expression_is_recorded_as_its_conversion_not_as_a_sum(converting):
    QTest.keyClicks(converting, "12*3=")
    assert [e.expression for e in converting.history.entries] == ["36 mi ="]
    assert converting.history.entries[0].result == "57.936384 km"


def test_conversion_entries_can_be_used_but_not_edited(converting):
    QTest.keyClicks(converting, "5=")
    entry = converting.history.entries[0]
    menu = converting.history_panel.menu_for(entry)
    actions = {action.text(): action for action in menu.actions()}
    assert not actions["Use Calculation"].isEnabled()
    assert actions["Use Result"].isEnabled()
    QTest.keyClick(converting, Qt.Key.Key_A)
    actions["Use Result"].trigger()
    assert converting.value_label.text() == "8.04672"


def test_use_in_calculator_returns_to_the_last_calculator_mode(window):
    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    QTest.keyClicks(window, "12*3")
    QTest.mouseClick(window.convert_panel.use_button, Qt.MouseButton.LeftButton)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert window._view_mode == ui.VIEW_SCIENTIFIC
    assert window.value_label.text() == "57.936384"
    assert window.expression_label.text() == ""
    QTest.keyClicks(window, "*2=")
    assert window.value_label.text() == "115.872768"
    window.undo()
    window.undo()
    window.undo()
    window.undo()
    assert window.expression_label.text() == "12 × 3"  # Undo reaches back.


def test_copy_converted_value(converting):
    QTest.keyClicks(converting, "1250")
    converting.convert_panel.set_units("km", "m")
    QTest.mouseClick(converting.convert_panel.copy_button, Qt.MouseButton.LeftButton)
    assert QGuiApplication.clipboard().text() == "1250000"
    assert converting.expression_label.text() == "Copied"
    converting.copy_result()  # Cmd+C still copies the value being converted.
    assert QGuiApplication.clipboard().text() == "1250"


def test_values_that_cannot_convert_say_so(converting):
    panel = converting.convert_panel
    panel.set_category("fuel")
    assert panel.result_label.text() == "Can't convert this value"  # 0 mpg.
    assert not panel.use_button.isEnabled() and not panel.copy_button.isEnabled()
    QTest.keyClicks(converting, "=")
    assert converting.history.entries == []
    QTest.keyClicks(converting, "30")
    assert shown(converting) == "= 7.840486111 L/100 km"
    assert panel.use_button.isEnabled()
    QTest.keyClick(converting, Qt.Key.Key_A)
    QTest.keyClicks(converting, "1/0=")
    assert panel.result_label.text() == ""  # A calculator error: nothing to show.


def test_negative_values_and_the_number_format(converting):
    panel = converting.convert_panel
    panel.set_category("temperature")
    QTest.keyClicks(converting, "40")
    QTest.keyClick(converting, Qt.Key.Key_N)
    assert shown(converting) == "= −40 °F"
    QTest.keyClick(converting, Qt.Key.Key_A)
    panel.set_category("length")
    panel.set_units("km", "m")
    QTest.keyClicks(converting, "1234.5")
    converting.set_number_format("dot-comma")
    assert shown(converting) == "= 1.234.500 m"
    converting.set_decimal_places(2)
    assert shown(converting) == "= 1.234.500,00 m"
    QTest.keyClicks(converting, "=")
    assert converting.history.entries[0].result == "1,234,500 m"  # Stored canonically.


# --- Modes and layout -------------------------------------------------------------


def test_convert_mode_grows_the_window_without_squeezing_the_keypad(window):
    height, key_height = window.height(), window.buttons["7"].height()
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    QApplication.processEvents()
    assert window.convert_panel.isVisible()
    assert window.convert_panel.height() == CONVERT_PANEL_HEIGHT
    assert window.height() == height + CONVERT_PANEL_HEIGHT + 4
    assert abs(window.buttons["7"].height() - key_height) <= 1

    window.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    QApplication.processEvents()
    assert not window.convert_panel.isVisible() and window.scientific_panel.isVisible()
    assert abs(window.buttons["7"].height() - key_height) <= 1
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    window.set_view_mode(ui.VIEW_STANDARD, animate=False)
    QApplication.processEvents()
    assert window.height() == height
    assert not window.convert_panel.isVisible() and not window.scientific_panel.isVisible()


def test_animated_switches_between_all_modes_end_at_the_right_size(window):
    height, key_height = window.height(), window.buttons["7"].height()
    for mode in (ui.VIEW_CONVERT, ui.VIEW_SCIENTIFIC, ui.VIEW_CONVERT, ui.VIEW_STANDARD):
        window.set_view_mode(mode)
        # Checked every few milliseconds, so no step of the animation is missed.
        for _ in range((ui.MODE_ANIMATION_MS + 100) // 4):
            QTest.qWait(4)
            assert abs(window.buttons["7"].height() - key_height) <= 1, mode
        assert abs(window.buttons["7"].height() - key_height) <= 1, mode
    assert window.height() == height


def test_mode_shortcut_and_convert_menu(window):
    assert window.view_actions[ui.VIEW_CONVERT].shortcut().toString() == "Ctrl+3"
    actions = {action.text(): action for action in window.findChildren(QAction)}
    actions["Swap Units"].trigger()  # Switches to Convert mode first.
    assert window._view_mode == ui.VIEW_CONVERT
    assert window.convert_panel.source.key == "km"
    assert actions["Use in Calculator"].shortcut().toString() == "Ctrl+Return"
    QTest.keyClicks(window, "5")
    actions["Copy Converted Value"].trigger()
    assert QGuiApplication.clipboard().text() == "3.106855961"
    actions["Use in Calculator"].trigger()
    assert window._view_mode == ui.VIEW_STANDARD


def test_the_calculation_survives_switching_to_convert_and_back(window):
    QTest.keyClicks(window, "12+3")
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    assert shown(window) == "= 24.14016 km"
    window.set_view_mode(ui.VIEW_STANDARD, animate=False)
    QTest.keyClicks(window, "=")
    assert window.value_label.text() == "15"
    assert [e.expression for e in window.history.entries] == ["12 + 3 ="]


def test_compact_mode_hides_the_converter_and_calculates_normally(converting):
    converting.set_compact(True)
    QApplication.processEvents()
    assert not converting.convert_panel.isVisible()
    QTest.keyClicks(converting, "2+2=")
    assert [e.expression for e in converting.history.entries] == ["2 + 2 ="]
    converting.set_compact(False)
    QApplication.processEvents()
    assert converting.convert_panel.isVisible()


def test_convert_controls_have_spoken_names(converting):
    panel = converting.convert_panel
    QTest.keyClicks(converting, "5")
    assert spoken(panel.category_button) == "Category, Length"
    assert spoken(panel.source_button) == "From Miles"
    assert spoken(panel.target_button) == "To Kilometres"
    assert spoken(panel.swap_button) == "Swap units"
    assert spoken(panel.use_button) == "Use in calculator"
    assert spoken(panel.copy_button) == "Copy converted value"
    assert spoken(panel.result_label) == "Converted, 8.04672 km"
    assert spoken(panel.picker.search) == "Search units"


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_convert_mode_draws_in_both_themes(converting, mode):
    converting.set_theme_mode(mode)
    converting.convert_panel.set_category("data")
    assert converting.convert_panel.note_label.text().startswith("kB, MB and GB")
    assert not converting.grab().isNull()
    converting.convert_panel.choose_unit(source=True)
    assert not converting.convert_panel.picker.grab().isNull()
    converting.convert_panel.picker.hide()


def test_convert_menu_commands_leave_compact_mode(converting):
    converting.set_compact(True)
    actions = {action.text(): action for action in converting.findChildren(QAction)}
    actions["Swap Units"].trigger()
    assert not converting._compact
    assert converting.convert_panel.isVisible()
    assert converting.convert_panel.source.key == "km"


def test_zoomed_mode_switches_fit_the_window_afterwards(window):
    window.showNormal()
    QApplication.processEvents()
    height = window.height()
    window.showMaximized()
    QApplication.processEvents()
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    window.showNormal()
    # macOS puts back the size from before zooming; the test platform doesn't.
    window.resize(window.width(), height)
    QTest.qWait(20)
    assert window.height() == height + CONVERT_PANEL_HEIGHT + window._pane.spacing()


@pytest.mark.parametrize(
    "category, source, target, value, message",
    [
        ("temperature", "c", "k", "-500", "Below absolute zero"),
        ("temperature", "k", "c", "-1", "Below absolute zero"),
        ("fuel", "l100km", "mpg_us", "-5", "Can't convert this value"),
    ],
)
def test_impossible_values_say_so(converting, category, source, target, value, message):
    panel = converting.convert_panel
    panel.set_category(category)
    panel.set_units(source, target)
    panel.set_value(Decimal(value))
    assert shown(converting) == message


def test_absolute_zero_itself_converts(converting):
    panel = converting.convert_panel
    panel.set_category("temperature")
    panel.set_units("k", "c")
    panel.set_value(Decimal(0))
    assert shown(converting) == "= −273.15 °C"


def test_tiny_values_are_not_rounded_to_zero(converting):
    panel = converting.convert_panel
    panel.set_category("length")
    panel.set_units("nm", "mi")
    converting.set_decimal_places(2)
    QTest.keyClicks(converting, "1")
    assert shown(converting) != "= 0.00 mi"
    assert shown(converting).startswith("= 6.21")


def test_conversions_in_history_use_the_minus_sign(converting):
    panel = converting.convert_panel
    panel.set_category("temperature")
    panel.set_units("c", "f")
    converting.engine.paste("-40")
    QTest.keyClicks(converting, "=")
    entry = converting.history.entries[0]
    assert (entry.expression, entry.result) == ("−40 °C =", "−40 °F")


def test_unit_search_finds_micrometres_by_meter():
    found = [unit.key for unit in units.search(units.CATEGORIES[0].units, "meter")]
    assert "um" in found and "nm" in found
