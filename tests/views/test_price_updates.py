"""Updating prices from the window: the price update on the profession and level range shown, in a background
thread, stopped, and with the window locked while it runs."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fakes import App, ts
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from update_harness import (
    DONE,
    RECIPES,
    FakePrompts,
    answer_next_dialog,
    click_button,
    log_lines,
    noting_questions,
    open_update_window,
    unpriced_app,
)
from window_harness import bought

from app.controllers.window_update import Bridge
from app.models.config import NotificationOptions
from app.models.dofus_types import MARKETS
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_state_path
from app.models.price_book import AnyPriceBook, PriceBook
from app.models.ranking import SORTS
from app.services.market_reading import SUSPICIOUS, Reading
from app.views import update_questions
from app.views.update_questions import how_prices_come
from app.views.window import RankingWindow

STOPPED = "Update interrupted. The prices obtained so far were saved."


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with the smith's recipes, and no price yet."""
    return unpriced_app(monkeypatch)


def _readers(app: App) -> dict[str, Callable[[str], Reading]]:
    """The fake market's readers, one per category, to change before the window gets them."""
    return {category: partial(app.market._fetch, category) for category in MARKETS}


# ---------------------------------------------------------------- the update
def test_the_update_reads_the_items_in_the_levels_shown_then_their_ingredients(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    questions: list[str] = []
    prompts = FakePrompts(confirm=noting_questions(questions))
    window = open_update_window(app, prompts)
    progress: list[tuple[int, int, str]] = []
    shown = window.updates._show_progress

    def noting(count: int, total: int, text: str) -> None:
        progress.append((count, total, text))
        shown(count, total, text)

    window.updates._show_progress = noting  # type: ignore[method-assign]

    window.panel.update_prices.click()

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
    assert bought(window) == [("Ferro", "100"), ("Madeira", "50")]  # the resources tab too
    log = log_lines(window)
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
    assert window.running is None and window.panel.update_prices.isEnabled() and window.servers.server.isEnabled()
    assert not window.panel.stop.isEnabled() and window.panel.progress.isHidden()
    assert app.desktop.closed == app.desktop.sessions == 2  # each market's session ended cleanly


def test_a_pet_is_read_like_equipment_in_the_creature_market(app: App, qt: QApplication) -> None:
    for name in ("Ferro", "Madeira"):
        app.game[app.id(name)]["market"] = "creatures"
    app.game[app.id("Ferro")]["single"] = True
    app._save_game()
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 900, "Madeira": 50}
    prompts = FakePrompts()

    open_update_window(app, prompts).panel.update_prices.click()

    assert prompts.asked == [("market", "equipment"), ("market", "creatures")]  # the pet's market is opened
    assert app.market.calls[2:] == [("equipment", "Ferro"), ("creatures", "Madeira")]  # the reader of each
    assert app.resources()["Ferro"]["price"] == 900


def test_recent_prices_are_kept(app: App, qt: QApplication) -> None:
    app.write_items("smith", {"Espada": {"price": 900, "time_updated": ts(1)}})
    app.market.prices = {"Machado": 2000, "Ferro": 100, "Madeira": 50}
    window = open_update_window(app, FakePrompts())

    window.panel.update_prices.click()

    assert ("equipment", "Espada") not in app.market.calls
    assert "[1/2] Price of [Espada]: 900 ₭" in log_lines(window)


def test_the_game_is_read_in_its_language(app: App, qt: QApplication) -> None:
    app.name_in("es", {"Espada": "Espada", "Machado": "Hacha", "Ferro": "Hierro", "Madeira": "Madera"})
    app.config.game_language = "es"
    app.market.prices = {"Espada": 1000, "Hacha": 2000, "Hierro": 100, "Madera": 50}
    window = open_update_window(app, FakePrompts())

    window.panel.update_prices.click()

    assert app.market.languages == {"es"}  # the titles and notices read in Spanish
    assert app.market.names("resources") == {"Hierro", "Madera"}


def test_with_reading_off_each_market_is_one_list_to_type(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_resources({"Ferro": {"price": 80, "time_updated": ts(30)}})
    prompts = FakePrompts(typed={"Espada": 1500, "Machado": None, "Ferro": 90, "Madeira": 40})
    window = open_update_window(app, prompts)
    assert not window.panel.reading.isChecked()

    window.panel.update_prices.click()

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
    log = log_lines(window)
    assert "Automatic price reading is off: type the equipment prices." in log
    assert "Price: 1 of 2 prices typed." in log
    assert log[-1] == DONE


def test_prices_not_read_are_offered_as_a_list_after_the_market(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts(typed={"Machado": 2500})
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()

    assert prompts.asked[:3] == [
        ("market", "equipment"),
        ("offer", "equipment"),
        ("list", "Price", "equipment", [("Machado", None)]),
    ]
    assert app.items("smith")["Machado"]["price"] == 2500
    assert "[2/2] Price of [Machado]: not found" in log_lines(window)


def test_shared_names_are_typed_before_the_reading(app: App, qt: QApplication) -> None:
    app.add_item("Machado", "equipment", level=150)  # the market's search may open either
    app.market.prices = {"Espada": 1000, "Ferro": 100, "Madeira": 50}
    prompts = FakePrompts(typed={"Machado": 2500})
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()

    assert prompts.asked[:2] == [
        ("market", "equipment"),
        ("list", "Price", "equipment", [("Machado (level 20)", None)]),
    ]
    assert ("equipment", "Machado") not in app.market.calls
    assert "Some names of the equipment market belong to more than one item: their prices are typed." in log_lines(
        window
    )


def test_without_automation_the_problems_are_shown_and_the_prices_can_be_typed(app: App, qt: QApplication) -> None:
    app.desktop.problem_list = ["Tesseract not found"]
    prompts = FakePrompts(typed={"Espada": 1200})
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()

    log = log_lines(window)
    assert log[2:5] == [
        "Automatic price reading is not available:",
        "  - Tesseract not found",
        "No click or key was sent. The prices can be typed.",
    ]
    assert ("offer", "equipment") in prompts.asked
    assert app.items("smith")["Espada"]["price"] == 1200


def test_on_gnome_under_wayland_the_mouse_corner_is_not_promised(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(update_questions, "gnome_wayland_session", lambda: False)
    assert "corner" in how_prices_come(app.config)

    monkeypatch.setattr(update_questions, "gnome_wayland_session", lambda: True)

    assert "corner" not in how_prices_come(app.config)
    assert "F8" in how_prices_come(app.config)


def test_a_notification_is_sent_after_many_readings(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch, notifications: list[dict[str, Any]]
) -> None:
    app.config.notification_options = NotificationOptions(after_reads=1)
    app.market.prices = {"Espada": 1000, "Machado": 2000, "Ferro": 100, "Madeira": 50}

    window = open_update_window(app, FakePrompts())
    window.panel.update_prices.click()

    assert [(n["title"], n["urgent"]) for n in notifications] == [
        ("Smith: manufacturable equipment read, waiting for you", True),  # the next market waits for the player
        ("Smith: update finished", False),
    ]
    assert notifications[0]["settings"].topic == "dofus-profits-teste"
    assert "levels 1-30" in notifications[0]["message"]

    app.config.local_notifications = None
    app.clock.advance(hours=13)  # every price old again
    window.panel.update_prices.click()
    assert len(notifications) == 2
    assert "(Notification not sent: no ntfy topic set in Settings > Notifications.)" in log_lines(window)


def test_with_reading_off_recent_prices_are_asked_too(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_items("smith", {n: {"price": 900, "time_updated": ts(1)} for n in ("Espada", "Machado")})
    prompts = FakePrompts(typed={"Espada": 950, "Ferro": 90, "Madeira": 40})
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()

    assert [q for q in prompts.asked if q[0] == "list"] == [
        ("list", "Price", "equipment", [("Espada", 900), ("Machado", 900)]),
        ("list", "Price", "resources", [("Ferro", None), ("Madeira", None)]),
    ]
    assert app.items("smith")["Espada"]["price"] == 950
    assert app.items("smith")["Machado"]["price"] == 900  # left empty: kept


def test_a_suspicious_reading_is_said_and_not_stored(app: App, qt: QApplication) -> None:
    app.market.prices = {"Espada": SUSPICIOUS, "Machado": 2000, "Ferro": 100, "Madeira": 50}
    window = open_update_window(app, FakePrompts())

    window.panel.update_prices.click()

    assert "[1/2] Price of [Espada]: suspicious reading (the price is too low or inconsistent to trust)" in log_lines(
        window
    )
    assert "price" not in app.items("smith")["Espada"]


def test_an_items_file_that_cannot_be_written_starts_nothing(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(self: AnyPriceBook, items: list[int]) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    monkeypatch.setattr(PriceBook, "ensure_records", full_disk)
    prompts = FakePrompts()
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()

    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert window.panel.log.toPlainText().splitlines() == [
        "Error in a data file. The update did not start, and the file below was not changed.",
        f"File: {Path('itens.json')}",
        "Problem: disco cheio",
        "Fix the file, or put back a copy of it if you kept one.",
    ]
    assert prompts.asked == [] and window.running is None and window.panel.update_prices.isEnabled()


# ---------------------------------------------------------------- stopping
def test_a_market_not_opened_stops_the_update(app: App, qt: QApplication) -> None:
    window = open_update_window(app, FakePrompts(open_markets=False))

    window.panel.update_prices.click()

    assert app.market.calls == []
    assert log_lines(window)[-1] == STOPPED
    assert window.running is None and window.panel.update_prices.isEnabled()


def test_parar_stops_at_the_next_name_and_keeps_the_prices_read(
    app: App, qt: QApplication, notifications: list[dict[str, Any]]
) -> None:
    app.market.prices = {"Espada": 1000, "Machado": 2000}
    readers = _readers(app)
    window = open_update_window(app, FakePrompts(), readers)
    read = readers["equipment"]

    def read_then_stop(name: str) -> Reading:
        reading = read(name)
        window.panel.stop.click()  # as if pressed while the price was read
        return reading

    readers["equipment"] = read_then_stop

    window.panel.update_prices.click()

    assert app.market.calls == [("equipment", "Espada")]
    assert app.items("smith")["Espada"]["price"] == 1000  # saved before stopping: a stop loses nothing
    assert log_lines(window)[-1] == STOPPED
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
    window = open_update_window(app, FakePrompts(), readers)

    window.panel.update_prices.click()

    assert app.items("smith")["Espada"]["price"] == 1000
    assert log_lines(window)[-1] == (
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

    window = open_update_window(app, FakePrompts(on_question=close_now))
    window.show()

    window.panel.update_prices.click()

    assert app.market.calls == []
    assert log_lines(window)[-1] == STOPPED
    assert not window.isVisible()  # closed once the update stopped


def test_a_data_file_error_stops_the_update_and_says_which_file(
    app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.market.prices = {"Espada": 1000}

    def full_disk(self: AnyPriceBook, name: str, price: int) -> None:
        raise DataFileWriteError(Path("itens.json"), "disco cheio")

    monkeypatch.setattr(PriceBook, "set_price", full_disk)
    window = open_update_window(app, FakePrompts())

    window.panel.update_prices.click()

    log = log_lines(window)
    assert "Error in a data file. The update was interrupted, and the file below was not changed." in log
    assert "Problem: disco cheio" in log
    assert window.panel.update_prices.isEnabled()


def test_an_unexpected_error_still_unlocks_the_window(app: App, qt: QApplication) -> None:
    readers = _readers(app)
    readers["equipment"] = lambda name: 1 / 0  # type: ignore[assignment,return-value]
    window = open_update_window(app, FakePrompts(), readers)

    window.panel.update_prices.click()

    assert log_lines(window)[-1] == "Update interrupted by an error. The prices obtained so far were saved."
    assert window.running is None and window.panel.update_prices.isEnabled()


# ---------------------------------------------------------------- the window while it runs
def test_with_reading_on_the_market_message_says_to_click_the_game(app: App, qt: QApplication) -> None:
    texts: list[str] = []
    window: RankingWindow | None = None

    def ask_with_the_real_dialog() -> None:
        assert window is not None

        def read_then_click(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            texts.append(modal.text())
            click_button("Stop")(modal)

        answer_next_dialog(read_then_click)
        window.updates.questions.ask_market_open("equipment")

    window = open_update_window(app, FakePrompts(on_question=ask_with_the_real_dialog))
    window.panel.update_prices.click()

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
        window.tab.open_price_dialog()  # does nothing while the update writes the prices
        servers, panel = window.servers, window.panel
        controls = {
            "server": servers.server,
            "add server": servers.add,
            "remove server": servers.remove,
            "update prices": panel.update_prices,
            "reading": panel.reading,
        }
        in_tabs = (
            "profession",
            "sort",
            "first_level",
            "every_item",
            "only_manufacturable",
            "update_selected",
            "edit_prices",
        )
        states.append({name: widget.isEnabled() for name, widget in controls.items()})
        for kind, page in window.pages.items():
            states[-1] |= {f"{kind} {name}": getattr(page, name).isEnabled() for name in in_tabs}
        states[-1]["stop"] = window.panel.stop.isEnabled()

    window = open_update_window(app, FakePrompts(on_question=note))
    window.panel.update_prices.click()

    assert states and all(not any(v for k, v in s.items() if k != "stop") for s in states)
    assert all(s["stop"] for s in states)


def test_no_items_in_the_range_starts_nothing(app: App, qt: QApplication) -> None:
    prompts = FakePrompts(confirm=lambda text: pytest.fail("not asked"))
    window = open_update_window(app, prompts, levels=(100, 120))

    window.panel.update_prices.click()

    assert window.statusBar().currentMessage() == "There are no Smith items of level 100-120."
    assert prompts.asked == [] and window.running is None


def test_declining_the_confirmation_starts_nothing(app: App, qt: QApplication) -> None:
    prompts = FakePrompts(confirm=lambda text: False)
    window = open_update_window(app, prompts)

    window.panel.update_prices.click()

    assert prompts.asked == [] and "Espada" not in app.items("smith")


def test_with_an_xp_sort_the_update_covers_the_items_within_reach(app: App, qt: QApplication) -> None:
    window = open_update_window(app, FakePrompts())
    window.tab.sort.setCurrentIndex(window.tab.sort.findData(next(sort.id for sort in SORTS if sort.uses_xp)))

    window.tab.user_level.setValue(30)
    assert window.tab.update_levels(24) == (6, 30)
    window.tab.user_level.setValue(10)
    assert window.tab.update_levels(24) == (1, 10)


def test_a_backwards_range_starts_nothing(app: App, qt: QApplication) -> None:
    window = open_update_window(app, FakePrompts(), levels=(30, 10))
    assert window.tab.update_levels(24) is None
    window.panel.update_prices.click()
    assert window.running is None


def test_the_question_mentions_reading_off_and_recipes_without_a_level(app: App, qt: QApplication) -> None:
    app.config.automation = False
    app.write_recipes("smith", {**RECIPES, "Escudo": {"recipe": {"Ferro": 1}}})
    questions: list[str] = []
    window = open_update_window(app, FakePrompts(confirm=noting_questions(questions)))

    window.panel.update_prices.click()

    assert "Automatic reading is off: you type the prices." in questions[0]
    assert questions[0].endswith("1 Smith recipe(s) without a known level are left out of the range.")


# ---------------------------------------------------------------- the switches
def test_the_reading_switch_is_saved(app: App, qt: QApplication) -> None:
    window = open_update_window(app, FakePrompts())
    assert window.panel.reading.isChecked()
    assert window.panel.reading.toolTip().startswith("On:")  # the tooltip says the state it is in

    window.panel.reading.setChecked(False)

    assert window.panel.reading.toolTip().startswith("Off:")
    assert app.config.automation is False
    assert "automation: false\n" in get_state_path().read_text(encoding="utf-8")
    assert window.statusBar().currentMessage().startswith("Automatic price reading is off")

    window.panel.reading.setChecked(True)
    assert "automation: true\n" in get_state_path().read_text(encoding="utf-8")


def test_the_ingredients_of_ingredients_switch_goes_back_to_its_default_when_reading_is_switched(
    app: App, qt: QApplication
) -> None:
    window = open_update_window(app, FakePrompts())
    assert window.panel.reading.isChecked() and window.panel.recursive.isChecked()  # reading: on by default
    assert window.panel.recursive.toolTip().startswith("On:")
    assert all(data.recursive for data in window.loaded.by_name.values())

    window.panel.recursive.setChecked(False)
    assert window.panel.recursive.toolTip().startswith("Off:")
    assert not any(data.recursive for data in window.loaded.by_name.values())
    assert window.statusBar().currentMessage().startswith("Only the items' own ingredients")
    assert not get_state_path().exists()  # never saved

    window.panel.reading.setChecked(False)  # typing: off by default
    assert not window.panel.recursive.isChecked()
    window.panel.recursive.setChecked(True)
    assert all(data.recursive for data in window.loaded.by_name.values())

    window.panel.reading.setChecked(True)  # reading again: on, whatever was chosen before
    assert window.panel.recursive.isChecked() and all(data.recursive for data in window.loaded.by_name.values())
    window.panel.reading.setChecked(False)
    assert not window.panel.recursive.isChecked() and not any(data.recursive for data in window.loaded.by_name.values())


def test_a_switch_that_cannot_be_saved_says_so(app: App, qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(config: object) -> None:
        raise DataFileWriteError(Path("state.yaml"), "disco cheio")

    monkeypatch.setattr("app.views.window.save_state", fail)
    window = open_update_window(app, FakePrompts())

    window.panel.reading.setChecked(False)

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
    window = open_update_window(app, prompts, readers, background=True)

    window.panel.update_prices.click()
    assert window.running is not None and not window.panel.update_prices.isEnabled()
    _wait_until(qt, lambda: window.running is None)

    assert prompts.threads == {threading.get_ident()}
    assert reading_threads and threading.get_ident() not in reading_threads
    assert app.items("smith")["Machado"]["price"] == 2500
    assert log_lines(window)[-1] == DONE
    assert window.panel.update_prices.isEnabled()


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
