"""The small notice shown under the toolbar when a newer version is out."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .theme import ui_font
from .updates import Release

BANNER_HEIGHT = 34


class UpdateBanner(QWidget):
    """"Calculator 1.2.0 is available", with Download, Skip and Not Now.

    It never interrupts: it sits in the window until one of them is chosen.
    """

    download_requested = Signal(object)  # The Release to open.
    skip_requested = Signal(object)  # The Release not to mention again.
    dismissed = Signal()  # Not now: ask again another day.

    full_height = BANNER_HEIGHT

    def __init__(self):
        super().__init__()
        self.setObjectName("updateBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(BANNER_HEIGHT)
        self.release: Optional[Release] = None

        self.label = QLabel()
        self.label.setObjectName("updateText")
        self.label.setFont(ui_font(12, QFont.Weight.Medium))
        self.download_button = self._button("Download", "updateAction")
        self.download_button.clicked.connect(
            lambda: self.download_requested.emit(self.release)
        )
        self.skip_button = self._button("Skip", "updateLink")
        self.skip_button.setToolTip("Don't mention this version again")
        self.skip_button.setAccessibleName("Skip this version")
        self.skip_button.clicked.connect(lambda: self.skip_requested.emit(self.release))
        self.close_button = self._button("Not Now", "updateLink")
        self.close_button.clicked.connect(self.dismissed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 6, 0)
        layout.setSpacing(4)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.skip_button)
        layout.addWidget(self.close_button)
        layout.addWidget(self.download_button)

    @staticmethod
    def _button(text: str, object_name: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.setFont(ui_font(12, QFont.Weight.DemiBold))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedHeight(24)
        return button

    def set_release(self, release: Release) -> None:
        self.release = release
        text = f"Version {release.version} is available"
        self.label.setText(text)
        self.label.setAccessibleName(f"Calculator {text}")
