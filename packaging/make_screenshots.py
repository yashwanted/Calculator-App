#!/usr/bin/env python3
"""Take the README screenshots in docs/, using sample data.

Run from the project folder: ``.venv/bin/python packaging/make_screenshots.py``

The app's real windows are shown for a moment, without taking keyboard focus.
They use temporary settings and history, so nothing of yours appears in the
pictures and nothing of yours is changed. The network is never used.
"""

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QSettings, Qt  # noqa: E402

from calculator.history import HistoryStore  # noqa: E402
from calculator.selftest import _wait  # noqa: E402
from calculator.ui import (  # noqa: E402
    VIEW_CONVERT,
    VIEW_SCIENTIFIC,
    MainWindow,
    create_application,
)

DOCS = ROOT / "docs"
HOUR = 60 * 60
# Sample history: (expression, result, hours ago, pinned).
HISTORY = (
    ("9 − 20 =", "-11", 50, False),
    ("(18.5 + 6.5) × 4 =", "100", 49, False),
    ("0.1 + 0.2 =", "0.3", 26, False),
    ("2¹⁰ =", "1,024", 25, False),
    ("5 mi =", "8.04672 km", 3, False),
    ("1,250 × 1.08 =", "1,350", 2, True),
    ("sin(30) + 2³ =", "8.5", 1, False),
)


def make_window(app, parent: Path, theme: str) -> MainWindow:
    # A folder of its own, so each window starts from the same sample history.
    folder = Path(tempfile.mkdtemp(dir=parent))
    store = HistoryStore(folder / "history.json")
    now = time.time()
    for expression, result, hours_ago, pinned in HISTORY:
        kind = "conversion" if result.endswith("km") else "calculation"
        value = result.split()[0].replace(",", "")
        entry = store.add(
            expression, result, value, kind=kind, timestamp=now - hours_ago * HOUR
        )
        if pinned:
            store.set_pinned(entry, True)
    settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
    window = MainWindow(settings, store)
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    window.set_theme_mode(theme)
    window.show()
    _wait(app, 300)
    return window


def press(window: MainWindow, *keys: str) -> None:
    for key in keys:
        window.press(key)


def save(app, widget, name: str) -> None:
    _wait(app, 400)  # Let any animation and repaint finish.
    path = DOCS / name
    if not widget.grab().save(str(path)):
        raise SystemExit(f"Could not save {path}")
    print(f"Saved docs/{name}  {widget.width()} × {widget.height()}")


def main() -> None:
    app = create_application(["Calculator"])
    DOCS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)

        window = make_window(app, folder, "light")
        window._set_history_open(True)
        press(window, *"1250*1.08=")
        window.history.remove(window.history.entries[0])  # Already in the sample.
        window.history_panel.refresh()
        save(app, window, "screenshot-light.png")
        window.show_settings()
        save(app, window._settings_window, "screenshot-settings.png")
        window._settings_window.close()
        window.close()

        window = make_window(app, folder, "dark")
        window._set_history_open(True)
        window.set_view_mode(VIEW_SCIENTIFIC, animate=False)
        press(window, "3", "0", "sin", "+", "2", "^", "3", "=")
        window.history.remove(window.history.entries[0])
        window.history_panel.refresh()
        save(app, window, "screenshot-dark.png")
        window.close()

        window = make_window(app, folder, "light")
        window._set_history_open(False)
        window.set_view_mode(VIEW_CONVERT, animate=False)
        window.convert_panel.set_category("length")
        window.convert_panel.set_units("mi", "km")
        press(window, "AC", "5")
        save(app, window, "screenshot-convert.png")
        window.close()

        window = make_window(app, folder, "dark")
        window.set_view_mode(VIEW_CONVERT, animate=False)
        window.convert_panel.set_category("temperature")
        window.convert_panel.set_units("c", "f")
        press(window, "AC", *"36.6")
        save(app, window, "screenshot-convert-dark.png")
        window.close()


if __name__ == "__main__":
    main()
