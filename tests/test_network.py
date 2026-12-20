"""Tests for currency rates and the update notice.

Nothing here touches the network: downloads are replaced by fakes, and
background work runs straight away.
"""

import json
import os
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QAccessible, QAction  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from calculator import __version__, net, rates, ui, units, updates  # noqa: E402
from calculator.history import HistoryStore  # noqa: E402
from calculator.update_banner import BANNER_HEIGHT  # noqa: E402

DAY = 24 * 60 * 60
FRANKFURTER = {
    "amount": Decimal("1.0"),
    "base": "EUR",
    "date": "2026-11-13",
    "rates": {
        "USD": Decimal("1.25"),
        "GBP": Decimal("0.8"),
        "JPY": Decimal("160"),
        "INR": Decimal("100"),
    },
}


class _FakeDate(date):
    """A date whose today() is the day after FRANKFURTER's rates."""

    @classmethod
    def today(cls):
        return cls(2026, 11, 14)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    # The rates are called out of date after a few days, so without this the
    # window tests would start failing as the real calendar moves on.
    monkeypatch.setattr(rates, "date", _FakeDate)


def fake_rates(day="2026-11-13", fetched=None):
    data = dict(FRANKFURTER, date=day)
    return rates.parse(data, fetched=time.time() if fetched is None else fetched)


# --- Rates: parsing, caching, describing ------------------------------------------


def test_parse_accepts_the_real_format():
    parsed = fake_rates()
    assert parsed.base == "EUR" and parsed.day == date(2026, 11, 13)
    assert parsed.rates == {
        "EUR": Decimal(1), "USD": Decimal("1.25"), "GBP": Decimal("0.8"),
        "JPY": Decimal(160), "INR": Decimal(100),
    }  # fmt: skip


@pytest.mark.parametrize(
    "change",
    [
        {"base": "EURO"},
        {"base": 5},
        {"date": "yesterday"},
        {"date": None},
        {"rates": []},
        {"rates": {}},
        {"rates": {"USD": Decimal("0")}},
        {"rates": {"USD": Decimal("-1")}},
        {"rates": {"USD": "abc"}},
        {"rates": {"USD": True}},
        {"rates": {"USD": 1.25}},
        {"rates": {"usd": Decimal("1.25")}},
        {"rates": {"USD": Decimal("NaN")}},
        {"rates": {"USD": Decimal("Infinity")}},
    ],
)
def test_parse_refuses_anything_unsound(change):
    assert rates.parse(dict(FRANKFURTER, **change)) is None
    assert rates.parse("not a document") is None


def test_download_uses_the_fetcher_and_rejects_bad_replies():
    asked = []

    def fetch(url):
        asked.append(url)
        return FRANKFURTER

    assert rates.download(fetch).rates["USD"] == Decimal("1.25")
    assert asked == [rates.RATES_URL] and asked[0].startswith("https://")
    with pytest.raises(net.NetworkError):
        rates.download(lambda url: {"message": "not found"})


def test_refresh_is_due_after_a_day_and_not_before():
    now = 1_800_000_000.0
    assert rates.needs_refresh(None, now)
    assert not rates.needs_refresh(fake_rates(fetched=now - DAY + 60), now)
    assert rates.needs_refresh(fake_rates(fetched=now - DAY - 60), now)
    assert rates.needs_refresh(fake_rates(fetched=now + 3600), now)  # Clock changed.


def test_description_says_when_rates_are_old_or_missing():
    current = fake_rates("2026-11-13")
    assert rates.describe(current, date(2026, 11, 16)) == (
        "Rates from 13 November 2026, European Central Bank"
    )
    assert rates.describe(current, date(2026, 11, 30)) == (
        "Rates from 13 November 2026 (17 days old) may be out of date"
    )
    assert "No exchange rates yet" in rates.describe(None)


def test_cache_round_trip_keeps_rates_exact(tmp_path):
    store = rates.RatesStore(tmp_path / "nested" / "rates.json")
    assert store.rates is None
    original = rates.parse(
        dict(FRANKFURTER, rates={"USD": Decimal("1.1052"), "IDR": Decimal("20163.71")}),
        fetched=1234.5,
    )
    store.save(original)
    reloaded = rates.RatesStore(store.path).rates
    assert reloaded == original
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["rates"] == {"IDR": "20163.71", "USD": "1.1052"}
    assert saved["source"] == "European Central Bank"


@pytest.mark.parametrize("content", ["", "{", "[]", '{"base": "EUR"}', "null"])
def test_a_damaged_cache_means_no_rates(tmp_path, content):
    path = tmp_path / "rates.json"
    path.write_text(content, encoding="utf-8")
    assert rates.RatesStore(path).rates is None


def test_currency_category_converts_exactly_and_orders_common_first():
    category = rates.category(fake_rates())
    assert [unit.key for unit in category.units] == ["USD", "EUR", "GBP", "INR", "JPY"]
    usd, eur, gbp, jpy = (category.unit(code) for code in ("USD", "EUR", "GBP", "JPY"))
    assert units.convert(Decimal(100), usd, eur) == Decimal(80)
    assert units.convert(Decimal(80), eur, usd) == Decimal(100)
    assert units.convert(Decimal(100), usd, gbp) == Decimal(64)
    assert units.convert(Decimal(1), usd, jpy) == Decimal(128)
    assert (usd.places, jpy.places) == (2, 0)
    assert usd.name == "US dollar" and (category.default_from, category.default_to) == (
        "USD",
        "EUR",
    )


# --- Updates: versions and releases -------------------------------------------------


@pytest.mark.parametrize(
    "candidate, current, newer",
    [
        ("1.1.0", "1.0.2", True),
        ("v1.1", "1.0.9", True),
        ("2", "1.9.9", True),
        ("1.10.0", "1.9.0", True),
        ("1.0.2", "1.0.2", False),
        ("1.0.1", "1.0.2", False),
        ("v1.1.0-beta", "1.0.0", False),
        ("latest", "1.0.0", False),
        ("", "1.0.0", False),
    ],
)
def test_version_comparison(candidate, current, newer):
    assert updates.is_newer(candidate, current) is newer


def test_parse_release():
    page = "https://github.com/yashwanted/Calculator-App/releases/tag/v9.9.9"
    release = updates.parse_release({"tag_name": "v9.9.9", "html_url": page})
    assert release == updates.Release("9.9.9", page)
    odd = updates.parse_release({"tag_name": "v2.0", "html_url": "http://evil.example"})
    assert odd.url == updates.RELEASES_PAGE  # Only GitHub pages are opened.
    assert updates.parse_release({"tag_name": "v2.0", "draft": True}) is None
    assert updates.parse_release({"tag_name": "v2.0", "prerelease": True}) is None
    assert updates.parse_release({"tag_name": "nightly"}) is None
    assert updates.parse_release({"message": "rate limited"}) is None
    assert updates.parse_release([]) is None


def test_fetch_json_refuses_plain_http_without_connecting(monkeypatch):
    def no_connection(*args, **kwargs):
        pytest.fail("a request was made")

    monkeypatch.setattr(net, "urlopen", no_connection)
    for url in ("http://example.com/rates.json", "ftp://example.com/x", "file:///etc/hosts"):
        with pytest.raises(net.NetworkError):
            net.fetch_json(url)


def test_fetch_json_parses_replies_and_reports_every_failure_the_same_way(monkeypatch):
    import ssl
    from urllib.error import URLError

    class Reply:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, limit):
            return self.body[:limit]

    def answer(body):
        monkeypatch.setattr(net, "urlopen", lambda *args, **kwargs: Reply(body))

    def fail(error):
        def raise_it(*args, **kwargs):
            raise error

        monkeypatch.setattr(net, "urlopen", raise_it)

    answer(b'{"rates": {"USD": 1.1052, "JPY": 176}}')
    data = net.fetch_json("https://example.com/x")
    assert data == {"rates": {"USD": Decimal("1.1052"), "JPY": 176}}
    assert isinstance(data["rates"]["USD"], Decimal)  # Exact, not a float.

    for body in (b"<html>busy</html>", b"\xff\xfe", b"x" * (net.MAX_BYTES + 1)):
        answer(body)
        with pytest.raises(net.NetworkError):
            net.fetch_json("https://example.com/x")
    for error in (URLError("no route"), TimeoutError(), ConnectionResetError(), ValueError()):
        fail(error)
        with pytest.raises(net.NetworkError):
            net.fetch_json("https://example.com/x")
    for error in (
        ssl.SSLCertVerificationError("expired"),
        URLError(ssl.SSLCertVerificationError("expired")),
    ):
        fail(error)
        with pytest.raises(net.CertificateError):
            net.fetch_json("https://example.com/x")


def test_requests_identify_only_the_app():
    assert net.USER_AGENT == (
        f"Calculator/{__version__} (+https://github.com/yashwanted/Calculator-App)"
    )


# --- In the app ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class Network:
    """Stands in for the internet: counts requests and answers as told."""

    def __init__(self):
        self.rates_calls = 0
        self.release_calls = 0
        self.rates = fake_rates()
        self.release = updates.Release("9.9.9", updates.RELEASES_PAGE)
        self.online = True

    def fetch_rates(self):
        self.rates_calls += 1
        if not self.online:
            raise net.NetworkError("offline")
        return self.rates

    def fetch_release(self):
        self.release_calls += 1
        if not self.online:
            raise net.NetworkError("offline")
        return self.release


def run_now(work, on_done):
    try:
        result = work()
    except Exception as error:
        on_done(None, error)
    else:
        on_done(result, None)


def make_window(folder, network=None, online=False):
    settings = QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
    window = ui.MainWindow(settings, HistoryStore(folder / "history.json"), online=online)
    network = network or Network()
    window.fetch_rates = network.fetch_rates
    window.fetch_release = network.fetch_release
    window.run_in_background = run_now
    window.show()
    QApplication.processEvents()
    return window, network


@pytest.fixture
def window(app, tmp_path):
    window, network = make_window(tmp_path)
    window.network = network
    yield window
    window.close()


def to_currency(window):
    window.set_view_mode(ui.VIEW_CONVERT, animate=False)
    window.convert_panel.set_category(rates.CATEGORY_KEY)
    return window.convert_panel


def result(window):
    return window.convert_panel.result_label.text()


def note(window):
    """The full note: where and when the rates are from (also the tooltip)."""
    return window.convert_panel.note_label.toolTip()


def note_line(window):
    """The note as shown, which leads with the rate when there is one."""
    return window.convert_panel.note_label.text()


def test_no_window_uses_the_network_unless_told_to(window):
    QApplication.processEvents()
    assert window.network.rates_calls == 0 and window.network.release_calls == 0
    to_currency(window)  # Not even on opening Currency.
    assert window.network.rates_calls == 0


def test_without_rates_currency_says_so_and_never_shows_a_number(window):
    panel = to_currency(window)
    QTest.keyClicks(window, "100")
    assert result(window) == "No exchange rates yet"
    assert "No exchange rates yet" in note(window)
    assert panel.refresh_button.isVisible()
    assert not panel.use_button.isEnabled() and not panel.copy_button.isEnabled()
    QTest.keyClicks(window, "=")
    assert window.history.entries == []


def test_refresh_downloads_caches_and_converts(window, tmp_path):
    panel = to_currency(window)
    QTest.keyClicks(window, "100")
    QTest.mouseClick(panel.refresh_button, Qt.MouseButton.LeftButton)
    assert window.network.rates_calls == 1
    assert result(window) == "= 80.00 EUR"
    assert note(window) == "Rates from 13 November 2026, European Central Bank"
    assert note_line(window) == "1 USD = 0.8 EUR · ECB, 13 Nov 2026"
    assert window.convert_panel.note_label.styleSheet() == ""  # Not a warning.
    assert window.expression_label.text() == "Exchange rates updated"
    assert (tmp_path / "rates.json").exists()
    assert (panel.source.key, panel.target.key) == ("USD", "EUR")
    panel.set_units("USD", "JPY")
    assert result(window) == "= 12,800 JPY"  # Yen has no decimals.
    QTest.keyClicks(window, "=")
    entry = window.history.entries[0]
    assert (entry.expression, entry.result) == ("100 USD =", "12,800 JPY")


def test_cached_rates_work_offline_after_a_restart(app, tmp_path):
    first, network = make_window(tmp_path)
    first.refresh_rates(manual=True)
    to_currency(first)
    first.close()

    network.online = False
    second, _ = make_window(tmp_path, network)
    try:
        assert second._view_mode == ui.VIEW_CONVERT
        assert second.convert_panel.category.key == rates.CATEGORY_KEY
        QTest.keyClicks(second, "50")
        assert result(second) == "= 40.00 EUR"
        assert "13 November 2026" in note(second)
        assert network.rates_calls == 1  # Nothing new was asked for.
    finally:
        second.close()


def test_a_failed_refresh_keeps_the_old_rates_and_says_so(window):
    panel = to_currency(window)
    window.refresh_rates(manual=True)
    QTest.keyClicks(window, "100")
    window.network.online = False
    QTest.mouseClick(panel.refresh_button, Qt.MouseButton.LeftButton)
    assert window.expression_label.text() == "Couldn't download rates"
    assert result(window) == "= 80.00 EUR"
    assert "13 November 2026" in note(window)


def test_a_malformed_download_is_not_used(window):
    to_currency(window)
    window.fetch_rates = lambda: {"base": "EUR"}  # Not a Rates object.
    window.refresh_rates(manual=True)
    assert window.rates_store.rates is None
    assert result(window) == "No exchange rates yet"


def test_old_rates_are_flagged(window, monkeypatch):
    window.network.rates = fake_rates("2026-01-05")
    to_currency(window)
    window.refresh_rates()
    assert note(window) == "Rates from 5 January 2026 (313 days old) may be out of date"
    assert note_line(window) == "1 USD = 0.8 EUR · 313 days old"
    assert window.theme.error in window.convert_panel.note_label.styleSheet()


def test_rate_line_follows_the_units(window):
    panel = to_currency(window)
    window.refresh_rates()
    panel.swap()
    assert note_line(window) == "1 EUR = 1.25 USD · ECB, 13 Nov 2026"
    window.set_number_format("dot-comma")
    panel.set_units("EUR", "GBP")
    assert note_line(window) == "1 EUR = 0,8 GBP · ECB, 13 Nov 2026"
    panel.set_category("length")
    assert note_line(window) == panel.category.note  # Only currency has a rate.


def test_one_day_old_is_singular():
    current = fake_rates("2026-11-13")
    assert rates.short_description(current, date(2026, 11, 14)) == "ECB, 13 Nov 2026"
    assert rates.short_description(current, date(2026, 11, 19)) == "6 days old"
    assert rates._days(1) == "1 day old"


def test_currency_follows_the_number_format_and_copies_plainly(window):
    panel = to_currency(window)
    window.refresh_rates()
    QTest.keyClicks(window, "1234.5")
    window.set_number_format("dot-comma")
    window.set_decimal_places(4)  # Money keeps its own two places.
    assert result(window) == "= 987,60 EUR"
    QTest.mouseClick(panel.copy_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == "987,60"


def test_automatic_download_happens_once_a_day_when_online(app, tmp_path):
    first, network = make_window(tmp_path, online=True)
    QApplication.processEvents()
    QTest.qWait(20)
    assert network.rates_calls == 1 and first.rates_store.rates is not None
    first.close()

    second, _ = make_window(tmp_path, network, online=True)
    QTest.qWait(20)
    assert network.rates_calls == 1  # Fetched today already.
    second.close()

    stale = rates.parse(FRANKFURTER, fetched=time.time() - 2 * DAY)
    rates.RatesStore(tmp_path / "rates.json").save(stale)
    third, _ = make_window(tmp_path, network, online=True)
    QTest.qWait(20)
    assert network.rates_calls == 2
    third.close()


def test_turning_automatic_downloads_off_stops_them(app, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("downloadRates", False)
    settings.setValue("checkUpdates", False)
    settings.sync()
    window, network = make_window(tmp_path, online=True)
    try:
        QTest.qWait(20)
        to_currency(window)
        assert network.rates_calls == 0 and network.release_calls == 0
        window.convert_panel.refresh_button.click()  # Asking by hand still works.
        assert network.rates_calls == 1
        window.set_auto_rates(True)
        assert network.rates_calls == 1  # Fresh: nothing more to fetch.
    finally:
        window.close()


def test_automatic_failures_are_silent(app, tmp_path):
    network = Network()
    network.online = False
    window, _ = make_window(tmp_path, network, online=True)
    try:
        QTest.qWait(20)
        assert network.rates_calls == 1 and network.release_calls == 1
        assert window.expression_label.text() == ""
        assert not window.update_banner.isVisible()
        QTest.keyClicks(window, "2+2=")
        assert window.value_label.text() == "4"
    finally:
        window.close()


def test_currency_search_and_names(window):
    panel = to_currency(window)
    window.refresh_rates()
    panel.choose_unit(source=False)
    QTest.keyClicks(panel.picker.search, "pound")
    assert [unit.key for unit in panel.picker.shown_units()] == ["GBP"]
    QTest.keyClick(panel.picker.search, Qt.Key.Key_Return)
    assert panel.target_button.text().startswith("British pound (GBP)")


# --- The update notice --------------------------------------------------------------


def banner(window):
    return window.update_banner


def test_manual_check_shows_the_notice_for_a_newer_version(window):
    height, key_height = window.height(), window.buttons["7"].height()
    actions = {action.text(): action for action in window.findChildren(QAction)}
    actions["Check for Updates…"].trigger()
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert window.network.release_calls == 1
    assert banner(window).isVisible()
    assert banner(window).label.text() == "Version 9.9.9 is available"
    assert window.height() == height + BANNER_HEIGHT + 4
    assert abs(window.buttons["7"].height() - key_height) <= 1
    QTest.keyClicks(window, "2+2=")  # It never blocks the calculator.
    assert window.value_label.text() == "4"


def test_manual_check_reports_when_up_to_date_or_offline(window):
    window.network.release = updates.Release(__version__, updates.RELEASES_PAGE)
    window.check_for_updates(manual=True)
    assert window.expression_label.text() == "You have the latest version"
    assert not banner(window).isVisible()
    window.network.online = False
    window.check_for_updates(manual=True)
    assert window.expression_label.text() == "Couldn't check for updates"


def test_download_opens_the_release_page_and_closes_the_notice(window, monkeypatch):
    opened = []
    monkeypatch.setattr(ui, "open_url", opened.append)
    height = window.height()
    window.check_for_updates(manual=True)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    QTest.mouseClick(banner(window).download_button, Qt.MouseButton.LeftButton)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert opened == [updates.RELEASES_PAGE]
    assert not banner(window).isVisible() and window.height() == height


def test_not_now_asks_again_later_but_skip_never_does(app, tmp_path):
    first, network = make_window(tmp_path, online=True)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert banner(first).isVisible() and network.release_calls == 1
    QTest.mouseClick(banner(first).close_button, Qt.MouseButton.LeftButton)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert not banner(first).isVisible()
    first.close()

    second, _ = make_window(tmp_path, network, online=True)
    QTest.qWait(50)
    assert network.release_calls == 1  # Checked today already: not again.
    second.settings.setValue("lastUpdateCheck", time.time() - 2 * DAY)
    second.close()

    third, _ = make_window(tmp_path, network, online=True)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    assert network.release_calls == 2 and banner(third).isVisible()
    QTest.mouseClick(banner(third).skip_button, Qt.MouseButton.LeftButton)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    third.settings.setValue("lastUpdateCheck", time.time() - 2 * DAY)
    third.close()

    fourth, _ = make_window(tmp_path, network, online=True)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    try:
        assert network.release_calls == 3
        assert not banner(fourth).isVisible()  # 9.9.9 was skipped.
        fourth.check_for_updates(manual=True)  # Asking by hand shows it anyway.
        QTest.qWait(ui.MODE_ANIMATION_MS + 150)
        assert banner(fourth).isVisible()
        network.release = updates.Release("10.0.0", updates.RELEASES_PAGE)
        fourth._hide_update_banner()
        QTest.qWait(ui.MODE_ANIMATION_MS + 150)
        fourth.settings.setValue("lastUpdateCheck", 0.0)
        fourth._start_automatic_requests()
        QTest.qWait(ui.MODE_ANIMATION_MS + 150)
        assert banner(fourth).label.text() == "Version 10.0.0 is available"
    finally:
        fourth.close()


def test_notice_waits_for_compact_mode_to_end(window):
    window.set_compact(True)
    window.check_for_updates(manual=True)
    QApplication.processEvents()
    assert not banner(window).isVisible()
    window.set_compact(False)
    QApplication.processEvents()
    assert banner(window).isVisible()


def test_notice_is_named_and_draws_in_both_themes(window):
    window.check_for_updates(manual=True)
    QTest.qWait(ui.MODE_ANIMATION_MS + 150)
    name = QAccessible.queryAccessibleInterface(banner(window).label).text(
        QAccessible.Text.Name
    )
    assert name == "Calculator Version 9.9.9 is available"
    for mode in ("light", "dark"):
        window.set_theme_mode(mode)
        assert not window.grab().isNull()


def test_background_task_delivers_results_and_errors_on_the_window_thread(app, tmp_path):
    import threading

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = ui.MainWindow(settings, HistoryStore(tmp_path / "history.json"))
    try:
        got = []
        main_thread = threading.current_thread()

        def on_done(result, error):
            got.append((result, type(error).__name__, threading.current_thread()))

        def fail():
            raise net.NetworkError("offline")

        window.run_in_background(lambda: 42, on_done)  # The real, threaded one.
        window.run_in_background(fail, on_done)
        deadline = time.time() + 5
        while len(got) < 2 and time.time() < deadline:
            QTest.qWait(10)
        assert sorted(got, key=lambda item: str(item[0])) == [
            (42, "NoneType", main_thread),
            (None, "NetworkError", main_thread),
        ]
    finally:
        window.close()


# --- 1.1.1 fixes ----------------------------------------------------------------


def test_compact_round_trips_with_the_notice_keep_the_height(window):
    window.check_for_updates(manual=True)
    QApplication.processEvents()
    window._finish_mode_animation()
    height = window.height()
    for _ in range(3):
        window.set_compact(True)
        window.set_compact(False)
        QApplication.processEvents()
        assert banner(window).isVisible()
        assert window.height() == height


def test_saved_size_leaves_out_the_notice(app, tmp_path):
    first, network = make_window(tmp_path)
    height = first.height()
    first.check_for_updates(manual=True)
    first._finish_mode_animation()
    assert first.height() > height
    first.close()
    second, _ = make_window(tmp_path, network)
    try:
        assert second.height() == height
    finally:
        second.close()


def test_closing_mid_animation_saves_the_finished_size(app, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    reference, _ = make_window(tmp_path / "a")
    reference.set_view_mode(ui.VIEW_SCIENTIFIC, animate=False)
    QApplication.processEvents()
    expected = reference.height()
    reference.close()

    first, network = make_window(tmp_path / "b")
    first.set_view_mode(ui.VIEW_SCIENTIFIC)
    QTest.qWait(20)  # Part way through the slide.
    first.close()
    second, _ = make_window(tmp_path / "b", network)
    try:
        assert second.height() == expected
    finally:
        second.close()


def test_manual_check_during_an_automatic_one_reports_back(window):
    waiting = []
    window.run_in_background = lambda work, done: waiting.append((work, done))
    window.network.release = updates.Release(__version__, updates.RELEASES_PAGE)
    window.check_for_updates()  # Automatic, still running...
    window.check_for_updates(manual=True)  # ...when the user asks.
    assert len(waiting) == 1
    work, done = waiting.pop()
    done(work(), None)
    assert window.expression_label.text() == "You have the latest version"


def test_a_failed_check_is_tried_again_next_launch(window):
    window.network.online = False
    window.settings.setValue("lastUpdateCheck", 0.0)
    window.check_for_updates()
    assert window.settings.value("lastUpdateCheck", 0.0, type=float) == 0.0
    window.network.online = True
    window.check_for_updates()
    assert window.settings.value("lastUpdateCheck", 0.0, type=float) > 0


def test_a_saved_currency_without_rates_yet_is_kept(app, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("convertCategory", rates.CATEGORY_KEY)
    settings.setValue("convertPairs", json.dumps({rates.CATEGORY_KEY: ["SEK", "USD"]}))
    settings.sync()
    network = Network()
    data = dict(FRANKFURTER, rates={**FRANKFURTER["rates"], "SEK": Decimal("11.5")})
    network.rates = rates.parse(data, fetched=time.time())
    window, _ = make_window(tmp_path, network)
    try:
        panel = window.convert_panel
        window.set_view_mode(ui.VIEW_CONVERT, animate=False)
        # SEK isn't among the currencies listed before any rates arrive...
        assert panel.source is not panel.target  # ...but it is never USD → USD.
        window.refresh_rates(manual=True)
        assert (panel.source.key, panel.target.key) == ("SEK", "USD")
    finally:
        window.close()


def test_a_cached_copy_without_its_time_is_refreshed():
    data = dict(FRANKFURTER)  # As saved, but without "fetched".
    assert rates.needs_refresh(rates.parse(data))


@pytest.mark.parametrize(
    "tag, version",
    [("v1.2.0-hotfix", (1, 2, 0)), ("V1.2", (1, 2, 0)), ("1.2.0-rc1", None)],
)
def test_release_names_with_a_suffix(tag, version):
    assert updates.parse_version(tag) == version


@pytest.mark.parametrize(
    "url, allowed",
    [("https://api.github.com/x", True), ("http://api.github.com/x", False)],
)
def test_redirects_must_stay_on_https(url, allowed):
    assert net.is_allowed_redirect(url) is allowed


def test_turning_update_checks_on_checks_straight_away(window):
    window.online = True
    window.set_auto_updates(False)
    window.settings.setValue("lastUpdateCheck", 0.0)
    assert window.network.release_calls == 0
    window.set_auto_updates(True)
    assert window.network.release_calls == 1
