"""Persistent calculation history, stored as JSON in the user's app data folder.

Storage problems are never fatal: a missing or unreadable file means an empty
history, and a failed save leaves the in-memory history working normally.

File format. Version 2 is an object::

    {"version": 2, "entries": [{"expression": ..., "result": ..., "value": ...,
                                "timestamp": ..., "pinned": ..., "kind": ...}]}

Version 1 (Calculator 1.0) was a bare list of entries holding only the first
three fields. It still loads; the first save rewrites it as version 2, after
keeping a copy as ``history-v1-backup.json``.
"""

from __future__ import annotations

import csv
import fcntl
import io
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import IO, Iterable, Optional

APP_FOLDER_NAME = "Calculator"
FORMAT_VERSION = 2
# Held by the copy of the app that saves the history; see HistoryStore.
LOCK_FILE_NAME = "history.lock"
# Unpinned entries kept. Pinned entries are never dropped to make room.
MAX_ENTRIES = 500

KIND_CALCULATION = "calculation"
KIND_CONVERSION = "conversion"


def app_data_folder() -> Path:
    """The per-user folder for this app's data files."""
    home = Path.home()
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
    return base / APP_FOLDER_NAME


def default_history_path() -> Path:
    """Return the per-user history file path for this platform."""
    return app_data_folder() / "history.json"


@dataclass(frozen=True)
class HistoryEntry:
    expression: str  # As displayed, e.g. "2 + 3 × 4 =".
    result: str  # As displayed, e.g. "1,234.5".
    value: str  # Full-precision value that gets loaded back on click.
    timestamp: Optional[float] = None  # Seconds since 1970; None if from 1.0.
    pinned: bool = False
    kind: str = KIND_CALCULATION

    @property
    def when(self) -> Optional[datetime]:
        """The local date and time of the calculation, if it was recorded."""
        if self.timestamp is None:
            return None
        try:
            return datetime.fromtimestamp(self.timestamp)
        except (OverflowError, OSError, ValueError):
            return None

    @property
    def calculation(self) -> str:
        """The expression without its trailing equals sign."""
        return self.expression.rstrip().removesuffix("=").rstrip()


class HistoryStore:
    """Past calculations, newest first."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path is not None else default_history_path()
        self._needs_backup = False
        self._keep_unreadable = False
        # Held while this store may write the file. Another copy of the app
        # that already holds it makes this one read-only (``locked_out``),
        # so the two can't overwrite each other's history.
        self._lock_file: Optional[IO[bytes]] = None
        self.locked_out = not self._take_lock()
        self.entries: list[HistoryEntry] = self._load()
        self._trim()

    def _take_lock(self) -> bool:
        """Lock ``history.lock`` beside the history. True if this store may
        save: it got the lock, or locking isn't possible here at all. The
        system drops the lock if the app quits or crashes."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lock_file = open(self.path.with_name(LOCK_FILE_NAME), "a+b")
        except OSError:
            return True  # Can't lock (a read-only folder, say): save as before.
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock_file.close()
            return False
        except OSError:
            lock_file.close()
            return True
        self._lock_file = lock_file
        return True

    def close(self) -> None:
        """Stop saving, and let another copy of the app save from now on."""
        if self._lock_file is not None:
            self._lock_file.close()  # Closing the file releases the lock.
            self._lock_file = None
            self.locked_out = True  # Never written to without the lock.

    # --- Changing the history -----------------------------------------------

    def add(
        self,
        expression: str,
        result: str,
        value: str,
        kind: str = KIND_CALCULATION,
        timestamp: Optional[float] = None,
    ) -> HistoryEntry:
        entry = HistoryEntry(
            expression,
            result,
            value,
            timestamp=time.time() if timestamp is None else timestamp,
            kind=kind,
        )
        self.entries.insert(0, entry)
        self._trim()
        self._save()
        return entry

    def remove(self, entry: HistoryEntry) -> None:
        index = self._index(entry)
        if index is not None:
            del self.entries[index]
            self._save()

    def set_pinned(self, entry: HistoryEntry, pinned: bool) -> HistoryEntry:
        """Pin or unpin an entry, returning the entry that replaces it."""
        index = self._index(entry)
        if index is None:
            return entry
        updated = replace(entry, pinned=pinned)
        self.entries[index] = updated
        # No trimming here: an old entry that is unpinned stays until new
        # calculations push it out, so unpinning never deletes anything.
        self._save()
        return updated

    def clear(self) -> None:
        self.entries.clear()
        self._save()

    def replace_all(self, entries: Iterable[HistoryEntry]) -> None:
        """Put back an earlier list of entries, to undo a clear or delete."""
        self.entries = list(entries)
        self._save()

    def _index(self, entry: HistoryEntry) -> Optional[int]:
        # By identity first: two identical calculations are different entries.
        for index, candidate in enumerate(self.entries):
            if candidate is entry:
                return index
        for index, candidate in enumerate(self.entries):
            if candidate == entry:
                return index
        return None

    def _trim(self) -> None:
        """Drop the oldest unpinned entries beyond the limit."""
        unpinned = 0
        kept = []
        for entry in self.entries:
            if not entry.pinned:
                unpinned += 1
                if unpinned > MAX_ENTRIES:
                    continue
            kept.append(entry)
        self.entries = kept

    # --- Loading and saving -------------------------------------------------

    def _load(self) -> list[HistoryEntry]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            self._keep_unreadable = True
            return []
        if isinstance(data, list):
            items = data  # Version 1.
            self._needs_backup = bool(data)
        elif (
            isinstance(data, dict)
            and isinstance(data.get("entries"), list)
            and _format_version(data) <= FORMAT_VERSION
        ):
            items = data["entries"]
        else:
            # Damaged, or written by a newer Calculator: keep it, don't replace it.
            self._keep_unreadable = True
            return []
        entries = []
        for item in items:
            entry = _entry_from_json(item)
            # Skip anything malformed rather than discarding the whole file.
            if entry is not None:
                entries.append(entry)
        return entries

    def _save(self) -> None:
        """Write atomically, so that a crash can't leave a half-written file."""
        if self.locked_out:
            return  # Another copy of the app owns the file.
        temporary_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        if self._keep_unreadable:
            # Move a file this version couldn't read out of the way, so that
            # saving never destroys it. If that fails, don't save at all.
            stamp = time.strftime("%Y%m%d-%H%M%S")
            try:
                if self.path.exists():
                    os.replace(self.path, self.path.with_name(f"history-unreadable-{stamp}.json"))
            except OSError:
                return
            self._keep_unreadable = False
        if self._needs_backup:
            # Calculator 1.0 can't read the new format, so keep its file. A
            # failed copy (the file was moved, say) mustn't stop saving.
            try:
                shutil.copyfile(self.path, self.path.with_name("history-v1-backup.json"))
            except OSError:
                pass
            self._needs_backup = False
        try:
            payload = json.dumps(
                {
                    "version": FORMAT_VERSION,
                    "entries": [_entry_to_json(entry) for entry in self.entries],
                },
                ensure_ascii=False,
                indent=2,
            )
            descriptor, temporary_path = tempfile.mkstemp(
                dir=self.path.parent, prefix=".history-", suffix=".tmp"
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())  # On disk before it replaces the old file.
            os.replace(temporary_path, self.path)
        except OSError:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass


def _format_version(data: dict) -> int:
    version = data.get("version", FORMAT_VERSION)
    if isinstance(version, bool) or not isinstance(version, int):
        return FORMAT_VERSION + 1  # Unknown: treat as newer, and keep the file.
    return version


def _entry_from_json(item: object) -> Optional[HistoryEntry]:
    if not isinstance(item, dict):
        return None
    required = ("expression", "result", "value")
    if not all(isinstance(item.get(field), str) for field in required):
        return None
    timestamp = item.get("timestamp")
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
        timestamp = None
    kind = item.get("kind")
    return HistoryEntry(
        item["expression"],
        item["result"],
        item["value"],
        timestamp=timestamp,
        pinned=item.get("pinned") is True,
        kind=kind if kind in (KIND_CALCULATION, KIND_CONVERSION) else KIND_CALCULATION,
    )


def _entry_to_json(entry: HistoryEntry) -> dict:
    data = asdict(entry)
    # Leave out defaults, to keep the file small and easy to read.
    if entry.timestamp is None:
        del data["timestamp"]
    if not entry.pinned:
        del data["pinned"]
    if entry.kind == KIND_CALCULATION:
        del data["kind"]
    return data


# --- Searching ----------------------------------------------------------------

_SEARCH_EQUIVALENTS = str.maketrans(
    {"×": "*", "x": "*", "÷": "/", "−": "-", "–": "-", ",": None, " ": None, " ": None}
)


def _searchable(text: str) -> str:
    """Lower-case, without spaces or thousands separators, and with typed
    operators standing for the displayed ones, so "1250*2" and "1250x2" (X is
    the multiply key) find "1,250 × 2"."""
    return text.lower().translate(_SEARCH_EQUIVALENTS)


def matches(entry: HistoryEntry, query: str) -> bool:
    """True if the search text appears in the entry's expression or result."""
    needle = _searchable(query)
    if not needle:
        return True
    return needle in _searchable(f"{entry.expression}{entry.result}")


# --- Grouping by day ----------------------------------------------------------


def day_label(entry: HistoryEntry, today: Optional[date] = None) -> str:
    """The heading an entry is listed under: Today, Yesterday or a date."""
    when = entry.when
    if when is None:
        return "Earlier"
    today = today or date.today()
    day = when.date()
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    label = f"{day:%A} {day.day} {day:%B}"
    return label if day.year == today.year else f"{label} {day.year}"


def time_label(entry: HistoryEntry) -> str:
    """The exact date and time, for a tooltip; empty if it wasn't recorded."""
    when = entry.when
    if when is None:
        return ""
    return f"{when.day} {when:%B %Y}, {when:%H:%M}"


# --- Exporting ----------------------------------------------------------------


def to_csv(entries: Iterable[HistoryEntry]) -> str:
    """The history as CSV text, newest first, for a spreadsheet. Results are
    plain numbers, with a conversion's unit in a column of its own, so the
    spreadsheet can add them up."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["Date", "Time", "Calculation", "Result", "Unit", "Pinned"])
    for entry in entries:
        when = entry.when
        result, unit = _result_and_unit(entry)
        writer.writerow(
            [
                f"{when:%Y-%m-%d}" if when else "",
                f"{when:%H:%M:%S}" if when else "",
                _spreadsheet_text(entry.calculation),
                _spreadsheet_text(result),
                _spreadsheet_text(unit),
                "yes" if entry.pinned else "",
            ]
        )
    return output.getvalue()


def _result_and_unit(entry: HistoryEntry) -> tuple[str, str]:
    """The result as a plain number, and its unit for a conversion: "−40 °F"
    becomes ("-40", "°F"). Digit grouping is left out."""
    result = entry.result
    unit = ""
    if entry.kind == KIND_CONVERSION:
        result, _, unit = result.partition(" ")
    return result.replace(",", "").replace("−", "-"), unit


_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _spreadsheet_text(text: str) -> str:
    """Text a spreadsheet won't run as a formula. A cell starting with =, +,
    - or @ is one, unless it is just a number such as -11, which stays a
    number; otherwise an apostrophe in front keeps it as text."""
    if not text.startswith(_FORMULA_STARTS):
        return text
    try:
        float(text)
    except ValueError:
        return "'" + text
    return text


def to_text(entries: Iterable[HistoryEntry]) -> str:
    """The history as plain text, one calculation per line, newest first."""
    lines = []
    for entry in entries:
        when = entry.when
        stamp = f"{when:%Y-%m-%d %H:%M}  " if when else ""
        equals = "" if entry.expression.rstrip().endswith("=") else " ="
        lines.append(f"{stamp}{entry.expression}{equals} {entry.result}")
    return "\n".join(lines) + ("\n" if lines else "")
