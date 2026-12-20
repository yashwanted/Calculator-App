"""Everything that uses the internet: currency rates and the update check,
run off the window's thread.

A part of ``MainWindow``; see ``ui``."""

from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import (
    QObject,
    Qt,
    Signal,
)

from . import __version__
from . import rates, units, updates

logger = logging.getLogger(__name__)


# --- Background work --------------------------------------------------------


class _BackgroundTask(QObject):
    """Runs a function on another thread and hands back its result here.

    Used for the two network requests, so that a slow or missing connection
    can never freeze the window.
    """

    finished = Signal(object, object)  # (result, error); one of them is None.

    def __init__(self, parent: QObject, work, on_done):
        super().__init__(parent)
        self._work = work
        self._on_done = on_done
        # Queued, so that ``_deliver`` runs on the window's thread.
        self.finished.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            outcome = (self._work(), None)
        except Exception as error:  # Reported to the caller, never raised here.
            outcome = (None, error)
        try:
            self.finished.emit(*outcome)
        except RuntimeError:
            pass  # The window closed while this was running.

    def _deliver(self, result: object, error: object) -> None:
        self.deleteLater()
        self._on_done(result, error)


class OnlineMixin:
    """Currency rates and the update check. Mixed into ``ui.MainWindow``."""

    # --- Currency rates -----------------------------------------------------

    def _run_on_thread(self, work, on_done) -> None:
        _BackgroundTask(self, work, on_done).start()

    def _start_automatic_requests(self) -> None:
        self._refresh_rates_if_due()
        self._check_for_updates_if_due()

    def _check_for_updates_if_due(self) -> None:
        """Check if allowed, and not checked successfully in the last day."""
        last_check = self.settings.value("lastUpdateCheck", 0.0, type=float)
        due = not 0 <= time.time() - last_check < updates.CHECK_INTERVAL_SECONDS
        if self.online and self.auto_updates and due:
            self.check_for_updates()

    def _refresh_rates_if_due(self) -> None:
        """Download rates if allowed, and none were fetched in the last day."""
        if self.online and self.auto_rates and rates.needs_refresh(self.rates_store.rates):
            self.refresh_rates()

    def _apply_rates(self, refresh: bool = True) -> None:
        """Give the Convert view the Currency category for the current rates."""
        current = self.rates_store.rates
        panel = self.convert_panel
        if current is None:
            panel.unavailable[rates.CATEGORY_KEY] = "No exchange rates yet"
        else:
            panel.unavailable.pop(rates.CATEGORY_KEY, None)
        panel.set_categories([*units.CATEGORIES, rates.category(current)])
        if refresh:
            self._sync_currency_note()
            self._refresh()

    def _sync_currency_note(self) -> None:
        """Under a currency conversion, say where and when its rates are from."""
        panel = self.convert_panel
        if panel.category.key != rates.CATEGORY_KEY:
            panel.set_note(None)
        elif self._rates_busy:
            panel.set_note("Downloading exchange rates…")
        else:
            current = self.rates_store.rates
            panel.set_note(
                rates.describe(current),
                can_refresh=True,
                short=None if current is None else rates.short_description(current),
                warning=rates.is_stale(current),
            )

    def refresh_rates(self, manual: bool = False) -> None:
        """Download the latest rates in the background.

        Automatic downloads fail silently: the last rates keep working, with
        their date shown. A refresh the user asked for reports how it went.
        """
        if self._rates_busy:
            return
        self._rates_busy = True
        self._sync_currency_note()

        def done(result: object, error: object) -> None:
            self._rates_busy = False
            if error is None and isinstance(result, rates.Rates):
                self.rates_store.save(result)
                self._apply_rates()
                if manual:
                    self._show_feedback("Exchange rates updated")
            else:
                logger.info("Could not download exchange rates: %s", error)
                self._sync_currency_note()
                if manual:
                    self._show_feedback("Couldn't download rates")

        self.run_in_background(lambda: self.fetch_rates(), done)

    # --- Updates ------------------------------------------------------------

    def check_for_updates(self, manual: bool = False) -> None:
        """Ask GitHub for the latest version, in the background.

        The automatic check says nothing unless there is a newer version that
        hasn't been skipped. Help > Check for Updates always reports back.
        """
        if manual:
            self._show_feedback("Checking for updates…")
        if self._update_busy:
            # A check is already running: have it report back when it ends.
            self._manual_update_pending = self._manual_update_pending or manual
            return
        self._update_busy = True
        self._manual_update_pending = manual

        def done(result: object, error: object) -> None:
            self._update_busy = False
            manual = self._manual_update_pending
            self._manual_update_pending = False
            if error is None and isinstance(result, updates.Release):
                # Only a check that worked counts: a failed one is retried.
                self.settings.setValue("lastUpdateCheck", time.time())
            if error is not None or not isinstance(result, updates.Release):
                logger.info("Could not check for updates: %s", error)
                if manual:
                    self._show_feedback("Couldn't check for updates")
                return
            skipped = str(self.settings.value("skippedVersion", ""))
            if not updates.is_newer(result.version, __version__):
                if manual:
                    self._show_feedback("You have the latest version")
            elif manual or result.version != skipped:
                self._offer_update(result)

        self.run_in_background(lambda: self.fetch_release(), done)

    def _offer_update(self, release: updates.Release) -> None:
        self._pending_release = release
        self.update_banner.set_release(release)
        self.announce(f"Calculator version {release.version} is available")
        if not self._compact:
            self._slide_panel(self.update_banner, True, animate=True)

    def _hide_update_banner(self) -> None:
        self._pending_release = None
        self._slide_panel(self.update_banner, False, animate=True)

    def _download_update(self, release: updates.Release) -> None:
        self._open_url(release.url)
        self._hide_update_banner()

    def _skip_update(self, release: updates.Release) -> None:
        self.settings.setValue("skippedVersion", release.version)
        self._hide_update_banner()

    def set_auto_updates(self, on: bool) -> None:
        self.auto_updates = bool(on)
        self.settings.setValue("checkUpdates", self.auto_updates)
        self._check_for_updates_if_due()  # Straight away, as rates do.
        self._sync_settings_window()

    def set_auto_rates(self, on: bool) -> None:
        self.auto_rates = bool(on)
        self.settings.setValue("downloadRates", self.auto_rates)
        self._refresh_rates_if_due()
        self._sync_settings_window()
