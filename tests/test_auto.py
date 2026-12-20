"""Reading one item in the market (app/services/auto.py), with the screen, mouse, keyboard and clock faked.

The real flow runs: the automation session's checkpoints, the search, the waits, the
clicks and the OCR rules. Synthetic screens test it everywhere. Real debug captures
(git-ignored, kept on the developer's machine, ``screenshots/replay/<market>/``: the ``.png`` and ``.txt``
pairs that ``DOFUS_PROFITS_OCR_DEBUG`` saves) are replayed too when they are present,
with Tesseract: each must give the reading recorded next to it.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
import pytest
from fakes import FakeDesktop
from pytesseract import TesseractError

from app.controllers.updates import game_readers
from app.models.config import ReadingOptions
from app.models.i18n import _
from app.models.path_utils import REPOSITORY_ROOT
from app.services import auto, automation
from app.services import market_screen as ms
from app.services.automation import AutomationAborted, Session, Window
from app.services.market_reading import Outcome, Reading, parse_amount, price

PANEL_BGR = (40, 120, 150)  # game scenery: unlike every colour the detection looks for
RESULT_BGR = (90, 60, 55)  # a result row in the market list
# On the synthetic screen (1600x1000): where app/services/market_screen.py puts the click targets
# Where app/services/market_screen.py aims on these screens (the search box spread narrowed in pull request #7)
SEARCH_BOX = ms.Target(649, 222, 58, 8)
FIRST_RESULT = ms.Target(1065, 285, 169, 20)


# ---------------------------------------------------------------- fakes
class FakeTime:
    """A clock that moves only when slept on, so the waits take no real time."""

    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        """Move the clock forward."""
        self.now += seconds

    def monotonic(self) -> float:
        """The current fake time."""
        return self.now


class FakeScreen:
    """Returns the scripted screens in order, then keeps returning the last one."""

    def __init__(self, screens: list[ms.Img], time: FakeTime, log: list[Any]) -> None:
        self.screens = screens
        self.time = time
        self.log = log
        self.captures = 0
        self.seconds = 0.0  # how long each capture takes

    def __call__(self) -> ms.Img:
        img = self.screens[min(self.captures, len(self.screens) - 1)]
        self.captures += 1
        self.log.append(("capture", self.time.now))
        self.time.sleep(self.seconds)
        return np.ascontiguousarray(img[:, :, ::-1])  # the screenshot is RGB; capture_screen turns it to BGR


class FakeMouse:
    """Records each click with where the cursor was."""

    def __init__(self, log: list[Any]) -> None:
        self.position: tuple[int, int] = (10, 10)
        self.log = log

    def click(self, button: object) -> None:
        """Record a click at the cursor."""
        self.log.append(("click", self.position))


class FakeKeyboard:
    """Records each key, with the modifiers held."""

    def __init__(self, log: list[Any]) -> None:
        self.log = log
        self.modifier = ""

    @contextmanager
    def pressed(self, *keys: object) -> Iterator[None]:
        """Hold modifiers for the keys pressed inside the block."""
        self.modifier = "".join(f"{key}+" for key in keys)
        yield
        self.modifier = ""

    def press(self, key: object) -> None:
        """Record a key, with the modifiers held."""
        self.log.append(("key", f"{self.modifier}{key}"))

    def release(self, key: object) -> None:
        """Releasing is not recorded."""
        pass


class FakeKey:
    """The special keys the module uses, by name."""

    ctrl = "ctrl"
    esc = "esc"


class FakeButton:
    """The mouse button the module uses, by name."""

    left = "left"


class Rig:
    """An automation session with the game focused, and a fake desktop under app/services/auto.py."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, screen_size: tuple[int, int] = (1600, 1000)) -> None:
        self.time = FakeTime()
        self.log: list[Any] = []
        self.desktop = FakeDesktop()
        self.screen = FakeScreen([], self.time, self.log)
        self.titles: list[str] = []  # OCR of the title cells, in order (the last one repeats)
        self.cells: list[str] = []  # OCR of the lot and price cells, in order
        width, height = screen_size
        gui = auto._Gui(
            mouse=FakeMouse(self.log),
            keyboard=FakeKeyboard(self.log),
            key=cast(Any, FakeKey),
            button=cast(Any, FakeButton),
            screenshot=self.screen,
            screen_width=width,
            screen_height=height,
        )
        monkeypatch.setattr(auto, "_gui", gui)
        monkeypatch.setattr(auto, "sleep", self.time.sleep)  # the mouse path's small steps
        monkeypatch.setattr(auto, "monotonic", self.time.monotonic)
        monkeypatch.setattr(auto, "random", lambda: 0.0)  # no extra correction movement
        monkeypatch.setattr(
            auto,
            "_ocr_title",
            lambda cell, language, scale=3: self.titles.pop(0) if len(self.titles) > 1 else self.titles[0],
        )
        monkeypatch.setattr(auto, "_ocr", lambda cell: self.cells.pop(0))
        # One after another, so the cells are given out in the order scripted (test_ocr_cells_* checks the parallel reading)
        monkeypatch.setattr(auto, "_ocr_cells", lambda cells: [auto._ocr(cell) for cell in cells])
        self.page = ""  # text OCR finds left of the market
        monkeypatch.setattr(auto, "_ocr_page", lambda img, language="pt": self.page)
        session = Session(self.desktop, say=lambda text: None, sleep=self.time.sleep, monotonic=self.time.monotonic)
        session.start()
        monkeypatch.setattr(automation, "_current", session)
        self.log.clear()

    def show(self, *screens: ms.Img) -> None:
        """The screens the next captures return, in order; the last one stays."""
        self.screen.screens = list(screens)

    def actions(self) -> list[str]:
        """Clicks and keys, in order (captures left out)."""
        return [event[0] if event[0] == "click" else event[1] for event in self.log if event[0] != "capture"]

    def clicks(self) -> list[tuple[int, int]]:
        """Where each click landed."""
        return [event[1] for event in self.log if event[0] == "click"]

    def capture_times(self) -> list[float]:
        """When each screenshot was taken, in fake seconds."""
        return [event[1] for event in self.log if event[0] == "capture"]


@pytest.fixture(autouse=True)
def _no_debug_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never write debug captures into a developer's real debug folder."""
    # A developer may have it set: tests must not write their captures into the real debug folder
    monkeypatch.delenv(auto.DEBUG_DIR_ENV, raising=False)


# ---------------------------------------------------------------- synthetic screens
BUTTON_BGR = (107, 74, 72)  # the COMPRAR button's colour, as on a real capture


def _screen(market: bool = True, result: bool = False, price_rows: int = 0, no_offer: tuple[int, ...] = ()) -> ms.Img:
    """``no_offer``: the rows (0 first) of a lot nobody sells: "Nenhuma oferta", no COMPRAR button."""
    img = np.zeros((1000, 1600, 3), np.uint8)
    img[:] = PANEL_BGR

    def band(box: ms.Box, bgr: tuple[int, int, int]) -> None:
        img[box.y : box.y + box.h, box.x : box.x + box.w] = bgr

    if market:
        band(ms.Box(800, 200, 531, 657), ms.LIST_BGR)
        if result:
            band(ms.Box(822, 251, 487, 70), RESULT_BGR)
    for i in range(price_rows):
        row = ms.Box(100, 400 + i * 42, 400, 36)
        band(row, ms.ROW_BGR)
        band(ms.Box(row.x + 50, row.y + 6, 60, row.h - 12), (65, 38, 36))  # the lot box
        if i not in no_offer:
            band(ms.Box(row.x + 308, row.y + 7, 72, row.h - 14), BUTTON_BGR)
    return img


EMPTY = _screen()  # market open, no result: before the search runs, or when it finds nothing
RESULT = _screen(result=True)
PANEL = _screen(result=True, price_rows=1)
PANEL_3_LOTS = _screen(result=True, price_rows=3)
PANEL_4_LOTS_LAST_UNSOLD = _screen(result=True, price_rows=4, no_offer=(3,))
PANEL_NO_OFFERS = _screen(result=True, price_rows=4, no_offer=(0, 1, 2, 3))


def _inside(point: tuple[int, int], target: ms.Target, scale: float = 1.0) -> bool:
    """True when ``point`` is within the target's allowed spread, at ``scale``."""
    x, y = point
    return (
        abs(x - target.x * scale) <= target.jitter_x * scale + 1
        and abs(y - target.y * scale) <= target.jitter_y * scale + 1
    )


# ---------------------------------------------------------------- the search
def test_reads_an_equipment_price(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Martelo de Fenrigor"]
    rig.cells = ["990"]

    assert auto.fetch_equipment_price("Martelo de Fenrigor", "pt") == price(990)

    # Click the search box, replace its text with the clipboard, open the first result, close it
    assert rig.actions() == ["click", "ctrl+a", "ctrl+v", "click", "esc"]
    search, result = rig.clicks()
    assert _inside(search, SEARCH_BOX) and _inside(result, FIRST_RESULT)


def test_waits_for_the_search_results(monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows run: 0.75-1 s after the paste the market still showed no result for items on sale
    rig = Rig(monkeypatch)
    rig.show(EMPTY, EMPTY, EMPTY, EMPTY, RESULT, PANEL)
    rig.titles = ["Adagas de graveto"]
    rig.cells = ["1.197"]

    assert auto.fetch_equipment_price("Adagas de graveto", "pt") == price(1197)
    assert rig.actions() == ["click", "ctrl+a", "ctrl+v", "click", "esc"]
    assert _inside(rig.clicks()[1], FIRST_RESULT)


def test_gives_up_when_the_search_finds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY)

    reading = auto.fetch_equipment_price("Mangual", "pt")

    assert reading == Reading(Outcome.NOT_FOUND, note=_(auto.NO_SEARCH_RESULT))
    assert rig.actions() == ["click", "ctrl+a", "ctrl+v"]  # no result clicked, and no Esc (it would close the market)
    times = rig.capture_times()
    after_paste = times[1:]  # the first capture finds the market, before the search
    # One more check is allowed: rounding can leave the clock a hair short of the wait at the last one
    over = after_paste[-1] - after_paste[0] - ReadingOptions().search_wait_seconds
    assert -1e-6 < over < auto.SEARCH_POLL_SECONDS + 1e-6


@pytest.mark.parametrize("screens", [(EMPTY,), (EMPTY, RESULT)], ids=["search", "panel"])
def test_the_waits_count_the_time_the_captures_take(
    monkeypatch: pytest.MonkeyPatch, screens: tuple[ms.Img, ...]
) -> None:
    # On KDE a capture takes about 0.35 s: with only the pauses counted, a wait lasted over twice what was set
    rig = Rig(monkeypatch)
    rig.show(*screens)
    rig.screen.seconds = 0.35

    auto.fetch_equipment_price("Mangual", "pt", ReadingOptions(search_wait_seconds=4, panel_wait_seconds=4))

    waiting = rig.capture_times()[len(screens) :]  # after the captures of the steps before
    ended = waiting[-1] + rig.screen.seconds
    assert 4 <= ended - waiting[0] < 4 + auto.SEARCH_POLL_SECONDS + rig.screen.seconds


@pytest.mark.parametrize("capture", [0.1, 0.35], ids=["fast", "slow"])
def test_the_capture_counts_as_the_wait_before_the_search_click(
    monkeypatch: pytest.MonkeyPatch, capture: float
) -> None:
    # The cursor is left on the search box by the item before: the capture's time is not waited again
    rig = Rig(monkeypatch)
    monkeypatch.setattr(auto, "uniform", lambda low, high: low)
    rig.screen.seconds = capture
    rig.show(EMPTY, RESULT, PANEL, EMPTY, RESULT, PANEL)
    rig.titles = ["Urtiga"]
    rig.cells = ["990", "990"]

    for _item in range(2):
        assert auto.fetch_equipment_price("Urtiga", "pt") == price(990)

    first, pasted = rig.capture_times()[3:5]  # the second item's: before the search, and after the paste
    before_click = max(capture, auto.SEARCH_CLICK_WAIT[0])
    after_click = auto.SEARCH_FOCUS_WAIT[0] + auto.SEARCH_SELECT_WAIT[0] + 0.75
    assert pasted - first == pytest.approx(before_click + after_click)


def test_no_market_on_screen_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(_screen(market=False))

    assert auto.fetch_resource_price("Urtiga", "pt") == Reading(Outcome.NOT_FOUND, note=_(auto.MARKET_NOT_FOUND))
    assert rig.actions() == []


def test_stops_before_the_first_capture_when_the_game_lost_the_focus(monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows run: with the terminal in front, Osso de Chafer was reported as "market not found"
    rig = Rig(monkeypatch)
    rig.show(_screen(market=False))
    rig.desktop.focused = Window(handle=1, title="Administrador: Windows PowerShell")

    with pytest.raises(AutomationAborted, match="lost the focus"):
        auto.fetch_resource_price("Osso de Chafer", "pt")
    assert rig.screen.captures == 0 and rig.actions() == []


def test_price_panel_that_never_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT)

    reading = auto.fetch_equipment_price("Espada de graveto", "pt")

    assert reading == Reading(Outcome.NOT_FOUND, note=_(auto.NO_PRICE_PANEL))
    assert rig.actions() == ["click", "ctrl+a", "ctrl+v", "click"]  # no Esc: no item window to close


@pytest.mark.parametrize(
    ("language", "notice"),
    [
        ("en", "This item is not currently for sale"),
        ("fr", "Cet objet n'est pas en vente actuellement"),
        ("es", "Este objeto no está actualmente en venta"),
    ],
)
def test_item_nobody_is_selling_in_another_language(
    monkeypatch: pytest.MonkeyPatch, language: str, notice: str
) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT)
    read_in: set[str] = set()

    def ocr_page(img: ms.Img, language: str = "pt") -> str:
        read_in.add(language)
        return f"Aclou Mallet\n\n{notice}\n"

    monkeypatch.setattr(auto, "_ocr_page", ocr_page)

    assert auto.fetch_equipment_price("Aclou Mallet", language) == Reading(Outcome.NOT_FOUND, note=_(auto.NOT_FOR_SALE))
    assert read_in == {language}
    assert rig.actions()[-1] == "esc"


def test_item_nobody_is_selling(monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows run: Aclou Mallet's window opened without price rows and was left open
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT)
    rig.page = "Aclou Mallet\n\nEste item não está à venda no momento\n"

    reading = auto.fetch_equipment_price("Aclou Mallet", "pt")

    assert reading == Reading(Outcome.NOT_FOUND, note=_(auto.NOT_FOR_SALE))
    assert rig.actions() == ["click", "ctrl+a", "ctrl+v", "click", "esc"]
    # Two reads of the notice are enough: the whole wait for price rows is not spent
    assert rig.screen.captures == 2 + auto.NOTICE_READS  # market, results, then the notice


def test_a_notice_seen_once_is_not_believed(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, RESULT, PANEL)  # the window says it for a moment, then shows the offers
    pages = iter(["Este item não está à venda no momento"])
    monkeypatch.setattr(auto, "_ocr_page", lambda img, language="pt": next(pages, ""))
    rig.titles = ["Aclou Mallet"]
    rig.cells = ["2.660"]

    assert auto.fetch_equipment_price("Aclou Mallet", "pt") == price(2660)


def test_notice_outside_the_expected_area_is_found_after_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT)
    # Only the whole side of the screen (the full height) has it, e.g. the window was moved
    monkeypatch.setattr(
        auto,
        "_ocr_page",
        lambda img, language="pt": "Este item não está à venda" if img.shape[0] == RESULT.shape[0] else "",
    )

    assert auto.fetch_equipment_price("Aclou Mallet", "pt") == Reading(Outcome.NOT_FOUND, note=_(auto.NOT_FOR_SALE))
    assert rig.actions()[-1] == "esc"


def test_the_title_is_read_in_the_game_language(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    read_in: set[str] = set()

    def ocr_title(cell: ms.Img, language: str, scale: int = 3) -> str:
        read_in.add(language)
        return "Chapeau Pointu"

    monkeypatch.setattr(auto, "_ocr_title", ocr_title)
    rig.cells = ["3.200"]

    assert auto.fetch_equipment_price("Chapeau Pointu", "fr") == price(3200)
    assert read_in == {"fr"}


def test_title_read_again_at_another_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    monkeypatch.setattr(
        auto, "_ocr_title", lambda cell, language, scale=3: "Machado Vôr'Om" if scale == 4 else "Machado Vôr'0Om"
    )
    rig.cells = ["3.200"]

    assert auto.fetch_equipment_price("Machado Vôr'Om", "pt") == price(3200)


def test_stale_result_of_the_previous_search(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fedora run: the list still showed the previous search's result, which was clicked;
    # the panel did not open and the list is empty now, so the search found nothing
    rig = Rig(monkeypatch)
    rig.show(RESULT, RESULT, EMPTY)

    reading = auto.fetch_equipment_price("Mangual", "pt")

    assert reading == Reading(Outcome.NOT_FOUND, note=_(auto.NO_SEARCH_RESULT))
    assert "esc" not in rig.actions()


def test_clicks_follow_the_screen_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    # Screenshots may be larger than the mouse's coordinate space
    rig = Rig(monkeypatch, screen_size=(800, 500))
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Machado de Hemal"]
    rig.cells = ["275"]

    assert auto.fetch_equipment_price("Machado de Hemal", "pt") == price(275)
    search, result = rig.clicks()
    assert _inside(search, SEARCH_BOX, scale=0.5) and _inside(result, FIRST_RESULT, scale=0.5)


@pytest.mark.parametrize(("size", "kept"), [((1600, 1000), True), ((1920, 1080), False)], ids=["same", "changed"])
def test_a_new_screen_size_is_used_from_the_next_session(
    monkeypatch: pytest.MonkeyPatch, size: tuple[int, int], kept: bool
) -> None:
    Rig(monkeypatch, screen_size=(1600, 1000))
    before = auto._gui
    monkeypatch.setattr(auto, "_screen_size", lambda: size)

    auto.refresh_screen_size()

    assert auto._gui is (before if kept else None)  # None: made again, with the new size, at its next use


def test_the_screen_size_is_not_asked_before_the_first_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auto, "_gui", None)
    monkeypatch.setattr(auto, "_screen_size", lambda: pytest.fail("the desktop must not be asked"))
    auto.refresh_screen_size()


# ---------------------------------------------------------------- the item window
def test_another_item_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Astuto maior"]
    rig.cells = ["5.000"]

    reading = auto.fetch_equipment_price("Astuto", "pt")

    assert reading.outcome is Outcome.NOT_FOUND and reading.price is None
    assert "Astuto maior" in (reading.note or "")
    assert rig.actions()[-1] == "esc"  # the window that opened is closed


def test_set_item_title_one_line_higher(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Nív. 1 · Espada", "Boonihime"]  # the plain item's place reads the line under the title
    rig.cells = ["889"]

    assert auto.fetch_equipment_price("Boonihime", "pt") == price(889)


def test_unreadable_equipment_price(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Pá de graveto"]
    rig.cells = ["7"]  # one digit: a misread

    reading = auto.fetch_equipment_price("Pá de graveto", "pt")

    assert reading == Reading(Outcome.NOT_FOUND, note="price unreadable or of one digit")
    assert rig.actions()[-1] == "esc"


def test_resource_lots_are_cross_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL_3_LOTS)
    rig.titles = ["Lã celeste"]
    rig.cells = ["1", "110", "10", "1.187", "100", "19.900"]  # lot, price for each row

    assert auto.fetch_resource_price("Lã celeste", "pt") == price(110)
    assert rig.actions()[-1] == "esc"


def test_a_lot_nobody_sells_is_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    # A real capture after the game update of December 2026: Madeira carcomida, the lot of 1.000
    # shows "Nenhuma oferta". Only the three rows with offers are read; a "1" misread from that
    # text would have made the reading suspicious and lost the price.
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL_4_LOTS_LAST_UNSOLD)
    rig.titles = ["Madeira carcomida"]
    rig.cells = ["1", "1.390", "10", "13.997", "100", "133.333", "1.000", "1"]

    # 1.333,33 per unit: 1.334 to buy
    assert auto.fetch_resource_price("Madeira carcomida", "pt") == Reading(Outcome.PRICE, 1333, rounded_up=1334)
    assert rig.cells == ["1.000", "1"]  # the fourth row was never read


def test_a_resource_with_no_offer_in_any_lot(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL_NO_OFFERS)
    rig.titles = ["Madeira carcomida"]

    reading = auto.fetch_resource_price("Madeira carcomida", "pt")

    assert reading == Reading(Outcome.NOT_FOUND, note=_(auto.NO_OFFERS))
    assert rig.actions()[-1] == "esc"  # the item window is closed


def test_another_resource_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Madeira de freixo"]
    rig.cells = ["1", "76"]

    reading = auto.fetch_resource_price("Madeira de castanheiro", "pt")

    assert reading.outcome is Outcome.NOT_FOUND and "Madeira de freixo" in (reading.note or "")
    assert rig.actions()[-1] == "esc"


def test_correction_movement_stays_inside_the_target(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    monkeypatch.setattr(auto, "random", lambda: 0.9)  # the 20 % case: a small extra movement at the end
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Urtiga"]
    rig.cells = ["1", "87"]

    assert auto.fetch_resource_price("Urtiga", "pt") == price(87)
    search, result = rig.clicks()
    assert _inside(search, ms.Target(SEARCH_BOX.x, SEARCH_BOX.y, SEARCH_BOX.jitter_x + 2, SEARCH_BOX.jitter_y + 2))
    assert _inside(
        result, ms.Target(FIRST_RESULT.x, FIRST_RESULT.y, FIRST_RESULT.jitter_x + 2, FIRST_RESULT.jitter_y + 2)
    )


def test_unreadable_lots(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Óleo de Gergelim"]
    rig.cells = ["", "?"]

    assert auto.fetch_consumable_price("Óleo de Gergelim", "pt") == Reading(
        Outcome.NOT_FOUND, note=_(auto.UNREADABLE_PRICES)
    )


@pytest.mark.parametrize(
    ("fetch", "name"),
    [
        (auto.fetch_rune_price, "Runa Fo"),
        (auto.fetch_soul_price, "Pedra de Alma"),
        (auto.fetch_creature_price, "Rede de Captura"),
    ],
)
def test_runes_soul_stones_and_nets_are_read_by_their_lots(
    monkeypatch: pytest.MonkeyPatch, fetch: Callable[[str, str], Reading], name: str
) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = [name]
    rig.cells = ["10", "900"]  # a lot of 10 for 900: 90 each

    assert fetch(name, "pt") == price(90)


# ---------------------------------------------------------------- OCR in the background
def _ocr_held_until(monkeypatch: pytest.MonkeyPatch, ready: threading.Event) -> list[bool]:
    """The title's OCR ends only once ``ready`` is set; returns whether it was, for each reading."""
    held: list[bool] = []

    def ocr_title(cell: ms.Img, language: str, scale: int = 3) -> str:
        held.append(ready.wait(timeout=5))
        return "Urtiga"

    monkeypatch.setattr(auto, "_ocr_title", ocr_title)
    return held


def test_the_window_closes_and_the_mouse_moves_back_during_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL, EMPTY, RESULT, PANEL)
    rig.cells = ["990", "880"]
    moved = threading.Event()
    held = _ocr_held_until(monkeypatch, moved)
    move, moves = auto.move_mouse_with_randomness, 0

    def counted(target: ms.Target, duration: float) -> None:
        nonlocal moves
        move(target, duration)
        moves += 1
        if moves == 3:  # search box, result, and back to the search box
            assert rig.actions()[-1] == "esc"  # the window was closed before the mouse left
            moved.set()

    monkeypatch.setattr(auto, "move_mouse_with_randomness", counted)

    assert auto.fetch_equipment_price("Urtiga", "pt") == price(990)
    assert held == [True]  # OCR was still running when the mouse got there
    assert rig.actions() == ["click", "ctrl+a", "ctrl+v", "click", "esc"]  # moved there, not clicked
    assert auto._gui is not None
    waiting = auto._gui.mouse.position
    assert _inside(waiting, SEARCH_BOX)

    assert auto.fetch_equipment_price("Urtiga", "pt") == price(880)
    assert rig.clicks()[2] == waiting  # the next item clicks there, without moving again
    assert moves == 5


@pytest.mark.parametrize("at", ["esc", "move"])
def test_an_abort_during_ocr_keeps_the_price_and_stops_at_the_next_item(
    monkeypatch: pytest.MonkeyPatch, at: str
) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles, rig.cells = ["Urtiga"], ["990"]
    game = rig.desktop.focused
    step = "press_esc" if at == "esc" else "move_mouse_with_randomness"
    real = getattr(auto, step)

    def lose_focus(*args: Any, **kwargs: Any) -> None:
        if at == "move" and "esc" not in rig.actions():
            real(*args, **kwargs)
            return
        rig.desktop.focused = Window(handle=99, title="Terminal")
        try:
            real(*args, **kwargs)
        finally:
            rig.desktop.focused = game  # back at once: the run is stopped all the same

    monkeypatch.setattr(auto, step, lose_focus)

    assert auto.fetch_equipment_price("Urtiga", "pt") == price(990)
    sent = rig.actions()
    with pytest.raises(AutomationAborted, match="lost the focus"):
        auto.fetch_equipment_price("Ferro", "pt")
    assert rig.actions() == sent


# ---------------------------------------------------------------- debug output and helpers
def test_debug_output_saves_the_capture_and_the_text(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    folder = tmp_path / "Área de depuração"  # accents
    monkeypatch.setenv(auto.DEBUG_DIR_ENV, str(folder))
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Faca de caça"]
    rig.cells = ["1.199"]

    auto.fetch_equipment_price("Faca de caça", "pt")

    (png,) = folder.glob("*_Faca_de_caca.png")
    image = cv2.imdecode(np.fromfile(png, np.uint8), cv2.IMREAD_COLOR)
    assert image is not None and image.shape == PANEL.shape
    lines = png.with_suffix(".txt").read_text(encoding="utf-8").splitlines()
    assert lines == ["'title' 'Faca de caça'", "'1' '1.199'", repr(price(1199))]


def test_no_debug_output_unless_asked(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY)
    auto.fetch_equipment_price("Mangual", "pt")
    assert list(tmp_path.rglob("*.png")) == []


def test_safe_filename() -> None:
    assert auto.safe_filename("Pá de graveto") == "Pa_de_graveto"
    assert auto.safe_filename("Martelo/Martel: 2") == "Martelo_Martel__2"


def test_title_ocr_falls_back_to_english(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[str] = []

    def image_to_string(img: ms.Img, lang: str = "", config: str = "", timeout: int = 0) -> str:
        used.append(lang)
        return " Urtiga \n"

    monkeypatch.setattr(auto, "_installed_languages", None)
    monkeypatch.setattr(auto, "ask_tesseract", lambda option: "List of available languages (2):\r\neng\r\nosd\r\n")
    monkeypatch.setattr(auto, "image_to_string", image_to_string)

    assert auto._ocr_title(np.zeros((36, 343, 3), np.uint8), "pt") == "Urtiga"
    assert used == ["eng"]


@pytest.mark.parametrize(
    ("language", "tesseract"), [("pt", "por"), ("en", "eng"), ("fr", "fra"), ("es", "spa"), ("de", "deu")]
)
def test_titles_and_notices_are_read_in_the_game_language(
    monkeypatch: pytest.MonkeyPatch, language: str, tesseract: str
) -> None:
    used: list[str] = []

    def image_to_string(img: ms.Img, lang: str = "", config: str = "", timeout: int = 0) -> str:
        used.append(lang)
        return ""

    monkeypatch.setattr(auto, "_installed_languages", ["eng", "por", "fra", "spa", "deu"])
    monkeypatch.setattr(auto, "image_to_string", image_to_string)

    auto._ocr_title(np.zeros((36, 343, 3), np.uint8), language)
    auto._ocr_page(np.zeros((40, 80, 3), np.uint8), language)
    assert used == [tesseract, tesseract]


def test_page_ocr_reads_scattered_text(monkeypatch: pytest.MonkeyPatch) -> None:
    configs: list[str] = []

    def image_to_string(img: ms.Img, lang: str = "", config: str = "", timeout: int = 0) -> str:
        configs.append(config)
        return "Este item"

    monkeypatch.setattr(auto, "_installed_languages", ["por"])
    monkeypatch.setattr(auto, "image_to_string", image_to_string)

    assert auto._ocr_page(np.zeros((40, 80, 3), np.uint8), "pt") == "Este item"
    assert configs == [auto.PAGE_CONFIG]


def test_price_ocr_reads_digits_only(monkeypatch: pytest.MonkeyPatch) -> None:
    configs: list[str] = []

    def image_to_string(img: ms.Img, lang: str = "", config: str = "", timeout: int = 0) -> str:
        configs.append(config)
        return "1.199\n"

    monkeypatch.setattr(auto, "image_to_string", image_to_string)
    monkeypatch.setattr(auto, "digit_count", lambda prepared: 4)

    assert auto._ocr(np.zeros((36, 152, 3), np.uint8)) == "1.199"
    assert configs == [auto.OCR_CONFIG]


# The audit's PRC-01: with no saved price to compare with, "17.500" read as "17" was saved
@pytest.mark.parametrize("read", ["17", "17.50", "117.500", ""])
def test_a_cell_read_with_the_wrong_number_of_digits_is_unreadable(monkeypatch: pytest.MonkeyPatch, read: str) -> None:
    monkeypatch.setattr(auto, "image_to_string", lambda *args, **kwargs: read)
    monkeypatch.setattr(auto, "digit_count", lambda prepared: 5)

    assert parse_amount(auto._ocr(np.zeros((36, 152, 3), np.uint8))) is None


def _five_digits_read_as(rig: Rig, monkeypatch: pytest.MonkeyPatch, ocr: Callable[[ms.Img], str]) -> None:
    """Open an item whose every cell shows five digits, read by the real ``ocr`` from Tesseract's ``rig.cells``."""
    monkeypatch.setattr(auto, "_ocr", ocr)
    monkeypatch.setattr(auto, "image_to_string", lambda *args, **kwargs: rig.cells.pop(0))
    monkeypatch.setattr(auto, "digit_count", lambda prepared: 5)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Urtiga"]


def test_equipment_that_lost_digits_is_not_a_price(monkeypatch: pytest.MonkeyPatch) -> None:
    ocr = auto._ocr
    rig = Rig(monkeypatch)
    _five_digits_read_as(rig, monkeypatch, ocr)
    rig.cells = ["17"]

    assert auto.fetch_equipment_price("Urtiga", "pt") == Reading(Outcome.NOT_FOUND, note=_(auto.ONE_DIGIT_PRICE))


def test_a_lot_that_lost_digits_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    ocr = auto._ocr
    rig = Rig(monkeypatch)
    _five_digits_read_as(rig, monkeypatch, ocr)
    rig.cells = ["1", "17.500"]  # the lot's size lost digits

    assert auto.fetch_resource_price("Urtiga", "pt") == Reading(Outcome.NOT_FOUND, note=_(auto.UNREADABLE_PRICES))


# ---------------------------------------------------------------- the player moves the mouse
class HandOnMouse(FakeMouse):
    """The player's hand moves the cursor away right after the program puts it somewhere."""

    def __init__(self, log: list[Any], away: tuple[int, int], times: int) -> None:
        super().__init__(log)
        self.away = away
        self.left = times  # how many more times the hand takes the cursor away

    def pull(self) -> None:
        """The hand takes the cursor."""
        if self.left > 0:
            self.left -= 1
            self.position = self.away


def _hand(rig: Rig, monkeypatch: pytest.MonkeyPatch, away: tuple[int, int], times: int, spare: int = 0) -> None:
    """The hand pulls the cursor ``away`` after each of ``times`` moves to a target, but the first ``spare``."""
    assert auto._gui is not None
    mouse = HandOnMouse(rig.log, away, times)
    monkeypatch.setattr(auto, "_gui", replace(auto._gui, mouse=cast(Any, mouse)))
    move, moves = auto.move_mouse_with_randomness, 0

    def moved(target: ms.Target, duration: float) -> None:
        nonlocal moves
        move(target, duration)
        moves += 1
        if moves > spare:
            mouse.pull()

    monkeypatch.setattr(auto, "move_mouse_with_randomness", moved)


FAR = (1595, 5)  # where the audit's click landed


def test_a_cursor_moved_away_is_put_back_before_the_click(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    _hand(rig, monkeypatch, FAR, times=auto.CLICK_TRIES - 1)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles, rig.cells = ["Urtiga"], ["990"]

    assert auto.fetch_equipment_price("Urtiga", "pt") == price(990)  # the item is still read
    search, result = rig.clicks()
    assert _inside(search, SEARCH_BOX) and _inside(result, FIRST_RESULT)


@pytest.mark.parametrize(("spare", "sent"), [(0, []), (1, ["click", "ctrl+a", "ctrl+v"])], ids=["search-box", "result"])
def test_nothing_is_clicked_while_the_player_holds_the_mouse(
    monkeypatch: pytest.MonkeyPatch, spare: int, sent: list[str]
) -> None:
    rig = Rig(monkeypatch)
    _hand(rig, monkeypatch, FAR, times=99, spare=spare)
    rig.show(EMPTY, RESULT, PANEL)

    # The item alone is given up, to be typed: the update goes on
    assert auto.fetch_equipment_price("Urtiga", "pt") == Reading(Outcome.NOT_FOUND, note=_(auto.MOUSE_MOVED))
    assert rig.actions() == sent and FAR not in rig.clicks()


def test_a_nudge_within_the_target_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    edge = (
        SEARCH_BOX.x + SEARCH_BOX.jitter_x + auto.POINTER_MARGIN,
        SEARCH_BOX.y - SEARCH_BOX.jitter_y - auto.POINTER_MARGIN,
    )
    _hand(rig, monkeypatch, edge, times=1)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles, rig.cells = ["Urtiga"], ["990"]

    assert auto.fetch_equipment_price("Urtiga", "pt") == price(990)
    assert rig.clicks()[0] == edge  # clicked where it is, not moved back


def test_a_position_reported_late_is_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    # KWin reports the cursor a moment after the program moved it
    rig = Rig(monkeypatch)
    assert auto._gui is not None
    log, time = rig.log, rig.time

    class Late(FakeMouse):
        """Tells where the cursor was 0.1 s ago, as long as it stays there."""

        def __init__(self) -> None:
            self.log = log
            self.real = self.told = (10, 10)
            self.since = 0.0

        @property
        def position(self) -> tuple[int, int]:
            """The cursor as last reported."""
            if time.now - self.since >= 0.1:
                self.told = self.real
            return self.told

        @position.setter
        def position(self, xy: tuple[int, int]) -> None:
            self.real, self.since = xy, time.now

    monkeypatch.setattr(auto, "_gui", replace(auto._gui, mouse=cast(Any, Late())))

    target = ms.Target(600, 400, 20, 10)
    assert auto.click_on(target, duration=(0.4, 0.4))
    (clicked,) = rig.clicks()
    assert _inside(clicked, target)
    assert time.now < 0.4 + 2 * auto.POINTER_WAIT_SECONDS  # not moved a second time


def _too_slow(*args: object, **kwargs: object) -> str:
    """Tesseract hangs."""
    raise auto.OcrTimeout


@pytest.mark.parametrize("step", ["_ocr_title", "_ocr_cells"])
def test_a_hung_ocr_fails_the_item_and_closes_its_window(monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT, PANEL)
    rig.titles = ["Urtiga"]
    monkeypatch.setattr(auto, step, _too_slow)

    assert auto.fetch_resource_price("Urtiga", "pt") == Reading(Outcome.NOT_FOUND, note=_(auto.OCR_TOO_SLOW))
    assert rig.actions()[-1] == "esc"


@pytest.mark.parametrize("wait", [ReadingOptions().panel_wait_seconds, 0], ids=["waiting", "at-the-end"])
def test_a_hung_ocr_of_the_notice_fails_the_item(monkeypatch: pytest.MonkeyPatch, wait: int) -> None:
    rig = Rig(monkeypatch)
    rig.show(EMPTY, RESULT)
    monkeypatch.setattr(auto, "_ocr_page", _too_slow)

    options = ReadingOptions(panel_wait_seconds=wait)

    assert auto.fetch_resource_price("Urtiga", "pt", options) == Reading(Outcome.NOT_FOUND, note=_(auto.OCR_TOO_SLOW))
    assert "esc" not in rig.actions()  # no item window was seen: Esc could close the market


@pytest.mark.skipif(sys.platform == "win32", reason="the fake program is a shell script")
def test_a_tesseract_that_never_answers_is_given_up(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    program = tmp_path / "tesseract"
    program.write_text("#!/bin/sh\nexec sleep 30\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(auto, "OCR_SECONDS", 1)
    monkeypatch.setattr(auto, "_installed_languages", None)

    begun = time.monotonic()
    with pytest.raises(auto.OcrTimeout):
        auto._ocr(np.zeros((36, 152, 3), np.uint8))  # a reading
    with pytest.raises(auto.OcrTimeout):
        auto._ocr_language("pt")  # the list of languages
    assert time.monotonic() - begun < 15


def test_other_ocr_errors_are_not_taken_for_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> str:
        raise TesseractError(1, "bad data")

    monkeypatch.setattr(auto, "image_to_string", fail)
    with pytest.raises(TesseractError):
        auto._ocr(np.zeros((36, 152, 3), np.uint8))


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows opens a console window")
def test_asking_tesseract_opens_no_console_window(monkeypatch: pytest.MonkeyPatch) -> None:
    flags: list[int] = []

    def run(command: list[str], *, creationflags: int = 0, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        flags.append(creationflags)
        return subprocess.CompletedProcess(command, 0, b"tesseract v5")

    monkeypatch.setattr(subprocess, "run", run)

    assert auto.ask_tesseract("--version") == "tesseract v5"
    assert flags == [0x08000000]  # CREATE_NO_WINDOW


def test_ocr_cells_reads_in_parallel_and_keeps_the_order(monkeypatch: pytest.MonkeyPatch) -> None:
    cells = [np.full((4, 4, 3), value, np.uint8) for value in range(6)]
    started = threading.Barrier(len(cells), timeout=5)  # breaks unless every cell is being read at once

    def ocr(cell: ms.Img) -> str:
        value = int(cell[0, 0, 0])
        started.wait()
        time.sleep(0.01 * (len(cells) - value))  # the first cells end last
        return str(value)

    monkeypatch.setattr(auto, "_ocr", ocr)

    assert auto._ocr_cells(cells) == ["0", "1", "2", "3", "4", "5"]


def test_ocr_cells_of_no_cell_reads_nothing() -> None:
    assert auto._ocr_cells([]) == []


def test_capture_turns_the_screenshot_to_bgr(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)
    rig.show(PANEL)
    assert np.array_equal(auto.capture_screen(), PANEL)


# ---------------------------------------------------------------- real captures, when present
REPLAY = REPOSITORY_ROOT / "screenshots" / "replay"
CAPTURES = sorted(REPLAY.glob("*/*.png")) if REPLAY.is_dir() else []


@pytest.mark.skipif(not CAPTURES, reason="debug captures not present (git-ignored)")
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract not installed")
@pytest.mark.parametrize("path", CAPTURES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_replay_owner_capture(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    """The whole flow on a capture the game really showed: the same reading as in the run."""
    ocr, ocr_cells, ocr_title, ocr_page = auto._ocr, auto._ocr_cells, auto._ocr_title, auto._ocr_page
    rig = Rig(monkeypatch)
    monkeypatch.setattr(auto, "_ocr", ocr)
    monkeypatch.setattr(auto, "_ocr_cells", ocr_cells)
    monkeypatch.setattr(auto, "_ocr_title", ocr_title)
    monkeypatch.setattr(auto, "_ocr_page", ocr_page)
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)  # imread fails on accented paths
    assert image is not None, path
    rig.show(np.asarray(image, dtype=np.uint8))
    name = path.stem.partition("_")[2].replace("_", " ")  # "20261207-070958_Martelo_de_Fenrigor"; accents are lost
    recorded = path.with_suffix(".txt").read_text(encoding="utf-8").splitlines()[-1]

    assert repr(game_readers("pt", ReadingOptions())[path.parent.name](name)) == recorded
