"""The Convert view: a category, two units, and the converted value.

The value being converted is whatever the calculator's display holds, so the
keypad, the keyboard and whole expressions such as ``12 × 3`` all work here.
This panel sits between the display and the keypad and shows the other side.
"""

from __future__ import annotations

from decimal import Context, Decimal, localcontext
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QFont, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import units
from .engine import format_number
from .theme import DARK_THEME, Theme, ui_font
from .units import Category, ConversionError, Unit
from .widgets import FitLabel

CONVERT_PANEL_HEIGHT = 150
RECENT_UNITS = 5  # Units listed first in the picker, per category.
RATE_DIGITS = 5  # Significant digits of the exchange rate on the note line.
_UNIT_ROLE = Qt.ItemDataRole.UserRole + 1


class UnitPicker(QFrame):
    """A pop-up list of units with a search box, opened below a button."""

    chosen = Signal(object)  # The Unit picked.

    def __init__(self, parent: QWidget):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("unitPicker")
        self._units: tuple[Unit, ...] = ()
        self._recent: list[Unit] = []
        self.search = QLineEdit()
        self.search.setObjectName("unitSearch")
        self.search.setPlaceholderText("Search units")
        self.search.setAccessibleName("Search units")
        self.search.setClearButtonEnabled(True)
        self.search.setFont(ui_font(13))
        self.search.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        self.list = QListWidget()
        self.list.setObjectName("unitList")
        self.list.setAccessibleName("Units")
        self.list.setFont(ui_font(13))
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemClicked.connect(self._choose)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.search)
        layout.addWidget(self.list)

    def open_for(
        self,
        all_units: tuple[Unit, ...],
        current: Unit,
        below: QWidget,
        recent: Optional[list[Unit]] = None,
    ) -> None:
        """Show the picker under ``below``, with ``current`` highlighted and
        the ``recent`` units listed first."""
        self.set_units(all_units, current, recent)
        self.resize(max(260, below.width()), 300)
        self.move(below.mapToGlobal(QPoint(0, below.height() + 4)))
        self.show()
        self.search.setFocus(Qt.FocusReason.PopupFocusReason)

    def set_units(
        self,
        all_units: tuple[Unit, ...],
        current: Optional[Unit],
        recent: Optional[list[Unit]] = None,
    ) -> None:
        self._units = all_units
        self._recent = [unit for unit in recent or [] if unit in all_units]
        self.search.clear()
        self._filter("")
        if current is not None:
            for row in range(self.list.count()):
                if self.list.item(row).data(_UNIT_ROLE) is current:
                    self.list.setCurrentRow(row)
                    break

    def shown_units(self) -> list[Unit]:
        """The units listed, in order, without the headings."""
        found = (self.list.item(row).data(_UNIT_ROLE) for row in range(self.list.count()))
        return [unit for unit in found if unit is not None]

    def headings(self) -> list[str]:
        return [
            self.list.item(row).text()
            for row in range(self.list.count())
            if self.list.item(row).data(_UNIT_ROLE) is None
        ]

    def _filter(self, text: str) -> None:
        self.list.clear()
        found = units.search(self._units, text)
        if self._recent and not text.strip():
            # The units used lately come first; all of them follow as usual.
            self._add_heading("Recent")
            for unit in self._recent:
                self._add_unit(unit)
            self._add_heading("All units")
        for unit in found:
            self._add_unit(unit)
        self._step(0, 1)

    def _add_unit(self, unit: Unit) -> None:
        item = QListWidgetItem(unit.label)
        item.setData(_UNIT_ROLE, unit)
        self.list.addItem(item)

    def _add_heading(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)  # Not selectable.
        item.setFont(ui_font(11, QFont.Weight.DemiBold))
        self.list.addItem(item)

    def _step(self, row: int, step: int) -> None:
        """Select the first unit at or after ``row`` going in ``step``'s
        direction, passing over headings. Stays put if there is none."""
        while 0 <= row < self.list.count():
            if self.list.item(row).data(_UNIT_ROLE) is not None:
                self.list.setCurrentRow(row)
                return
            row += step

    def _choose(self, item: Optional[QListWidgetItem]) -> None:
        unit = item.data(_UNIT_ROLE) if item is not None else None
        if unit is not None:  # A heading isn't a choice; the list stays open.
            self.hide()
            self.chosen.emit(unit)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                step = 1 if key == Qt.Key.Key_Down else -1
                self._step(self.list.currentRow() + step, step)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._choose(self.list.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(watched, event)


class ConvertPanel(QWidget):
    """Category and unit pickers, and the converted value."""

    selection_changed = Signal()  # The category or a unit changed.
    use_requested = Signal()  # "Use in Calculator" was pressed.
    copy_requested = Signal()  # "Copy" was pressed.
    refresh_requested = Signal()  # Refresh the currency rates.

    full_height = CONVERT_PANEL_HEIGHT

    def __init__(self):
        super().__init__()
        self.setFixedHeight(CONVERT_PANEL_HEIGHT)
        self._theme = DARK_THEME
        self.categories: list[Category] = list(units.CATEGORIES)
        self.category: Category = self.categories[0]
        self.source: Unit = self.category.unit(self.category.default_from)
        self.target: Unit = self.category.unit(self.category.default_to)
        # The last pair of units used in each category: {key: (from, to)}.
        self.pairs: dict[str, tuple[str, str]] = {}
        # Units picked lately in each category, newest first: {key: [unit keys]}.
        self.recent: dict[str, list[str]] = {}
        # Set by the window for currency: a short source to show after the
        # rate, and whether the rates may be out of date.
        self._note_short: Optional[str] = None
        self._note_warning = False
        # True while the units shown stand in for saved ones that are missing,
        # such as a currency without rates yet. They are then not saved.
        self.substituted = False
        self.value: Optional[Decimal] = None
        self.result: Optional[Decimal] = None
        # Set by the window, to show numbers in the chosen format. The second
        # argument fixes the decimal places, for units that have a convention.
        self.format_value: Callable[[Decimal, Optional[int]], str] = format_number
        self._note_override: Optional[str] = None
        # Categories that can't be converted right now, and why: currency
        # before any exchange rates have been downloaded.
        self.unavailable: dict[str, str] = {}

        self.category_button = self._button("convertCategory", "Category")
        self.category_button.clicked.connect(self.choose_category)
        self.copy_button = self._button("convertAction", "Copy converted value")
        self.copy_button.setText("Copy")
        self.copy_button.clicked.connect(self.copy_requested)
        self.use_button = self._button("convertAction", "Use in calculator")
        self.use_button.setText("Use in Calculator")
        self.use_button.clicked.connect(self.use_requested)

        self.source_button = self._button("convertUnit", "From unit")
        self.source_button.clicked.connect(lambda: self.choose_unit(source=True))
        self.target_button = self._button("convertUnit", "To unit")
        self.target_button.clicked.connect(lambda: self.choose_unit(source=False))
        for button in (self.source_button, self.target_button):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.swap_button = self._button("convertSwap", "Swap units")
        self.swap_button.setText("⇄")
        self.swap_button.setToolTip("Swap the two units")
        self.swap_button.setFixedWidth(40)
        self.swap_button.clicked.connect(self.swap)

        self.result_label = FitLabel(max_pixels=30, min_pixels=12, weight=QFont.Weight.Normal)
        self.result_label.setFixedHeight(40)
        self.note_label = QLabel()
        self.note_label.setObjectName("convertNote")
        self.note_label.setFont(ui_font(11))
        # Long text is cut off rather than widening the window; the tooltip
        # always holds all of it.
        self.note_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.refresh_button = self._button("convertLink", "Refresh currency rates")
        self.refresh_button.setText("Refresh")
        self.refresh_button.clicked.connect(self.refresh_requested)
        self.refresh_button.setVisible(False)

        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.category_button)
        top.addStretch(1)
        top.addWidget(self.copy_button)
        top.addWidget(self.use_button)
        pair = QHBoxLayout()
        pair.setSpacing(6)
        pair.addWidget(self.source_button, 1)
        pair.addWidget(self.swap_button)
        pair.addWidget(self.target_button, 1)
        note = QHBoxLayout()
        note.setSpacing(6)
        note.addWidget(self.note_label, 1)
        note.addWidget(self.refresh_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 4)
        layout.setSpacing(6)
        layout.addLayout(top)
        layout.addLayout(pair)
        layout.addWidget(self.result_label)
        layout.addLayout(note)

        self.picker = UnitPicker(self)
        self._picking_source = True
        self.picker.chosen.connect(self._unit_chosen)
        self._sync()

    @staticmethod
    def _button(object_name: str, accessible_name: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName(object_name)
        button.setAccessibleName(accessible_name)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFont(ui_font(13, QFont.Weight.Medium))
        button.setFixedHeight(30)
        return button

    def sizeHint(self) -> QSize:
        return QSize(340, CONVERT_PANEL_HEIGHT)

    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        self._update_note()
        self._update_result()

    # --- Choosing what to convert ---------------------------------------------

    def category_for(self, key: object) -> Optional[Category]:
        for candidate in self.categories:
            if candidate.key == key:
                return candidate
        return None

    def set_categories(self, categories: list[Category]) -> None:
        """Replace the list of categories, keeping the selection if it's still
        there. Used when currency rates arrive or change."""
        self.categories = list(categories)
        current = self.category_for(self.category.key) or self.categories[0]
        # Units shown only because the saved ones were missing must not
        # replace the saved ones: once the rates arrive, they may be there.
        self.set_category(current.key, notify=False, remember=not self.substituted)

    def set_category(
        self, key: object, notify: bool = True, remember: bool = True
    ) -> None:
        """Switch category, to the units last used in it.

        ``remember`` records the units of the category being left; it is off
        when restoring saved settings, which already hold the right ones.
        """
        chosen = self.category_for(key)
        if chosen is None:
            return
        if remember and not self.substituted:
            self.pairs[self.category.key] = (self.source.key, self.target.key)
        self.category = chosen
        source_key, target_key = self.pairs.get(
            chosen.key, (chosen.default_from, chosen.default_to)
        )
        source, target = chosen.unit(source_key), chosen.unit(target_key)
        self.substituted = source is None or target is None
        self.source = source or chosen.unit(chosen.default_from)
        self.target = target or chosen.unit(chosen.default_to)
        if self.source is self.target:
            # Never USD → USD because one saved currency is missing.
            other = chosen.default_to if self.source.key != chosen.default_to else chosen.default_from
            self.target = chosen.unit(other)
        self._sync()
        if notify:
            self.selection_changed.emit()

    def set_units(self, source_key: object, target_key: object) -> None:
        source, target = self.category.unit(source_key), self.category.unit(target_key)
        if source is not None and target is not None:
            self.source, self.target = source, target
            self.substituted = False  # Chosen now, so worth remembering.
            self._sync()
            self.selection_changed.emit()

    def swap(self) -> None:
        self.source, self.target = self.target, self.source
        self.substituted = False
        self._sync()
        self.selection_changed.emit()

    def category_menu(self) -> QMenu:
        """The menu of categories. The caller shows it."""
        menu = QMenu(self)
        group = QActionGroup(menu)
        for candidate in self.categories:
            action = QAction(candidate.name, menu)
            action.setCheckable(True)
            action.setChecked(candidate is self.category)
            action.triggered.connect(lambda _=False, key=candidate.key: self.set_category(key))
            group.addAction(action)
            menu.addAction(action)
        return menu

    def choose_category(self) -> None:
        button = self.category_button
        self.category_menu().exec(button.mapToGlobal(QPoint(0, button.height() + 4)))

    def choose_unit(self, source: bool) -> None:
        self._picking_source = source
        button = self.source_button if source else self.target_button
        current = self.source if source else self.target
        self.picker.open_for(self.category.units, current, button, self.recent_units())

    def recent_units(self) -> list[Unit]:
        """This category's recently picked units that still exist."""
        found = (self.category.unit(key) for key in self.recent.get(self.category.key, []))
        return [unit for unit in found if unit is not None]

    def _remember_unit(self, unit: Unit) -> None:
        keys = [key for key in self.recent.get(self.category.key, []) if key != unit.key]
        self.recent[self.category.key] = [unit.key, *keys][:RECENT_UNITS]

    def _unit_chosen(self, unit: Unit) -> None:
        self._remember_unit(unit)
        other = self.target if self._picking_source else self.source
        if unit is other:
            self.swap()  # Picking the other side's unit swaps the two.
            return
        if self._picking_source:
            self.source = unit
        else:
            self.target = unit
        self._sync()
        self.selection_changed.emit()

    # --- The value ---------------------------------------------------------------

    def set_value(self, value: Optional[Decimal]) -> None:
        """Set the value being converted; None while there isn't a usable one."""
        self.value = value
        self._update_result()

    def set_note(
        self,
        text: Optional[str],
        can_refresh: bool = False,
        short: Optional[str] = None,
        warning: bool = False,
    ) -> None:
        """Replace the category's note, for the currency rates' date and source.
        With ``short``, the note shows the rate in use followed by it, and the
        full text moves to the tooltip. ``warning`` shows it in the error colour."""
        self._note_override = text
        self._note_short = short
        self._note_warning = warning
        self.refresh_button.setVisible(can_refresh)
        self._update_note()

    def rate(self) -> Optional[Decimal]:
        """For currency: how many of the target one of the source buys,
        rounded for the note line. None for other categories."""
        if (
            self._note_short is None
            or self.category.key in self.unavailable
            or self.source is self.target
        ):
            return None
        with localcontext(Context(prec=60)):
            exact = self.source.factor / self.target.factor
        with localcontext(Context(prec=RATE_DIGITS)):
            return (+exact).normalize()

    def source_text(self) -> str:
        """The value being converted with its unit: ``5 mi``."""
        if self.value is None:
            return ""
        return f"{self.format_value(self.value, None)} {self.source.symbol}"

    def shown_result(self) -> Optional[Decimal]:
        """The converted value as rounded for display."""
        if self.result is None:
            return None
        if self.target.places is not None:
            return self.result  # Rounded by its fixed decimal places instead.
        return units.round_for_display(self.result)

    def result_text(self) -> str:
        """The converted value with its unit: ``8.04672 km``."""
        shown = self.shown_result()
        if shown is None:
            return ""
        return f"{self.format_value(shown, self.target.places)} {self.target.symbol}"

    def _sync(self) -> None:
        self.category_button.setText(f"{self.category.name}  ▾")
        self.category_button.setAccessibleName(f"Category, {self.category.name}")
        self.source_button.setText(f"{self.source.label}  ▾")
        self.source_button.setAccessibleName(f"From {self.source.name}")
        self.target_button.setText(f"{self.target.label}  ▾")
        self.target_button.setAccessibleName(f"To {self.target.name}")
        self._update_note()
        self._update_result()

    def _update_note(self) -> None:
        text = self._note_override if self._note_override is not None else self.category.note
        full = text
        rate = self.rate()
        if rate is not None:
            shown_rate = self.format_value(rate, None)
            text = (
                f"1 {self.source.symbol} = {shown_rate} {self.target.symbol}"
                f" · {self._note_short}"
            )
        self.note_label.setText(text)
        self.note_label.setToolTip(full)
        self.note_label.setAccessibleName(text if rate is None else f"{text}. {full}")
        self.note_label.setStyleSheet(
            f"color: {self._theme.error};" if self._note_warning else ""
        )

    def _update_result(self) -> None:
        self.result = None
        problem = self.unavailable.get(self.category.key, "")
        if self.value is not None and not problem:
            try:
                self.result = units.convert(
                    self.value, self.source, self.target, self.category
                )
            except ConversionError as error:
                problem = error.message
        text = f"= {self.result_text()}".replace("-", "−") if self.result is not None else problem
        self.result_label.set_text(text)
        self.result_label.set_color(
            self._theme.error if problem else self._theme.accent
        )
        self.result_label.setAccessibleName(
            f"Converted, {self.result_text()}" if self.result is not None else problem
        )
        enabled = self.result is not None
        self.copy_button.setEnabled(enabled)
        self.use_button.setEnabled(enabled)
