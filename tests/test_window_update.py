"""Updating prices from the window: the price update on the profession and level range
shown, in a background thread, with typed prices as one form per list."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fakes import App, pseudo_language, ts, untranslated
from pyperclip import PyperclipException
from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QWidget,
)

from app.controllers import window_update
from app.controllers.refresh import PriceRequest
from app.controllers.window_update import Bridge, Prompts
from app.models.config import NotificationOptions, ReadingOptions
from app.models.dofus_types import MARKETS
from app.models.io_utils import DataFileError, DataFileWriteError
from app.models.path_utils import get_state_path
from app.models.price_book import AnyPriceBook, PriceBook
from app.models.professions import ALL_PROFESSIONS
from app.models.ranking import SORTS
from app.services import clipboard
from app.services.market_reading import SUSPICIOUS, Reading
from app.views import window as window_module
from app.views.market_tab import MarketTab
from app.views.price_dialogs import PriceListDialog, ResourcePriceDialog
from app.views.ranking_table import PRICE
from app.views.window import RankingWindow

RECIPES = {
    "Espada": {"level": 10, "recipe": {"Ferro": 3, "Madeira": 2}},
    "Machado": {"level": 20, "recipe": {"Ferro": 5}},
    "Arco": {"level": 50, "recipe": {"Madeira": 1}},
}
DONE = "Update finished."
STOPPED = "Update interrupted. The prices obtained so far were saved."


@pytest.fixture(scope="module")
def qt() -> Iterator[QApplication]:
    """The Qt application, made once for the module."""
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with a profession's recipes, catalogue and prices, and fake game and desktop."""
    app = App(monkeypatch)
    app.write_catalogue(["Espada", "Machado", "Arco"], ["Ferro", "Madeira"])
    app.write_recipes("smith", RECIPES)
    app.write_items("smith", {})
    app.write_resources({})
    return app


@pytest.fixture(autouse=True)
def copied(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names put on the clipboard. The real clipboard is never touched."""
    names: list[str] = []
    monkeypatch.setattr(clipboard, "copy", names.append)
    return names


@pytest.fixture(autouse=True)
def notifications(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The notifications the update would send, recorded instead."""
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(window_update, "send_notification_in_background", lambda **kw: sent.append(kw))
    return sent


class FakePrompts:
    """Answers the update's questions, and notes each one with the thread it was asked in."""

    def __init__(
        self,
        *,
        open_markets: bool = True,
        type_unread: bool = True,
        typed: dict[str, int | None] | None = None,
        on_question: Callable[[], None] = lambda: None,
        confirm: Callable[[str], bool] = lambda text: True,
    ) -> None:
        self.confirm = confirm
        self.open_markets = open_markets
        self.type_unread = type_unread
        self.typed = typed or {}
        self.on_question = on_question
        self.asked: list[tuple[Any, ...]] = []
        self.threads: set[int] = set()

    def _note(self, *question: Any) -> None:
        """Record a question and the thread it was asked in."""
        self.asked.append(question)
        self.threads.add(threading.get_ident())
        self.on_question()

    def go_to_market(self, category: str) -> bool:
        """Answer the market question."""
        self._note("market", category)
        return self.open_markets

    def offer(self, category: str) -> bool:
        """Answer whether to type the prices not read."""
        self._note("offer", category)
        return self.type_unread

    def ask_prices(self, label: str, category: str, requests: Sequence[PriceRequest]) -> list[int | None]:
        """Answer a price list from ``typed``."""
        self._note("list", label, category, [(r.shown, r.current) for r in requests])  # as the form shows them
        return [self.typed.get(r.name) for r in requests]

    def confirm_unverifiable(self) -> bool:
        """Confirm the focus that cannot be checked."""
        self._note("unverifiable")
        return True

    def prompts(self) -> Prompts:
        """These answers as the window's ``Prompts``."""
        return Prompts(
            confirm_update=self.confirm,
            go_to_market=self.go_to_market,
            offer_manual_entry=self.offer,
            ask_prices=self.ask_prices,
            confirm_unverifiable=self.confirm_unverifiable,
        )


def _readers(app: App) -> dict[str, Callable[[str], Reading]]:
    """The fake market's readers, one per category, to change before the window gets them."""
    return {category: partial(app.market._fetch, category) for category in MARKETS}


def _window(
    app: App,
    prompts: FakePrompts,
    readers: dict[str, Callable[[str], Reading]] | None = None,
    *,
    background: bool = False,
    levels: tuple[int, int] = (1, 30),
) -> RankingWindow:
    """A window on the test server's smith, its update run inline unless ``background``."""
    kwargs: dict[str, Any] = {} if background else {"start": lambda work: work()}  # inline: one thread

    def game_readers(language: str, options: ReadingOptions) -> dict[str, Callable[[str], Reading]]:
        market = app.market.readers(language, options)
        return market if readers is None else readers

    window = RankingWindow(
        app.config, prompts=prompts.prompts(), backend=lambda: app.desktop, readers=game_readers, **kwargs
    )
    window.tab.profession.setCurrentIndex(0)
    window.tab.first_level.setValue(levels[0])
    window.tab.last_level.setValue(levels[1])
    return window


def _noting(questions: list[str]) -> Callable[[str], bool]:
    """Confirms the update, noting the question."""

    def confirm(text: str) -> bool:
        questions.append(text)
        return True

    return confirm


def _log(window: RankingWindow) -> list[str]:
    """The update log's lines."""
    return window.log.toPlainText().splitlines()


# ---------------------------------------------------------------- the update
def test_the_update_reads_the_items_in_the_levels_shown_then_their_ingredients(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts)
    progress: list[tuple[int, int, str]] = []
    shown = window._show_progress

    def noting(count: int, total: int, text: str) -> None:
        progress.append((count, total, text))
        shown(count, total, text)

    window._show_progress = noting  # type: ignore[method-assign]

    window.update_prices.click()

    assert progress == [  # the bar follows each name
        (1, 2, "Price of [Espada]"),
        (2, 2, "Price of [Machado]"),
        (1, 2, "Price of [Ferro]"),
        (2, 2, "Price of [Madeira]"),
    ]
    assert questions[0].startswith(
        "Update the prices of 2 Smith items of level 1-30 and of their ingredients?\n\n"
        "Recent prices are kept. The program says which market to open in the game. "
        "The prices are read from the game when you click the Dofus window."
    )
    assert app.market.calls == [
        ("equipment", "Espada"),
        ("equipment", "Machado"),  # Arco (level 50) is outside the range
        ("resources", "Ferro"),
        ("resources", "Madeira"),
    ]
    assert prompts.asked == [("market", "equipment"), ("market", "resources")]
    assert app.items("smith")["Espada"]["price"] == 1000
    assert app.resources()["Madeira"]["price"] == 50
    assert _bought(window) == [("Ferro", "100"), ("Madeira", "50")]  # the resources tab too
    log = _log(window)
    assert log[:3] == [
        "Starting to read the prices of manufacturable items.",
        "equipment market.",
        "Click the Dofus window to start (waiting up to 0.3 s). "
        "To stop: the F8 key, the mouse in the top left corner of the screen, or take the focus away from the game.",
    ]
    assert "[1/2] Price of [Espada]: 1,000 ₭" in log
    assert "[2/2] Price of [Madeira]: 50 ₭" in log
    assert log[-1] == DONE
    # Ranked again with the new prices; the window is unlocked
    assert window.tab.table.shown()["Ranking"] == ["Machado", "Espada"]
    assert window.running is None and window.update_prices.isEnabled() and window.server.isEnabled()
    assert not window.stop.isEnabled() and window.progress.isHidden()
    assert app.desktop.closed == app.desktop.sessions == 2  # each market's session ended cleanly


def test_recent_prices_are_kept(app: App, qt: QApplication) -> None:
    app.write_items("smith", {"Espada": {"price": 900, "time_updated": ts(1)}})
    app.market.prices = {"Machado": 2000, "Ferro": 100, "Madeira": 50}
    window = _window(app, FakePrompts())

    window.update_prices.click()

    assert ("equipment", "Espada") not in app.market.calls
    assert "[1/2] Price of [Espada]: 900 ₭" in _log(window)


def test_the_game_is_read_in_its_language(app: App, qt: QApplication) -> None:
    app.name_in("es", {"Espada": "Espada", "Machado": "Hacha", "Ferro": "Hierro", "Madeira": "Madera"})
    app.config.game_language = "es"
    app.market.prices = {"Espada": 1000, "Hacha": 2000, "Hierro": 100, "Madera": 50}
    window = _window(app, FakePrompts())

    window.update_prices.click()

    assert app.market.languages == {"es"}  # the titles and notices read in Spanish
    assert app.market.names("resources") == {"Hierro", "Madera"}


def test_with_reading_off_each_market_is_one_list_to_type(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_resources({"Ferro": {"price": 80, "time_updated": ts(30)}})
    prompts = FakePrompts(typed={"Espada": 1500, "Machado": None, "Ferro": 90, "Madeira": 40})
    window = _window(app, prompts)
    assert not window.reading.isChecked()

    window.update_prices.click()

    assert prompts.asked == [
        ("market", "equipment"),
        ("list", "Price", "equipment", [("Espada", None), ("Machado", None)]),
        ("market", "resources"),
        ("list", "Price", "resources", [("Ferro", 80), ("Madeira", None)]),
    ]
    assert app.market.calls == [] and app.desktop.sessions == 0  # nothing sent to the game
    assert app.items("smith")["Espada"]["price"] == 1500
    assert "price" not in app.items("smith")["Machado"]  # empty: kept unknown, still listed
    assert app.resources()["Ferro"]["price"] == 90
    log = _log(window)
    assert "Automatic price reading is off: type the equipment prices." in log
    assert "Price: 1 of 2 prices typed." in log
    assert log[-1] == DONE


def test_prices_not_read_are_offered_as_a_list_after_the_market(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts(typed={"Machado": 2500})
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked[:3] == [
        ("market", "equipment"),
        ("offer", "equipment"),
        ("list", "Price", "equipment", [("Machado", None)]),
    ]
    assert app.items("smith")["Machado"]["price"] == 2500
    assert "[2/2] Price of [Machado]: not found" in _log(window)


def test_shared_names_are_typed_before_the_reading(app: App, qt: QApplication) -> None:
    app.add_item("Machado", "equipment", level=150)  # the market's search may open either
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts(typed={"Machado": 2500})
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked[:2] == [
        ("market", "equipment"),
        ("list", "Price", "equipment", [("Machado (level 20)", None)]),
    ]
    assert ("equipment", "Machado") not in app.market.calls
    assert "Some names of the equipment market belong to more than one item: their prices are typed." in _log(window)


def test_without_automation_the_problems_are_shown_and_the_prices_can_be_typed(app: App, qt: QApplication) -> None:
    app.desktop.problem_list = ["Tesseract not found"]
    prompts = FakePrompts(typed={"Espada": 1200})
    window = _window(app, prompts)

    window.update_prices.click()

    log = _log(window)
    assert log[2:5] == [
        "Automatic price reading is not available:",
        "  - Tesseract not found",
        "No click or key was sent. The prices can be typed.",
    ]
    assert ("offer", "equipment") in prompts.asked
    assert app.items("smith")["Espada"]["price"] == 1200


def test_an_unverifiable_focus_is_confirmed_in_the_window(app: App, qt: QApplication) -> None:
    app.desktop.focus_script = [None]
    app.desktop.focused = None
    app.desktop.tells_focus = False  # as on macOS: nothing can be checked, the start waits, then reads
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts()
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked[:2] == [("market", "equipment"), ("unverifiable",)]
    assert _log(window)[-1] == DONE


def test_on_gnome_under_wayland_the_mouse_corner_is_not_promised(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = RankingWindow(app.config)
    monkeypatch.setattr(window_module, "gnome_wayland_session", lambda: False)
    assert "corner" in window._how_prices_come()

    monkeypatch.setattr(window_module, "gnome_wayland_session", lambda: True)

    assert "corner" not in window._how_prices_come()
    assert "F8" in window._how_prices_come()


def test_a_notification_is_sent_after_many_readings(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch, notifications: list[dict[str, Any]]
) -> None:
    app.config.notification_options = NotificationOptions(after_reads=1)
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}

    window = _window(app, FakePrompts())
    window.update_prices.click()

    assert [(n["title"], n["urgent"]) for n in notifications] == [
        ("Smith: manufacturable equipment read, waiting for you", True),  # the next market waits for the player
        ("Smith: update finished", False),
    ]
    assert notifications[0]["settings"].topic == "dofus-profits-teste"
    assert "levels 1-30" in notifications[0]["message"]

    app.config.local_notifications = None
    app.clock.advance(hours=13)  # every price old again
    window.update_prices.click()
    assert len(notifications) == 2
    assert "(Notification not sent: no ntfy topic set in Settings > Notifications.)" in _log(window)


def test_with_reading_off_recent_prices_are_asked_too(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_items("smith", {n: {"price": 900, "time_updated": ts(1)} for n in ("Espada", "Machado")})
    prompts = FakePrompts(typed={"Espada": 950, "Ferro": 90, "Madeira": 40})
    window = _window(app, prompts)

    window.update_prices.click()

    assert [q for q in prompts.asked if q[0] == "list"] == [
        ("list", "Price", "equipment", [("Espada", 900), ("Machado", 900)]),
        ("list", "Price", "resources", [("Ferro", None), ("Madeira", None)]),
    ]
    assert app.items("smith")["Espada"]["price"] == 950
    assert app.items("smith")["Machado"]["price"] == 900  # left empty: kept


def test_a_suspicious_reading_is_said_and_not_stored(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": SUSPICIOUS, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    window = _window(app, FakePrompts())

    window.update_prices.click()

    assert "[1/2] Price of [Espada]: suspicious reading (the price is too low or inconsistent to trust)" in _log(window)
    assert "price" not in app.items("smith")["Espada"]


def test_an_items_file_that_cannot_be_written_starts_nothing(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(self: AnyPriceBook, items: list[int]) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    monkeypatch.setattr(PriceBook, "ensure_records", full_disk)
    prompts = FakePrompts()
    window = _window(app, prompts)

    window.update_prices.click()

    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert window.log.toPlainText().splitlines() == [
        "Error in a data file. The update did not start, and the file below was not changed.",
        f"File: {Path('itens.json')}",
        "Problem: disco cheio",
        "Fix the file, or put back a copy of it if you kept one.",
    ]
    assert prompts.asked == [] and window.running is None and window.update_prices.isEnabled()


# ---------------------------------------------------------------- stopping
def test_a_market_not_opened_stops_the_update(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts(open_markets=False))

    window.update_prices.click()

    assert app.market.calls == []
    assert _log(window)[-1] == STOPPED
    assert window.running is None and window.update_prices.isEnabled()


def test_parar_stops_at_the_next_name_and_keeps_the_prices_read(
    app: App, qt: QApplication, notifications: list[dict[str, Any]]
) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000}
    readers = _readers(app)
    window = _window(app, FakePrompts(), readers)
    read = readers["equipment"]

    def read_then_stop(name: str) -> Reading:
        reading = read(name)
        window.stop.click()  # as if pressed while the price was read
        return reading

    readers["equipment"] = read_then_stop

    window.update_prices.click()

    assert app.market.calls == [("equipment", "Espada")]
    assert app.items("smith")["Espada"]["price"] == 1000  # saved before stopping: a stop loses nothing
    assert _log(window)[-1] == STOPPED
    assert app.desktop.closed == app.desktop.sessions == 1  # the session ended cleanly
    assert notifications == []  # the player stopped it: nobody to call back


def test_the_game_losing_the_focus_stops_the_reading(
    app: App, qt: QApplication, notifications: list[dict[str, Any]]
) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000}
    readers = _readers(app)
    read = readers["equipment"]

    def read_then_click_elsewhere(name: str) -> Reading:
        reading = read(name)
        app.desktop.focused = None  # the player clicked the window
        return reading

    readers["equipment"] = read_then_click_elsewhere
    window = _window(app, FakePrompts(), readers)

    window.update_prices.click()

    assert app.items("smith")["Espada"]["price"] == 1000
    assert _log(window)[-1] == (
        "Automation stopped: the Dofus window lost the focus. The prices obtained so far were saved."
    )
    assert app.desktop.clipboard_writes == ["texto do usuário"]  # the clipboard restored
    # The player may be away: the phone is told the reading stopped
    (stopped,) = notifications
    assert stopped["title"] == "Price reading stopped" and stopped["urgent"] is True


def test_closing_the_window_during_an_update_stops_it_first(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000}
    window: RankingWindow | None = None

    def close_now() -> None:
        assert window is not None
        if window.isVisible():
            assert not window.close()  # not yet: the update stops first

    window = _window(app, FakePrompts(on_question=close_now))
    window.show()

    window.update_prices.click()

    assert app.market.calls == []
    assert _log(window)[-1] == STOPPED
    assert not window.isVisible()  # closed once the update stopped


def test_a_data_file_error_stops_the_update_and_says_which_file(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.market.prices = {"Espada": 1000}

    def full_disk(self: AnyPriceBook, name: str, price: int) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    monkeypatch.setattr(PriceBook, "set_price", full_disk)
    window = _window(app, FakePrompts())

    window.update_prices.click()

    log = _log(window)
    assert "Error in a data file. The update was interrupted, and the file below was not changed." in log
    assert "Problem: disco cheio" in log
    assert window.update_prices.isEnabled()


def test_an_unexpected_error_still_unlocks_the_window(app: App, qt: QApplication) -> None:
    readers = _readers(app)
    readers["equipment"] = lambda name: 1 / 0  # type: ignore[assignment,return-value]
    window = _window(app, FakePrompts(), readers)

    window.update_prices.click()

    assert _log(window)[-1] == "Update interrupted by an error. The prices obtained so far were saved."
    assert window.running is None and window.update_prices.isEnabled()


# ---------------------------------------------------------------- the window while it runs
def test_with_reading_on_the_market_message_says_to_click_the_game(app: App, qt: QApplication) -> None:
    texts: list[str] = []
    window: RankingWindow | None = None

    def ask_with_the_real_dialog() -> None:
        assert window is not None

        def read_then_click(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            texts.append(modal.text())
            _click("Stop")(modal)

        _answer_next_dialog(read_then_click)
        window.ask_market_open("equipment")

    window = _window(app, FakePrompts(on_question=ask_with_the_real_dialog))
    window.update_prices.click()

    assert texts[0] == (
        "Open the equipment market in the game and click Ready. Then click the Dofus window: the reading starts."
    )


def test_the_window_is_locked_while_an_update_runs(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    states: list[dict[str, bool]] = []
    window: RankingWindow | None = None

    def note() -> None:
        assert window is not None
        first = window.tab.table.topLevelItem(0)
        if first is not None:
            window.tab.table.setCurrentItem(first)
        window.open_price_dialog(window.tab)  # does nothing while the update writes the prices
        controls = ("server", "add_server_button", "remove_server_button", "update_prices", "reading")
        in_tabs = (
            "profession",
            "sort",
            "first_level",
            "every_item",
            "only_manufacturable",
            "update_selected",
            "edit_prices",
        )
        states.append({name: getattr(window, name).isEnabled() for name in controls})
        for kind, page in window.pages.items():
            states[-1] |= {f"{kind} {name}": getattr(page, name).isEnabled() for name in in_tabs}
        states[-1]["stop"] = window.stop.isEnabled()

    window = _window(app, FakePrompts(on_question=note))
    window.update_prices.click()

    assert states and all(not any(v for k, v in s.items() if k != "stop") for s in states)
    assert all(s["stop"] for s in states)


def test_no_items_in_the_range_starts_nothing(app: App, qt: QApplication) -> None:
    prompts = FakePrompts(confirm=lambda text: pytest.fail("not asked"))
    window = _window(app, prompts, levels=(100, 120))

    window.update_prices.click()

    assert window.statusBar().currentMessage() == "There are no Smith items of level 100-120."
    assert prompts.asked == [] and window.running is None


def test_declining_the_confirmation_starts_nothing(app: App, qt: QApplication) -> None:
    prompts = FakePrompts(confirm=lambda text: False)
    window = _window(app, prompts)

    window.update_prices.click()

    assert prompts.asked == [] and "Espada" not in app.items("smith")


def test_with_an_xp_sort_the_update_covers_the_items_within_reach(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts())
    window.tab.sort.setCurrentIndex(window.tab.sort.findData(next(sort.id for sort in SORTS if sort.uses_xp)))

    window.tab.user_level.setValue(30)
    assert window.tab.update_levels(24) == (6, 30)
    window.tab.user_level.setValue(10)
    assert window.tab.update_levels(24) == (1, 10)


def test_a_backwards_range_starts_nothing(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts(), levels=(30, 10))
    assert window.tab.update_levels(24) is None
    window.update_prices.click()
    assert window.running is None


def test_the_question_mentions_reading_off_and_recipes_without_a_level(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_recipes("smith", {**RECIPES, "Escudo": {"recipe": {"Ferro": 1}}})
    questions: list[str] = []
    window = _window(app, FakePrompts(confirm=_noting(questions)))

    window.update_prices.click()

    assert "Automatic reading is off: you type the prices." in questions[0]
    assert questions[0].endswith("1 Smith recipe(s) without a known level are left out of the range.")


# ---------------------------------------------------------------- updating what is selected
def _select(tree: QTreeWidget, names: set[str]) -> None:
    """Select the rows of ``names`` in a table."""
    rows = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    for row in rows:  # the ranking's rows are under group headers; the resources' at the top
        assert row is not None
        children = [row.child(j) for j in range(row.childCount())] or [row]
        for child in children:
            assert child is not None
            child.setSelected(child.text(0)[1:-1] in names)  # shown in brackets


def _resources(window: RankingWindow) -> MarketTab:
    """The Resources tab."""
    return window.pages["resources"]


def _bought(window: RankingWindow) -> list[tuple[str, str]]:
    """The ingredients bought the Resources tab lists, top to bottom: (name, price), as shown."""
    return [(name, price.removesuffix("\u00a0₭")) for name, _level, price in _resources(window).table.bought_shown()]


def _recent_prices(app: App) -> None:
    """Store recent prices for every item and resource of the fixture."""
    app.write_items("smith", {n: {"price": 900, "time_updated": ts(1)} for n in ("Espada", "Machado", "Arco")})
    app.write_resources({n: {"price": 10, "time_updated": ts(1)} for n in ("Ferro", "Madeira", "Couro")})


def test_on_the_resources_tab_the_update_reads_the_manufactured_resources_with_the_ingredients_listed(
    app: App, qt: QApplication
) -> None:
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tábua"])
    app.write_resources(
        {"Ferro": {"price": 10, "time_updated": ts(1)}, "Madeira": {"price": 10}, "Couro": {"price": 10}}
    )
    app.config.professions = ["smith", "lumberjack"]
    app.market.prices = {"Tábua": 700, "Madeira": 50, "Couro": 30}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts)
    tip = window.update_prices.toolTip()
    window.tabs.setCurrentIndex(2)
    assert window.update_prices.toolTip() != tip  # says what it does in this tab
    page = _resources(window)
    page.profession.setCurrentIndex(page.profession.findData(ALL_PROFESSIONS))
    page.item_search.setText("Mad")  # the search does not change what is updated

    window.update_prices.click()

    assert questions[0].startswith(
        "Update the prices of 1 items of every profession of level 1-200 and of their ingredients?\n\n"
        "The prices of 3 listed ingredient(s) nobody manufactures are updated too.\n\nRecent prices are kept."
    )
    # One visit to the market: the manufactured resource, then the ingredients; Ferro is recent
    assert app.market.calls == [("resources", "Tábua"), ("resources", "Couro"), ("resources", "Madeira")]
    assert prompts.asked == [("market", "resources")]
    assert (app.resources()["Couro"]["price"], app.resources()["Ferro"]["price"]) == (30, 10)
    assert app.items("lumberjack")["Tábua"]["price"] == 700
    assert _log(window)[-1] == DONE
    window.tabs.setCurrentIndex(0)
    assert window.update_prices.toolTip() == tip


def test_on_the_resources_tab_with_nothing_manufactured_the_update_reads_the_ingredients_listed(
    app: App, qt: QApplication
) -> None:
    app.write_resources(
        {"Ferro": {"price": 10, "time_updated": ts(1)}, "Madeira": {"price": 10}, "Couro": {"price": 10}}
    )
    app.market.prices = {"Madeira": 50, "Couro": 30}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts)
    window.tabs.setCurrentIndex(2)

    window.update_prices.click()

    assert questions[0].startswith("Update the prices of 3 listed resource(s)?\n\nRecent prices are kept.")
    assert app.market.calls == [("resources", "Couro"), ("resources", "Madeira")]  # Ferro is recent
    assert (app.resources()["Couro"]["price"], app.resources()["Ferro"]["price"]) == (30, 10)
    assert _log(window)[-1] == DONE


def test_show_only_manufacturable_leaves_the_ingredients_out_of_the_update(app: App, qt: QApplication) -> None:
    app.write_resources({"Madeira": {"price": 10}})
    prompts = FakePrompts()
    window = _window(app, prompts)
    window.tabs.setCurrentIndex(2)
    _resources(window).only_manufacturable.setChecked(True)

    window.update_prices.click()

    assert prompts.asked == [] and window.running is None
    assert window.statusBar().currentMessage() == "There are no items of level 1-200 in any profession."


def test_declining_the_resources_update_reads_nothing(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    questions: list[str] = []

    def decline(text: str) -> bool:
        questions.append(text)
        return False

    prompts = FakePrompts(confirm=decline)
    window = _window(app, prompts)
    window.tabs.setCurrentIndex(2)

    window.update_prices.click()
    assert len(questions) == 1
    window.running = window_update.PriceUpdate.__new__(window_update.PriceUpdate)  # another update runs
    window.start_update()  # not even asked

    assert len(questions) == 1 and prompts.asked == [] and app.market.calls == []


def test_updating_the_selected_ingredients_reads_their_prices_keeping_recent_ones(app: App, qt: QApplication) -> None:
    app.write_resources({"Ferro": {"price": 10, "time_updated": ts(1)}, "Couro": {"price": 10}})
    app.market.prices = {"Couro": 30}
    questions: list[str] = []
    window = _window(app, FakePrompts(confirm=_noting(questions)))
    page = _resources(window)

    _select(page.table, {"Ferro", "Couro"})
    page.update_selected.click()

    assert questions[0].startswith("Update the prices of 2 selected resource(s)?")
    assert app.market.calls == [("resources", "Couro")]  # Ferro is recent
    assert app.resources()["Couro"]["price"] == 30


def test_the_selected_items_and_ingredients_are_updated_in_one_visit_to_each_market(app: App, qt: QApplication) -> None:
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tábua"])
    app.write_resources({"Couro": {"price": 10}, "Madeira": {"price": 10}})
    app.config.professions = ["smith", "lumberjack"]
    app.market.prices = {"Tábua": 700, "Madeira": 5, "Couro": 30}
    questions: list[str] = []
    window = _window(app, FakePrompts(confirm=_noting(questions)))
    page = _resources(window)
    page.profession.setCurrentIndex(page.profession.findData(ALL_PROFESSIONS))

    _select(page.table, {"Tábua", "Couro"})
    page.update_selected.click()

    assert questions[0].startswith(
        "Update the prices of 1 selected item(s) and of their ingredients?\n\n"
        "The prices of 1 selected ingredient(s) are updated too."
    )
    assert app.market.calls == [("resources", "Tábua"), ("resources", "Couro"), ("resources", "Madeira")]
    assert (app.items("lumberjack")["Tábua"]["price"], app.resources()["Couro"]["price"]) == (700, 30)


def test_editing_an_ingredient_bought_asks_its_price(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_resources({"Couro": {"price": 10}})
    opened: list[str] = []

    def record(dialog: ResourcePriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0

    monkeypatch.setattr(ResourcePriceDialog, "exec", record)
    window = _window(app, FakePrompts())
    page = _resources(window)

    _select(page.table, {"Couro"})
    page.table.setCurrentItem(page.table.selectedItems()[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    page.edit_prices.click()

    assert opened == ["Price of [Couro]"]


def test_resources_of_a_shared_name_are_typed_even_when_recent(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.add_item("Madeira", "resources", level=150)
    prompts = FakePrompts(typed={"Madeira": 12})
    window = _window(app, prompts)
    page = _resources(window)

    _select(page.table, {"Madeira (unknown level)", "Ferro"})
    page.update_selected.click()

    assert app.market.calls == []  # Ferro is recent: kept
    assert ("list", "Price", "resources", [("Madeira (unknown level)", 10)]) in prompts.asked
    assert app.resources()["Madeira"]["price"] == 12


def test_with_reading_off_the_selected_items_come_as_one_list_even_recent_ones(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.config.automation = False
    questions: list[str] = []
    prompts = FakePrompts(typed={"Espada": 1100}, confirm=_noting(questions))
    window = _window(app, prompts, levels=(1, 200))

    _select(window.tab.table, {"Espada", "Machado"})
    window.tab.update_selected.click()

    assert "Recent prices are kept." not in questions[0]  # only prices read are kept
    assert "Automatic reading is off: you type the prices." in questions[0]
    assert prompts.asked[1] == ("list", "Price", "equipment", [("Espada", 900), ("Machado", 900)])
    assert ("list", "Price", "resources", [("Ferro", 10), ("Madeira", 10)]) in prompts.asked
    assert app.items("smith")["Espada"]["price"] == 1100


def test_the_selection_stays_when_the_tables_are_shown_again(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    window = _window(app, FakePrompts(), levels=(1, 200))
    _select(window.tab.table, {"Espada", "Arco"})
    window.tab.table.setCurrentItem(window.tab.table.selectedItems()[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    current = window.tab.table.selected_item()
    _select(_resources(window).table, {"Couro"})

    window.tab.sort.setCurrentIndex(window.tab.sort.findData("min_price_or_cost"))  # ranked in another order
    _resources(window).sort_by_column(PRICE)
    window.load_data()

    assert set(window.tab.table.selected_items()) == {app.id("Espada"), app.id("Arco")}
    assert window.tab.table.selected_item() == current and current is not None  # Editar preços still acts on it
    assert _resources(window).table.selected_items() == [app.id("Couro")]


def test_declining_an_update_of_the_selection_reads_nothing(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    prompts = FakePrompts(confirm=lambda text: False)
    window = _window(app, prompts)
    window.start_selected_update(window.tab)  # nothing selected: not even asked

    _select(_resources(window).table, {"Ferro"})
    _resources(window).update_selected.click()
    _select(window.tab.table, {"Espada"})
    window.tab.update_selected.click()

    assert prompts.asked == [] and window.running is None


def test_the_selection_buttons_are_locked_during_an_update(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    _recent_prices(app)
    states: list[tuple[bool, bool, bool]] = []
    window: RankingWindow | None = None
    opened: list[str] = []

    def record(dialog: ResourcePriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0

    monkeypatch.setattr(ResourcePriceDialog, "exec", record)

    def note() -> None:
        assert window is not None
        page = _resources(window)
        states.append(
            (window.tab.update_selected.isEnabled(), page.update_selected.isEnabled(), page.edit_prices.isEnabled())
        )
        window.open_price_dialog(page)  # a double-click: does nothing while the update writes the prices

    window = _window(app, FakePrompts(on_question=note))
    page = _resources(window)
    _select(window.tab.table, {"Espada"})
    _select(page.table, {"Ferro"})
    assert window.tab.update_selected.isEnabled() and page.update_selected.isEnabled() and page.edit_prices.isEnabled()

    window.tab.update_selected.click()

    assert states and all(state == (False, False, False) for state in states)
    assert opened == []  # the update's error handling would hide a failure raised in the dialog
    assert window.tab.update_selected.isEnabled() and page.update_selected.isEnabled() and page.edit_prices.isEnabled()


# ---------------------------------------------------------------- every item of the profession (step c)
INCOMPLETE = "Incomplete calculation (not ranked)"
UNKNOWN_LEVEL = "Unknown level (not ranked, not filtered by level)"


def test_every_item_lists_the_recipes_without_a_price_too(app: App, qt: QApplication) -> None:
    app.write_recipes("smith", {**RECIPES, "Escudo": {"recipe": {"Ferro": 1}}})  # no level
    app.write_items("smith", {"Machado": {"price": 900, "time_updated": ts(1)}})
    window = _window(app, FakePrompts(), levels=(1, 30))
    assert window.tab.every_item.isChecked()  # by default
    assert window.tab.table.shown() == {INCOMPLETE: ["Espada", "Machado"], UNKNOWN_LEVEL: ["Escudo"]}  # Arco: level 50
    window.tab.last_level.setValue(200)
    assert window.tab.table.shown()[INCOMPLETE] == ["Arco", "Espada", "Machado"]  # each listed once, from A

    window.tab.every_item.setChecked(False)
    assert window.tab.table.shown() == {INCOMPLETE: ["Machado"]}  # no ingredient prices: incomplete


def test_updating_selected_items_reads_them_and_their_ingredients(app: App, qt: QApplication) -> None:
    app.write_resources({"Madeira": {"price": 40, "time_updated": ts(1)}})  # recent: kept
    app.market.prices = {"Arco": 3000}
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions))
    window = _window(app, prompts, levels=(1, 200))
    window.tab.every_item.setChecked(True)
    assert not window.tab.update_selected.isEnabled()

    window.tab.item_search.setText("arco")
    _select(window.tab.table, {"Arco"})
    window.tab.update_selected.click()

    assert questions[0].startswith(
        "Update the prices of 1 selected item(s) and of their ingredients?\n\nRecent prices are kept."
    )
    assert app.market.calls == [("equipment", "Arco")]  # Madeira, its only ingredient, is recent
    assert app.items("smith")["Arco"]["price"] == 3000
    window.tab.every_item.setChecked(False)
    window.tab.item_search.setText("")
    assert window.tab.table.shown() == {"Ranking": ["Arco"]}  # listed now, ranked with its prices


def test_with_all_professions_items_of_several_are_updated_each_in_its_own_file(app: App, qt: QApplication) -> None:
    app.write_catalogue(["Chapéu"], [])
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Madeira": 1}}})
    app.write_items("tailor", {})
    app.write_resources(
        {"Ferro": {"price": 10, "time_updated": ts(1)}, "Madeira": {"price": 40, "time_updated": ts(1)}}
    )
    app.market.prices = {"Arco": 3000, "Chapéu": 700}
    questions: list[str] = []
    window = _window(app, FakePrompts(confirm=_noting(questions)), levels=(1, 200))
    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    _select(window.tab.table, {"Arco", "Chapéu"})
    window.tab.update_selected.click()

    assert sorted(app.market.calls) == [("equipment", "Arco"), ("equipment", "Chapéu")]
    assert set(app.items("tailor")) == {"Chapéu"}  # each price in its own profession's file
    assert app.items("smith")["Arco"]["price"] == 3000
    assert app.items("tailor")["Chapéu"]["price"] == 700
    window.tab.every_item.setChecked(False)
    assert sorted(window.tab.table.shown()["Ranking"]) == ["Arco", "Chapéu"]


def test_with_all_professions_the_level_update_covers_every_profession(app: App, qt: QApplication) -> None:
    app.write_catalogue(["Chapéu"], [])
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Madeira": 1}}})
    app.write_items("tailor", {})
    questions: list[str] = []

    def decline(text: str) -> bool:
        questions.append(text)
        return False

    window = _window(app, FakePrompts(confirm=decline))
    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    window.update_prices.click()

    # Espada (10), Machado (20) and Chapéu (5); Arco is level 50
    assert questions[0].startswith(
        "Update the prices of 3 items of every profession of level 1-30 and of their ingredients?"
    )


def test_an_item_updated_without_a_price_stays_listed(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts(type_unread=False), levels=(1, 200))
    window.tab.every_item.setChecked(True)

    _select(window.tab.table, {"Arco"})
    window.tab.update_selected.click()

    assert app.market.calls[0] == ("equipment", "Arco")  # not found
    window.tab.every_item.setChecked(False)
    assert window.tab.table.shown() == {INCOMPLETE: ["Arco"]}  # kept listed


def test_selected_items_that_cannot_be_kept_listed_start_nothing(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(self: AnyPriceBook, items: list[int]) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    prompts = FakePrompts()
    window = _window(app, prompts, levels=(1, 200))
    window.tab.every_item.setChecked(True)
    _select(window.tab.table, {"Arco"})
    monkeypatch.setattr(PriceBook, "ensure_records", full_disk)

    window.tab.update_selected.click()

    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert prompts.asked == [] and window.running is None


# ---------------------------------------------------------------- the switch Read prices from the game automatically
def test_the_reading_switch_is_saved(app: App, qt: QApplication) -> None:
    window = _window(app, FakePrompts())
    assert window.reading.isChecked()
    assert window.reading.toolTip().startswith("On:")  # the tooltip says the state it is in

    window.reading.setChecked(False)

    assert window.reading.toolTip().startswith("Off:")
    assert app.config.automation is False
    assert "automation: false\n" in get_state_path().read_text(encoding="utf-8")
    assert window.statusBar().currentMessage().startswith("Automatic price reading is off")

    window.reading.setChecked(True)
    assert "automation: true\n" in get_state_path().read_text(encoding="utf-8")


def test_the_ingredients_of_ingredients_switch_goes_back_to_its_default_when_reading_is_switched(
    app: App, qt: QApplication
) -> None:
    window = _window(app, FakePrompts())
    assert window.reading.isChecked() and window.recursive.isChecked()  # reading: on by default
    assert window.recursive.toolTip().startswith("On:")
    assert all(data.recursive for data in window._loaded.values())

    window.recursive.setChecked(False)
    assert window.recursive.toolTip().startswith("Off:")
    assert not any(data.recursive for data in window._loaded.values())
    assert window.statusBar().currentMessage().startswith("Only the items' own ingredients")
    assert not get_state_path().exists()  # never saved

    window.reading.setChecked(False)  # typing: off by default
    assert not window.recursive.isChecked()
    window.recursive.setChecked(True)
    assert all(data.recursive for data in window._loaded.values())

    window.reading.setChecked(True)  # reading again: on, whatever was chosen before
    assert window.recursive.isChecked() and all(data.recursive for data in window._loaded.values())
    window.reading.setChecked(False)
    assert not window.recursive.isChecked() and not any(data.recursive for data in window._loaded.values())


def test_a_switch_that_cannot_be_saved_says_so(app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(config: object) -> None:
        raise DataFileWriteError(Path("state.yaml"), "disco cheio")

    monkeypatch.setattr("app.views.window.save_state", fail)
    window = _window(app, FakePrompts())

    window.reading.setChecked(False)

    assert window.statusBar().currentMessage().startswith("The choice was not saved for next time")


# ---------------------------------------------------------------- a real background thread
def _wait_until(qt: QApplication, done: Callable[[], bool]) -> None:
    """Process Qt's events until ``done`` (at most 10 s)."""
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, "timed out"
        qt.processEvents()
        time.sleep(0.005)


def test_in_a_background_thread_questions_are_asked_in_the_windows_thread(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    readers = _readers(app)
    reading_threads: set[int] = set()
    read = readers["equipment"]

    def read_noting_the_thread(name: str) -> Reading:
        reading_threads.add(threading.get_ident())
        return read(name)

    readers["equipment"] = read_noting_the_thread
    prompts = FakePrompts(typed={"Machado": 2500})
    window = _window(app, prompts, readers, background=True)

    window.update_prices.click()
    assert window.running is not None and not window.update_prices.isEnabled()
    _wait_until(qt, lambda: window.running is None)

    assert prompts.threads == {threading.get_ident()}
    assert reading_threads and threading.get_ident() not in reading_threads
    assert app.items("smith")["Machado"]["price"] == 2500
    assert _log(window)[-1] == DONE
    assert window.update_prices.isEnabled()


def test_the_bridge_returns_results_and_errors_across_threads(qt: QApplication) -> None:
    bridge = Bridge()
    outcome: dict[str, object] = {}

    def worker() -> None:
        outcome["result"] = bridge.call(lambda a, b: (a + b, threading.get_ident()), 2, 3)
        try:
            bridge.call(lambda: 1 / 0)
        except ZeroDivisionError:
            outcome["error"] = True
        bridge.post(lambda: 1 / 0)  # a failure to show is logged, not raised
        bridge.post(lambda: outcome.__setitem__("posted", threading.get_ident()))  # run in the window's thread

    thread = threading.Thread(target=worker)
    thread.start()
    _wait_until(qt, lambda: "posted" in outcome)
    thread.join()

    assert outcome == {"result": (5, threading.get_ident()), "error": True, "posted": threading.get_ident()}


# ---------------------------------------------------------------- the list form
def _list(qt: QApplication) -> PriceListDialog:
    """A price list dialog for two resources, one with a price and one without; another item is
    named Madeira too, so it is shown with its level."""
    return PriceListDialog(
        "Price",
        "resources",
        [PriceRequest("Ferro", "Ferro", 1500), PriceRequest("Madeira", "Madeira (level 20)", None)],
        game_language="pt",
    )


def test_the_list_shows_each_item_with_its_current_price(qt: QApplication) -> None:
    dialog = _list(qt)
    assert dialog.windowTitle() == "Price — resources"
    form = dialog.findChild(QFormLayout)
    assert form is not None
    labels = [form.labelForField(edit) for edit in dialog.edits]
    assert [label.text() for label in labels if isinstance(label, QLabel)] == ["[Ferro]", "[Madeira (level 20)]"]
    assert [edit.placeholderText() for edit in dialog.edits] == ["current: 1,500\u00a0₭", "current: unknown"]


def test_the_list_answers_in_order_and_empty_keeps_the_price(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.edits[0].setText("1,600")

    dialog.save.click()

    assert dialog.answers == [1600, None]
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_closing_the_list_keeps_what_was_typed(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.edits[1].setText("70")
    dialog.reject()  # Esc or the window's button
    assert dialog.answers == [None, 70]


def test_an_invalid_price_keeps_the_list_open(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.show()
    dialog.edits[1].setText("abc")

    dialog.save.click()

    assert dialog.isVisible() and dialog.answers == [None, None]
    assert dialog.error.text().startswith("Invalid price for [Madeira (level 20)]:")
    dialog.edits[1].setText("")
    dialog.save.click()
    assert not dialog.isVisible()


def test_a_field_copies_its_name_once_per_turn(qt: QApplication, copied: list[str]) -> None:
    dialog = _list(qt)
    focus_in = QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)

    for edit in (dialog.edits[0], dialog.edits[0], dialog.edits[1]):
        QApplication.sendEvent(edit, focus_in)

    assert copied == ["Ferro", "Madeira"]  # the name the market's search knows
    assert dialog.copied.text() == "[Madeira] copied to the clipboard"


def test_enter_goes_to_the_next_price_and_in_the_last_one_saves(qt: QApplication, copied: list[str]) -> None:
    dialog = _list(qt)
    dialog.show()
    dialog.edits[0].setFocus()
    qt.processEvents()

    QTest.keyClicks(dialog.edits[0], "1600")
    QTest.keyClick(dialog.edits[0], Qt.Key.Key_Return)
    qt.processEvents()
    assert dialog.isVisible() and dialog.edits[1].hasFocus()
    QTest.keyClicks(dialog.edits[1], "70")
    QTest.keyClick(dialog.edits[1], Qt.Key.Key_Return)
    qt.processEvents()

    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.answers == [1600, 70]


def test_each_price_of_the_list_is_saved_as_it_is_confirmed(qt: QApplication, copied: list[str]) -> None:
    saved: list[tuple[str, int]] = []

    def save(name: str, price: int) -> None:
        saved.append((name, price))

    requests = [PriceRequest(name, name, None, partial(save, name)) for name in ("Ferro", "Madeira")]
    dialog = PriceListDialog("Price", "resources", requests, game_language="pt")
    dialog.show()
    first, second = dialog.edits
    first.setFocus()
    qt.processEvents()

    QTest.keyClicks(first, "1600")
    assert saved == []  # not while it is being typed
    QTest.keyClick(first, Qt.Key.Key_Return)
    assert saved == [("Ferro", 1600)]  # once, though Enter also leaves the field
    assert first.placeholderText() == "current: 1,600\u00a0₭"
    QTest.keyClicks(second, "abc")
    first.setFocus()  # an invalid price is not saved
    first.clear()  # the price saved is now the current one, which an empty field keeps
    second.clear()
    second.setFocus()
    dialog.save.click()

    assert saved == [("Ferro", 1600)]
    assert dialog.answers == [1600, None]


def test_a_price_of_the_list_that_cannot_be_saved_is_said_and_still_answered(qt: QApplication) -> None:
    failing = [True]

    def save(price: int) -> None:
        if failing[0]:
            raise DataFileError(Path("resources.json"), "disk full")

    dialog = PriceListDialog("Price", "resources", [PriceRequest("Ferro", "Ferro", None, save)], game_language="pt")
    dialog.show()
    dialog.edits[0].setText("70")
    dialog.edits[0].editingFinished.emit()

    assert dialog.error.text().startswith("The price of [Ferro] could not be saved.")
    assert "disk full" in dialog.error.text()
    failing[0] = False
    dialog.edits[0].editingFinished.emit()  # confirmed again: tried again
    assert dialog.error.isHidden()
    dialog.save.click()
    assert dialog.answers == [70]


def test_a_long_list_scrolls(qt: QApplication, copied: list[str]) -> None:
    requests = [PriceRequest(f"Recurso {i:02}", f"Recurso {i:02}", None) for i in range(60)]
    dialog = PriceListDialog("Price", "resources", requests, game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll = dialog._scroll
    prices = scroll.widget()
    assert prices is not None
    assert dialog.height() < prices.sizeHint().height()  # not as tall as every price: they scroll
    assert dialog.height() == qt.primaryScreen().availableGeometry().height() * 2 // 3  # as tall as Qt allows
    assert scroll.minimumSizeHint().width() >= prices.sizeHint().width()  # only the height scrolls

    dialog.edits[-1].setFocus()
    qt.processEvents()

    assert scroll.verticalScrollBar().value() > 0  # scrolled down to it
    dialog.close()


def test_a_name_that_cannot_be_copied_is_said(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(name: str) -> None:
        raise PyperclipException("no clipboard")

    monkeypatch.setattr(clipboard, "copy", fail)
    dialog = _list(qt)

    QApplication.sendEvent(dialog.edits[0], QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))

    assert dialog.error.text() == "The name could not be copied to the clipboard: no clipboard"


# ---------------------------------------------------------------- the window's own dialogs
def _answer_next_dialog(act: Callable[[QWidget], None]) -> None:
    """Act on the next modal dialog as soon as it opens."""

    def answer() -> None:
        modal = QApplication.activeModalWidget()
        if modal is None:
            QTimer.singleShot(10, answer)
            return
        act(modal)

    QTimer.singleShot(0, answer)


def _click(text: str) -> Callable[[QWidget], None]:
    """Click the dialog's button labelled ``text``."""

    def click(modal: QWidget) -> None:
        for button in modal.findChildren(QPushButton):
            if button.text().replace("&", "") == text:
                button.click()
                return
        pytest.fail(f"no button {text!r}")

    return click


def _standard(which: QMessageBox.StandardButton) -> Callable[[QWidget], None]:
    """Click one of a message box's standard buttons."""

    def click(modal: QWidget) -> None:
        assert isinstance(modal, QMessageBox)
        button = modal.button(which)
        assert button is not None
        button.click()

    return click


def test_the_default_questions_are_dialogs(app: App, qt: QApplication) -> None:
    window = RankingWindow(app.config)

    texts: list[str] = []

    def read_then_click(modal: QWidget) -> None:
        assert isinstance(modal, QMessageBox)
        texts.append(modal.text())
        _click("Ready")(modal)

    _answer_next_dialog(read_then_click)
    assert window.ask_market_open("resources") is True
    assert texts == ["Open the resources market in the game and click Ready."]
    _answer_next_dialog(_click("Stop"))
    assert window.ask_market_open("resources") is False

    _answer_next_dialog(_standard(QMessageBox.StandardButton.Yes))
    assert window.offer_typing("resources") is True
    _answer_next_dialog(_standard(QMessageBox.StandardButton.Yes))
    assert window.confirm_unverifiable_focus() is True
    _answer_next_dialog(_standard(QMessageBox.StandardButton.No))
    assert window.confirm_update("Atualizar?") is False

    def fill(modal: QWidget) -> None:
        assert isinstance(modal, PriceListDialog)
        modal.edits[0].setText("42")
        modal.save.click()

    _answer_next_dialog(fill)
    assert window.ask_price_list("Price", "resources", [PriceRequest("Ferro", "Ferro", None)]) == [42]


def test_every_text_of_an_update_is_translated(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch, notifications: list[dict[str, Any]]
) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    app.config.notification_options = NotificationOptions(after_reads=0)  # every notification, too
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100}  # Madeira not read: offered to type
    questions: list[str] = []
    prompts = FakePrompts(confirm=_noting(questions), typed={"Madeira": 50})
    window = _window(app, prompts)

    window.update_prices.click()
    app.market.prices["Madeira"] = 40
    app.clock.advance(hours=13)  # every price old again, and every one read: the update's end is notified
    window.update_prices.click()

    # The label of each price list (the window's questions get the market as the files name it)
    asked = [str(question[1]) for question in prompts.asked if question[0] == "list"]
    texts = [
        *questions,
        *_log(window),
        window.statusBar().currentMessage(),
        *asked,
        *(f"{n['title']}\n{n['message']}" for n in notifications),
    ]
    assert len(notifications) == 4  # after each market: the next one, prices to type, the end
    # Item names come from the game: not marked
    assert untranslated("\n".join(texts), "Espada", "Machado") == []
