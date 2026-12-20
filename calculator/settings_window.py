"""The Settings window (Cmd+,): appearance, number format and behaviour.

It holds no state of its own. Every control reads from the main window and
calls one of its setters, so a change takes effect, and is saved, at once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from .engine import DEGREES, RADIANS
from .numfmt import FORMATS
from .theme import MODE_LABELS, THEME_MODES

if TYPE_CHECKING:
    from .ui import MainWindow

MAX_DECIMAL_PLACES = 10
_ANGLE_LABELS = {DEGREES: "Degrees", RADIANS: "Radians"}


class SettingsWindow(QDialog):
    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self._window = window
        self.setWindowTitle("Settings")
        self.setModal(False)

        self.appearance = QComboBox()
        self.appearance.setAccessibleName("Appearance")
        for mode in THEME_MODES:
            self.appearance.addItem(MODE_LABELS[mode], mode)
        self.appearance.activated.connect(
            lambda: window.set_theme_mode(self.appearance.currentData())
        )

        self.number_format = QComboBox()
        self.number_format.setAccessibleName("Number format")
        for number_format in FORMATS:
            self.number_format.addItem(number_format.label, number_format.key)
        self.number_format.activated.connect(
            lambda: window.set_number_format(self.number_format.currentData())
        )

        self.decimal_places = QComboBox()
        self.decimal_places.setAccessibleName("Decimal places")
        self.decimal_places.addItem("Automatic", None)
        for places in range(MAX_DECIMAL_PLACES + 1):
            self.decimal_places.addItem(str(places), places)
        self.decimal_places.activated.connect(
            lambda: window.set_decimal_places(self.decimal_places.currentData())
        )

        self.angle_unit = QComboBox()
        self.angle_unit.setAccessibleName("Angle unit")
        for mode, label in _ANGLE_LABELS.items():
            self.angle_unit.addItem(label, mode)
        self.angle_unit.activated.connect(
            lambda: window.set_angle_mode(self.angle_unit.currentData())
        )

        self.live_answer = QCheckBox("Show the answer while typing")
        self.live_answer.clicked.connect(window.set_live_answer)
        self.always_on_top = QCheckBox("Keep Calculator above other windows")
        self.always_on_top.clicked.connect(window.set_always_on_top)
        self.check_updates = QCheckBox("Check for updates automatically")
        self.check_updates.clicked.connect(window.set_auto_updates)
        self.download_rates = QCheckBox("Download currency rates automatically")
        self.download_rates.clicked.connect(window.set_auto_rates)

        network_note = QLabel(
            "These two are the only times Calculator uses the internet. "
            "Nothing about you or your calculations is sent."
        )
        network_note.setWordWrap(True)
        network_note.setEnabled(False)  # Greyed, as secondary text.

        self.reset_button = QPushButton("Reset All Settings")
        self.reset_button.setAutoDefault(False)
        self.reset_button.clicked.connect(self._reset)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.addRow("Appearance:", self.appearance)
        form.addRow("Number format:", self.number_format)
        form.addRow("Decimal places:", self.decimal_places)
        form.addRow("Angle unit:", self.angle_unit)
        form.addRow("Display:", self.live_answer)
        form.addRow("Window:", self.always_on_top)
        form.addRow("Internet:", self.check_updates)
        form.addRow("", self.download_rates)
        form.addRow("", network_note)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)
        layout.addLayout(form)
        layout.addWidget(divider)
        layout.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.setFixedWidth(430)
        self.sync()

    def sync(self) -> None:
        """Show the main window's current settings."""
        window = self._window

        def choose(combo: QComboBox, value: object) -> None:
            index = combo.findData(value)
            combo.setCurrentIndex(index if index >= 0 else 0)

        choose(self.appearance, window.theme_mode)
        choose(self.number_format, window.number_format.key)
        choose(self.decimal_places, window.engine.decimal_places)
        choose(self.angle_unit, window.engine.angle_mode)
        self.live_answer.setChecked(window.live_answer)
        self.always_on_top.setChecked(window.always_on_top)
        self.check_updates.setChecked(window.auto_updates)
        self.download_rates.setChecked(window.auto_rates)

    def _reset(self) -> None:
        self._window.reset_settings()
        self.sync()
