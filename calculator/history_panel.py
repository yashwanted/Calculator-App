"""The history side panel: past calculations, searchable and grouped by day.

The panel owns everything that happens to the history itself: searching,
pinning, deleting, clearing and undoing. It tells the window only about what
needs the calculator, through its signals.
"""

from __future__ import annotations

from datetime import date
from typing import Callable, Optional

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from .history import (
    KIND_CALCULATION,
    HistoryEntry,
    HistoryStore,
    day_label,
    matches,
    time_label,
)
from .theme import DARK_THEME, Theme, ui_font

HISTORY_PANEL_WIDTH = 280
MIN_PANEL_WIDTH = 240
MAX_PANEL_WIDTH = 520
GRIP_WIDTH = 6
# How long the "Undo" bar stays after clearing or deleting.
LOCKED_OUT_NOTICE = (
    "Another Calculator window is saving the history, so calculations made "
    "here aren't kept."
)
UNDO_BAR_MS = 6000
# Deletes and clears that Cmd+Z can still take back, newest last.
MAX_UNDO_STEPS = 20
# Clearing asks first when it would also remove this many pinned entries.
CONFIRM_PINNED_COUNT = 3

_ENTRY_ROLE = Qt.ItemDataRole.UserRole + 1
_HEADER_ROLE = Qt.ItemDataRole.UserRole + 2


class _HistoryDelegate(QStyledItemDelegate):
    """Paints day headings, and rows with the expression above the result."""

    ROW_HEIGHT = 62
    HEADER_HEIGHT = 30

    def __init__(self, panel: "HistoryPanel"):
        super().__init__(panel)
        self.panel = panel
        self.theme = DARK_THEME

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        is_header = index.data(_HEADER_ROLE) is not None
        height = self.HEADER_HEIGHT if is_header else self.ROW_HEIGHT
        return QSize(option.rect.width(), height)

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex
    ) -> None:
        header = index.data(_HEADER_ROLE)
        if header is not None:
            self._paint_header(painter, option, header)
            return
        entry: HistoryEntry = index.data(_ENTRY_ROLE)
        if entry is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(8, 2, -8, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            background = self.theme.accent_soft if selected else self.theme.row_hover
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(rect, 10, 10)

        content = rect.adjusted(12, 7, -12, -7)
        if entry.pinned:
            # A small accent dot marks a pinned row.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.theme.accent))
            painter.drawEllipse(
                QRectF(content.left(), content.top() + 6, 6, 6)
            )
            content.setLeft(content.left() + 14)
        align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        top = QRectF(content.left(), content.top(), content.width(), 18)
        font = ui_font(12, tabular=True)
        painter.setFont(font)
        painter.setPen(QColor(self.theme.muted))
        painter.drawText(
            top,
            align,
            QFontMetricsF(font).elidedText(
                self.panel.format_expression(entry.expression),
                Qt.TextElideMode.ElideLeft,
                top.width(),
            ),
        )

        bottom = QRectF(content.left(), top.bottom() + 1, content.width(), 24)
        font = ui_font(18, QFont.Weight.Medium, tabular=True)
        painter.setFont(font)
        painter.setPen(QColor(self.theme.text))
        painter.drawText(
            bottom,
            align,
            QFontMetricsF(font).elidedText(
                self.panel.format_result(entry).replace("-", "−"),
                Qt.TextElideMode.ElideRight,
                bottom.width(),
            ),
        )
        painter.restore()

    def _paint_header(
        self, painter: QPainter, option: QStyleOptionViewItem, text: str
    ) -> None:
        painter.save()
        painter.setFont(ui_font(11, QFont.Weight.DemiBold))
        painter.setPen(QColor(self.theme.muted))
        rect = QRectF(option.rect).adjusted(20, 8, -20, 0)
        painter.drawText(
            rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text.upper(),
        )
        painter.restore()


class _Grip(QWidget):
    """The panel's left edge, which can be dragged to change its width."""

    def __init__(self, on_drag: Callable[[int], None], on_done: Callable[[], None]):
        super().__init__()
        self._on_drag = on_drag
        self._on_done = on_done
        self._start_x: Optional[int] = None
        self.setFixedWidth(GRIP_WIDTH)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setAccessibleName("Resize history panel")
        self.setToolTip("Drag to resize")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_x = event.globalPosition().toPoint().x()
            self._on_drag(0)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._start_x is not None:
            self._on_drag(self._start_x - event.globalPosition().toPoint().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._start_x is not None:
            self._start_x = None
            self._on_done()


class HistoryPanel(QFrame):
    """Side panel listing past calculations."""

    use_result = Signal(object)  # A HistoryEntry whose result should be used.
    use_calculation = Signal(object)  # One whose whole expression should be.
    message = Signal(str)  # Short feedback for the display, such as "Copied".
    focus_released = Signal()  # The keyboard should go back to the keypad.
    # The user is dragging the edge: the width the panel should now be.
    width_requested = Signal(int)
    width_settled = Signal()
    changed = Signal()  # The history itself was changed from the panel.
    undo_offered = Signal()  # A clear or delete happened that Undo can put back.

    def __init__(self, store: HistoryStore):
        super().__init__()
        self.store = store
        self._query = ""
        # Each delete or clear that can still be undone: the entries before it.
        self._undo_steps: list[list[HistoryEntry]] = []
        self._drag_start_width = HISTORY_PANEL_WIDTH
        self.today: Callable[[], date] = date.today  # Replaceable in tests.
        self._headings_day: Optional[date] = None  # The day the headings are for.
        # Set by the window, to show numbers in the chosen format.
        self.format_expression: Callable[[str], str] = lambda text: text
        self.format_result: Callable[[HistoryEntry], str] = lambda entry: entry.result
        self.copy_result_text: Callable[[HistoryEntry], str] = (
            lambda entry: entry.result.replace(",", "")
        )
        self.canonical_query: Callable[[str], str] = lambda text: text
        self.confirm_clear: Callable[[int], bool] = self._ask_to_clear
        self.setObjectName("historyPanel")
        self.setFixedWidth(HISTORY_PANEL_WIDTH)

        self._title = QLabel("History")
        self._title.setObjectName("historyTitle")
        self._title.setFont(ui_font(15, QFont.Weight.DemiBold))

        self.search = QLineEdit()
        self.search.setObjectName("historySearch")
        self.search.setPlaceholderText("Search")
        self.search.setAccessibleName("Search history")
        self.search.setClearButtonEnabled(True)
        self.search.setFont(ui_font(13))
        self.search.setFixedHeight(30)
        self.search.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        # Only takes the keyboard when clicked or asked to, never by Tab.
        self.search.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.search.textChanged.connect(self._set_query)
        self.search.installEventFilter(self)

        # Shown when another copy of Calculator is saving the history.
        self.notice = QLabel(LOCKED_OUT_NOTICE)
        self.notice.setObjectName("historyNotice")
        self.notice.setFont(ui_font(11))
        self.notice.setWordWrap(True)
        self.notice.setVisible(store.locked_out)
        self._empty = QLabel("No calculations yet")
        self._empty.setObjectName("historyEmpty")
        self._empty.setFont(ui_font(13))
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setWordWrap(True)

        self._delegate = _HistoryDelegate(self)
        self.list = QListWidget()
        self.list.setObjectName("historyList")
        self.list.setAccessibleName("Past calculations")
        self.list.setItemDelegate(self._delegate)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setMouseTracking(True)
        self.list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.itemClicked.connect(self._item_clicked)
        self.list.customContextMenuRequested.connect(self._show_menu)
        self.list.installEventFilter(self)

        self.clear_button = QPushButton("Clear history")
        self.clear_button.setObjectName("clearHistory")
        self.clear_button.setFont(ui_font(13, QFont.Weight.Medium))
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clear_button.setFixedHeight(34)
        self.clear_button.clicked.connect(lambda: self.clear_history())

        # Shown in place of the Clear button for a few seconds after a change.
        self.undo_bar = QWidget()
        self.undo_bar.setFixedHeight(34)
        self._undo_label = QLabel()
        self._undo_label.setObjectName("historyUndoLabel")
        self._undo_label.setFont(ui_font(13))
        self.undo_button = QPushButton("Undo")
        self.undo_button.setObjectName("historyUndo")
        self.undo_button.setFont(ui_font(13, QFont.Weight.DemiBold))
        self.undo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_button.clicked.connect(self.undo)
        undo_row = QHBoxLayout(self.undo_bar)
        undo_row.setContentsMargins(4, 0, 4, 0)
        undo_row.addWidget(self._undo_label, 1)
        undo_row.addWidget(self.undo_button)
        self.undo_bar.setVisible(False)
        self._undo_timer = QTimer(self)
        self._undo_timer.setSingleShot(True)
        self._undo_timer.timeout.connect(self._hide_undo_bar)

        content = QVBoxLayout()
        content.setContentsMargins(8 - GRIP_WIDTH, 16, 8, 14)
        content.setSpacing(8)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(12, 0, 12, 0)
        title_row.addWidget(self._title)
        content.addLayout(title_row)
        search_row = QHBoxLayout()
        search_row.setContentsMargins(8, 0, 8, 0)
        search_row.addWidget(self.search)
        content.addLayout(search_row)
        notice_row = QHBoxLayout()
        notice_row.setContentsMargins(12, 0, 12, 0)
        notice_row.addWidget(self.notice)
        content.addLayout(notice_row)
        content.addWidget(self.list, 1)
        content.addWidget(self._empty, 1)
        button_row = QHBoxLayout()
        button_row.setContentsMargins(8, 0, 8, 0)
        button_row.addWidget(self.clear_button)
        button_row.addWidget(self.undo_bar)
        content.addLayout(button_row)

        self.grip = _Grip(self._dragged, self.width_settled.emit)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.grip)
        layout.addLayout(content, 1)

        self.refresh()

    # --- Showing the history ------------------------------------------------

    def apply_theme(self, theme: Theme) -> None:
        self._delegate.theme = theme
        self.list.viewport().update()

    def refresh_if_new_day(self) -> None:
        """After midnight, "Today" means another day: redo the headings."""
        if self.today() != self._headings_day:
            self.refresh()

    def refresh(self) -> None:
        """Rebuild the list: pinned entries first, then the rest by day."""
        selected = self.selected_entry()
        self.list.clear()
        query = self.canonical_query(self._query)
        shown = [entry for entry in self.store.entries if matches(entry, query)]
        pinned = [entry for entry in shown if entry.pinned]
        if pinned:
            self._add_header("Pinned")
            for entry in pinned:
                self._add_entry(entry)
        today = self.today()
        self._headings_day = today
        heading = None
        for entry in shown:
            if entry.pinned:
                continue
            label = day_label(entry, today)
            if label != heading:
                heading = label
                self._add_header(label)
            self._add_entry(entry)

        has_shown = bool(shown)
        self.list.setVisible(has_shown)
        self._empty.setVisible(not has_shown)
        if self.store.entries:
            self._empty.setText(f"No matches for “{self._query.strip()}”")
        else:
            self._empty.setText("No calculations yet")
        self.clear_button.setEnabled(bool(self.store.entries))
        self.search.setEnabled(bool(self.store.entries) or bool(self._query))
        if selected is not None:
            self._select(selected)

    def _add_header(self, text: str) -> None:
        item = QListWidgetItem()
        item.setData(_HEADER_ROLE, text)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)  # Not clickable or selectable.
        self.list.addItem(item)

    def _add_entry(self, entry: HistoryEntry) -> None:
        item = QListWidgetItem()
        item.setData(_ENTRY_ROLE, entry)
        result = self.format_result(entry).replace("-", "−")
        spoken = f"{self.format_expression(entry.expression)} {result}"
        tooltip = [spoken]
        if time_label(entry):
            tooltip.append(time_label(entry))
        tooltip.append("Click to use this result. Right-click for more.")
        item.setToolTip("\n".join(tooltip))
        # Rows are drawn by the delegate, so VoiceOver needs the text given here.
        item.setData(
            Qt.ItemDataRole.AccessibleTextRole,
            f"{spoken}, pinned" if entry.pinned else spoken,
        )
        item.setData(
            Qt.ItemDataRole.AccessibleDescriptionRole, "Click to use this result"
        )
        self.list.addItem(item)

    def _entry_items(self) -> list[QListWidgetItem]:
        items = [self.list.item(row) for row in range(self.list.count())]
        return [item for item in items if item.data(_ENTRY_ROLE) is not None]

    def shown_entries(self) -> list[HistoryEntry]:
        """The entries listed, top to bottom, without the headings."""
        return [item.data(_ENTRY_ROLE) for item in self._entry_items()]

    def headings(self) -> list[str]:
        items = [self.list.item(row) for row in range(self.list.count())]
        return [
            item.data(_HEADER_ROLE)
            for item in items
            if item.data(_HEADER_ROLE) is not None
        ]

    def item_for(self, entry: HistoryEntry) -> Optional[QListWidgetItem]:
        for item in self._entry_items():
            if item.data(_ENTRY_ROLE) is entry:
                return item
        return None

    # --- Searching ----------------------------------------------------------

    def _set_query(self, text: str) -> None:
        self._query = text
        self.refresh()

    def focus_search(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    # --- Selection and the keyboard -----------------------------------------

    def selected_entry(self) -> Optional[HistoryEntry]:
        item = self.list.currentItem()
        if item is None or not item.isSelected():
            return None
        return item.data(_ENTRY_ROLE)

    def _select(self, entry: HistoryEntry) -> None:
        item = self.item_for(entry)
        if item is not None:
            self.list.setCurrentItem(item)
            self.list.scrollToItem(item)

    def focus_list(self) -> bool:
        """Move the keyboard into the list, selecting its first entry."""
        items = self._entry_items()
        if not items:
            return False
        self.list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.list.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if self.selected_entry() is None:
            self.list.setCurrentItem(items[0])
        return True

    def _release_focus(self) -> None:
        self.list.clearSelection()
        self.list.setCurrentItem(None)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.focus_released.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            if watched is self.search and self._search_key(event):
                return True
            if watched is self.list and self._list_key(event):
                return True
        elif event.type() == QEvent.Type.FocusOut and watched is self.list:
            self.list.clearSelection()
            self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return super().eventFilter(watched, event)

    def _search_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self.search.text():
                self.search.clear()
            else:
                self.focus_released.emit()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.search.text():
            shown = self.shown_entries()
            if len(shown) == 1:
                # Only one match: Enter uses it, as picking it would.
                self._release_focus()
                self.use_result.emit(shown[0])
                return True
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.focus_list()
            return True
        return False

    def _list_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        entry = self.selected_entry()
        if key == Qt.Key.Key_Escape:
            self._release_focus()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if entry is not None:
                self._release_focus()
                self.use_result.emit(entry)
            return True
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if entry is not None:
                self.delete_entry(entry)
            return True
        if key == Qt.Key.Key_Up:
            items = self._entry_items()
            if items and self.list.currentItem() is items[0]:
                self.list.clearSelection()
                self.focus_search()
                return True
        return False

    def _item_clicked(self, item: QListWidgetItem) -> None:
        entry = item.data(_ENTRY_ROLE)
        if entry is not None:
            self.list.clearSelection()
            self.use_result.emit(entry)

    # --- The right-click menu -----------------------------------------------

    def menu_for(self, entry: HistoryEntry) -> QMenu:
        """The context menu for an entry. The caller shows it."""
        menu = QMenu(self)

        def add(text: str, handler: Callable[[], None], enabled: bool = True) -> None:
            action = QAction(text, menu)
            action.setEnabled(enabled)
            action.triggered.connect(lambda: handler())
            menu.addAction(action)

        is_calculation = entry.kind == KIND_CALCULATION
        add("Use Result", lambda: self.use_result.emit(entry))
        add("Use Calculation", lambda: self.use_calculation.emit(entry), is_calculation)
        menu.addSeparator()
        add("Copy Result", lambda: self._copy(self.copy_result_text(entry)))
        add(
            "Copy Calculation",
            lambda: self._copy(
                f"{self.format_expression(entry.expression)} {self.format_result(entry)}"
            ),
        )
        menu.addSeparator()
        add("Unpin" if entry.pinned else "Pin", lambda: self.toggle_pin(entry))
        add("Delete", lambda: self.delete_entry(entry))
        return menu

    def _show_menu(self, position: QPoint) -> None:
        item = self.list.itemAt(position)
        entry = item.data(_ENTRY_ROLE) if item is not None else None
        if entry is not None:
            self.menu_for(entry).exec(self.list.viewport().mapToGlobal(position))

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.message.emit("Copied")

    # --- Changing the history -----------------------------------------------

    def toggle_pin(self, entry: HistoryEntry) -> HistoryEntry:
        updated = self.store.set_pinned(entry, not entry.pinned)
        # An earlier delete's undo would put back the old pin too.
        self.forget_undo()
        self.refresh()
        self.changed.emit()
        return updated

    def delete_entry(self, entry: HistoryEntry) -> None:
        before = list(self.store.entries)
        following = self._entry_after(entry)
        self.store.remove(entry)
        self.refresh()
        if following is not None and self.list.hasFocus():
            self._select(following)
        self._offer_undo(before, "Calculation deleted")
        self.changed.emit()

    def _entry_after(self, entry: HistoryEntry) -> Optional[HistoryEntry]:
        """The entry to select once ``entry`` is gone: the next, or else the previous."""
        shown = self.shown_entries()
        for index, candidate in enumerate(shown):
            if candidate is entry:
                rest = shown[index + 1 :] or shown[:index][-1:]
                return rest[0] if rest else None
        return None

    def clear_history(self, confirm: bool = True) -> bool:
        """Remove everything, offering Undo. Returns False if cancelled."""
        if not self.store.entries:
            return False
        pinned = sum(entry.pinned for entry in self.store.entries)
        if confirm and pinned >= CONFIRM_PINNED_COUNT and not self.confirm_clear(pinned):
            return False
        before = list(self.store.entries)
        self.store.clear()
        self.search.clear()
        self.refresh()
        self._offer_undo(before, "History cleared")
        self.changed.emit()
        return True

    def _ask_to_clear(self, pinned: int) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Clear History")
        box.setText("Clear all history?")
        box.setInformativeText(
            f"This also removes your {pinned} pinned calculations. "
            "You can undo it straight afterwards."
        )
        clear = box.addButton("Clear", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is clear

    # --- Undo ---------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_steps)

    def _offer_undo(self, before: list[HistoryEntry], text: str) -> None:
        self._undo_steps.append(before)
        del self._undo_steps[:-MAX_UNDO_STEPS]
        self._undo_label.setText(text)
        self.clear_button.setVisible(False)
        self.undo_bar.setVisible(True)
        self._undo_timer.start(UNDO_BAR_MS)
        self.undo_offered.emit()

    def _hide_undo_bar(self) -> None:
        self._undo_timer.stop()
        self.undo_bar.setVisible(False)
        self.clear_button.setVisible(True)

    def forget_undo(self) -> None:
        """Called once something newer has happened that Undo should act on."""
        self._undo_steps.clear()
        self._hide_undo_bar()

    def undo(self) -> bool:
        """Put back what the last clear or delete removed. Undoing again puts
        back the one before it."""
        if not self._undo_steps:
            return False
        self.store.replace_all(self._undo_steps.pop())
        self._hide_undo_bar()
        self.refresh()
        self.message.emit("History restored")
        self.changed.emit()
        return True

    # --- Resizing -----------------------------------------------------------

    def set_panel_width(self, width: int) -> int:
        """Set the panel's width, within its limits. Returns the width used."""
        width = max(MIN_PANEL_WIDTH, min(MAX_PANEL_WIDTH, int(width)))
        self.setFixedWidth(width)
        return width

    def _dragged(self, distance: int) -> None:
        if distance == 0:
            self._drag_start_width = self.width()
        self.width_requested.emit(self._drag_start_width + distance)
