"""The window: the ranking, best item first, the resources tab, typing prices, and the choices at
the top and in the menu bar."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import json
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import requests
import shiboken6
from fakes import (
    CLOSE,
    NOW,
    OPEN,
    SERVER,
    TYPED_PRICES,
    App,
    numbers_in,
    pseudo_language,
    translate_to,
    ts,
)
from pyperclip import PyperclipException
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFocusEvent, QHelpEvent, QKeySequence, QPalette, QStandardItemModel
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from app.controllers import recipes
from app.controllers import servers as server_controller
from app.controllers import settings as settings_controller
from app.controllers.refresh import PriceRequest
from app.models import i18n, price_book
from app.models.config import (
    API_COOLDOWN_HOURS,
    NotificationOptions,
    NotificationSettings,
    ReadingOptions,
    TabChoices,
    Thresholds,
    load_config,
    saved_interface_language,
)
from app.models.game_items import GameItems
from app.models.io_utils import DataFileWriteError, save_by_id
from app.models.languages import LANGUAGES
from app.models.numbers import format_decimal, format_kamas, group_thousands
from app.models.path_utils import (
    get_game_items_path,
    get_item_prices_path,
    get_resource_prices_path,
    get_state_path,
)
from app.models.price_book import PriceBook
from app.models.pricing import Valuation
from app.models.profession import Profession, Ranking, Row
from app.models.professions import ALL_PROFESSIONS
from app.models.ranking import SORTS, sort_named
from app.services import clipboard, desktop_entry
from app.services.game_api import ApiError
from app.services.item_icons import PNG_SIGNATURE, icon_path
from app.services.new_version import DOWNLOAD_PAGE
from app.views import icons, qt_texts, theme
from app.views import package_entries as package_entries_module
from app.views import settings_dialog as settings_dialog_module
from app.views import window as window_module
from app.views.item_icons import IconLoader, reset_icon_loader
from app.views.market_tab import MarketTab
from app.views.preferences_dialog import PreferencesDialog
from app.views.price_dialogs import PriceDialog, PriceField, PriceListDialog, ResourcePriceDialog
from app.views.ranking_table import (
    COST,
    COST_AGE,
    LEVEL,
    MISSING,
    NAME,
    PRICE,
    PRICE_AGE,
    PROFIT,
    ROI,
    SORT_COLUMNS,
    RankingTable,
)
from app.views.settings_choice import ChosenSettings
from app.views.settings_dialog import (
    NOTIFICATIONS_TAB,
    READING_TAB,
    THRESHOLDS_TAB,
    SettingsDialog,
)
from app.views.startup import program_icon
from app.views.texts import missing_inputs
from app.views.tips_dialog import TipsDialog, tips
from app.views.update_questions import how_prices_come
from app.views.window import RankingWindow
from app.views.window_lock import lock_single_window

RANKED, INCOMPLETE, UNKNOWN = (
    "Ranking",
    "Incomplete calculation (not ranked)",
    "Unknown level (not ranked, not filtered by level)",
)

# name: (level, price, manufacturing cost), as in test_ranking_characterization.py: every sort differs
ITEMS = {"A": (10, 1000, 400), "B": (20, 500, 450), "C": (30, 300, 600), "D": (25, 2000, 1000)}


def test_a_second_window_does_not_get_the_lock_until_the_first_lets_it_go(tmp_path: Path) -> None:
    path = tmp_path / "dofus-profits.lock"
    first = lock_single_window(path)
    assert first is not None
    assert lock_single_window(path) is None  # the first window still holds it
    first.unlock()  # what closing it does
    assert lock_single_window(path) is not None


def test_the_program_icon_is_found_and_read(qt: QApplication) -> None:
    icon = program_icon()
    assert not icon.isNull()
    assert icon.availableSizes()[0].width() == 256


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with the smith's items: complete, incomplete and of unknown level."""
    app = App(monkeypatch)
    recipes = {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()}
    recipes["E"] = {"level": 15, "recipe": {"Ferro": 100}}  # no price: incomplete
    recipes["F"] = {"recipe": {"Ferro": 100}}  # typed by the user, no level
    app.write_recipes("smith", recipes)
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(1)}})
    items = {n: {"price": price, "time_updated": ts(1)} for n, (_, price, _) in ITEMS.items()}
    items["E"] = {}
    items["F"] = {"price": 500, "time_updated": ts(1)}
    app.write_items("smith", items)
    app.write_items("tailor", {"Chapéu": {"price": 700, "time_updated": ts(1)}})
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10}}})
    return app


@pytest.fixture(autouse=True)
def copied(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names the window puts on the clipboard. The real clipboard is never touched."""
    names: list[str] = []
    monkeypatch.setattr(clipboard, "copy", names.append)
    return names


def _window(app: App) -> RankingWindow:
    """The window on the test server."""
    return RankingWindow(app.config)


def _choose_sort(window: RankingWindow, sort_id: str) -> None:
    """Profit, level, ROI and manufacturing cost by their column's header (one click); the rest in the box."""
    columns = {sort: column for column, sort in SORT_COLUMNS.items()}
    if sort_id in columns:
        window.tab.sort_by_column(columns[sort_id])
        if window.tab.turned_around():  # it was sorted by that column already: once more, best on top
            window.tab.sort_by_column(columns[sort_id])
    else:
        window.tab.sort.setCurrentIndex(window.tab.sort.findData(sort_id))
    assert window.tab.chosen_sort().id == sort_id


# ---------------------------------------------------------------- the ranking, best first
# A row as the window shows it: (name, level, price, manufacturing cost, profit, ROI, what is missing)
Shown = tuple[str, int | None, int | None, int | None, int | None, str | None, list[str]]


def _every_kind_of_row(app: App) -> None:
    """Besides the fixture's items: a missing ingredient price, a suspicious reading and a
    price without a recipe."""
    recipes = {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()}
    recipes |= {
        "E": {"level": 15, "recipe": {"Ferro": 100}},
        "F": {"recipe": {"Ferro": 100}},
        "G": {"level": 12, "recipe": {"Ferro": 1, "Ouro": 2}},
        "H": {"level": 22, "recipe": {"Ferro": 3}},
    }
    app.write_recipes("smith", recipes)
    items: dict[str, Any] = {n: {"price": price, "time_updated": ts(1)} for n, (_, price, _) in ITEMS.items()}
    items |= {
        "E": {},
        "F": {"price": 500, "time_updated": ts(1)},
        "G": {"price": 90, "time_updated": ts(1)},
        "H": {"price": 80, "time_updated": ts(2), "suspicious_reading": ts(1)},
        "Sem receita": {"price": 70, "time_updated": ts(1)},
    }
    app.write_items("smith", items)


def _number(text: str) -> int | None:
    """A number as the window shows it, back to an int; None when unknown or incomplete."""
    return None if text in ("unknown", "incomplete") else int(text.removesuffix("\u00a0₭").replace(",", ""))


def _window_rows(window: RankingWindow) -> dict[str, list[Shown]]:
    """The window's rows, by group title."""
    groups: dict[str, list[Shown]] = {}
    for i in range(window.tab.table.topLevelItemCount()):
        header = window.tab.table.topLevelItem(i)
        assert header is not None
        rows: list[Shown] = []
        for j in range(header.childCount()):
            child = header.child(j)
            assert child is not None
            name, level, price, cost, profit, roi, missing = (
                child.text(c) for c in (NAME, LEVEL, PRICE, COST, PROFIT, ROI, MISSING)
            )
            rows.append(
                (
                    name,
                    _number(level),
                    _number(price),
                    _number(cost),
                    _number(profit),
                    roi or None,
                    missing.split(", ") if missing else [],
                )
            )
        groups[header.text(NAME).rsplit(" (", 1)[0]] = rows
    return groups


def _model_rows(sort_id: str, answer: str) -> dict[str, list[Shown]]:
    """The smith's ranking as ``Profession.ranking`` gives it (a level range "first-last", or the
    player's level for the XP sorts), as the window must show it."""
    sort = sort_named(sort_id)
    if "-" in answer:
        first, last = map(int, answer.split("-"))
        ranking = Profession.load(SERVER, "smith", GameItems.load("pt")).ranking(sort, levels=(first, last))
    else:
        ranking = Profession.load(SERVER, "smith", GameItems.load("pt")).ranking(sort, user_level=int(answer))

    def rows(listed: list[Row]) -> list[Shown]:
        shown = []
        for row in listed:
            v = row.valuation
            roi = None if v.roi is None else f"{format_decimal(v.roi, 2)}%"
            shown.append((f"[{row.name}]", row.level, v.price, v.manufacturing_cost, v.profit, roi, missing_inputs(v)))
        return shown

    groups = {
        RANKED: rows(ranking.ranked),
        INCOMPLETE: rows(ranking.incomplete),
        UNKNOWN: rows(ranking.unknown_level),
    }
    return {title: shown for title, shown in groups.items() if shown}


CASES = [(sort.id, answer) for sort in SORTS if not sort.uses_xp for answer in ("1-200", "10-25", "26-200", "12-12")]
CASES += [(sort.id, answer) for sort in SORTS if sort.uses_xp for answer in ("30", "20", "12")]


@pytest.mark.parametrize("sort_id, answer", CASES)
def test_every_sort_and_filter_shows_the_ranking_best_first(
    qt: QApplication, app: App, sort_id: str, answer: str
) -> None:
    _every_kind_of_row(app)

    window = _window(app)
    _choose_sort(window, sort_id)
    if "-" in answer:
        first, last = map(int, answer.split("-"))
        window.tab.first_level.setValue(first)
        window.tab.last_level.setValue(last)
    else:
        window.tab.user_level.setValue(int(answer))

    assert _window_rows(window) == _model_rows(sort_id, answer)


# ---------------------------------------------------------------- sorting by the column headers
def _click_header(window: RankingWindow, column: int) -> None:
    """A real click on the header, so Qt's own handling of the sort arrow takes part."""
    header = window.tab.table.header()
    x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))


def _arrow(window: RankingWindow) -> tuple[int, Qt.SortOrder] | None:
    """The column and direction of the ranking header's sort arrow, or None when it shows none."""
    header = window.tab.table.header()
    section = header.sortIndicatorSection()
    return None if section < 0 or section >= header.count() else (section, header.sortIndicatorOrder())


@pytest.fixture
def shown_window(qt: QApplication, app: App) -> Iterator[RankingWindow]:
    """A window on screen, with every kind of row: its headers can be clicked."""
    _every_kind_of_row(app)
    window = _window(app)
    window.resize(1100, 500)
    window.show()  # the header needs a size to be clicked
    yield window
    window.close()


def test_the_window_opens_sorted_by_profit_best_on_top(shown_window: RankingWindow) -> None:
    window = shown_window
    assert window.tab.sort.currentIndex() == -1 and window.tab.sort.currentText() == ""  # empty: sorted by a header
    assert [window.tab.sort.itemData(i) for i in range(window.tab.sort.count())] == [
        "min_price_or_cost",
        "cost_per_xp",
        "profit_per_xp",
    ]  # the others: the headers
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def test_clicking_the_header_again_turns_the_ranking_around(shown_window: RankingWindow) -> None:
    window = shown_window
    others = {title: rows for title, rows in window.tab.table.shown().items() if title != RANKED}

    _click_header(window, PROFIT)
    assert window.tab.table.shown()[RANKED] == ["C", "B", "A", "D"]  # worst on top
    assert {
        title: rows for title, rows in window.tab.table.shown().items() if title != RANKED
    } == others  # as they were
    assert _arrow(window) == (PROFIT, Qt.SortOrder.AscendingOrder)

    _click_header(window, PROFIT)
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def _ranked_values(window: RankingWindow, column: int) -> list[float]:
    """The numbers of one column in the ranked group, top to bottom, as Portuguese writes them
    ("1,000 ₭" -> 1000, "8.89%" -> 8.89)."""
    header = window.tab.table.topLevelItem(0)
    assert header is not None and header.text(NAME).startswith(RANKED)
    rows = [header.child(i) for i in range(header.childCount())]
    return [
        float(row.text(column).replace(",", "").replace("%", "").removesuffix("\u00a0₭"))
        for row in rows
        if row is not None
    ]


@pytest.mark.parametrize(
    "column, best_first, order",
    [
        (LEVEL, True, Qt.SortOrder.DescendingOrder),  # highest level on top
        (PRICE, True, Qt.SortOrder.DescendingOrder),  # highest price on top
        (ROI, True, Qt.SortOrder.DescendingOrder),
        (COST, False, Qt.SortOrder.AscendingOrder),  # cheapest on top
    ],
)
def test_another_header_sorts_by_it_best_on_top_first(
    shown_window: RankingWindow, column: int, best_first: bool, order: Qt.SortOrder
) -> None:
    window = shown_window
    _click_header(window, PROFIT)  # turned around: another column starts best on top all the same

    _click_header(window, column)
    values = _ranked_values(window, column)
    assert len(values) >= 4 and values == sorted(values, reverse=best_first)
    assert _arrow(window) == (column, order) and not window.tab.turned_around()
    first = window.tab.table.shown()[RANKED]

    _click_header(window, column)
    assert window.tab.table.shown()[RANKED] == list(reversed(first))
    assert _arrow(window) == (column, Qt.SortOrder.AscendingOrder if best_first else Qt.SortOrder.DescendingOrder)


def test_the_item_header_sorts_by_name(shown_window: RankingWindow) -> None:
    window = shown_window

    _click_header(window, NAME)
    first = window.tab.table.shown()[RANKED]
    assert first == sorted(first) and len(first) > 4  # every item has a name: all ranked
    assert _arrow(window) == (NAME, Qt.SortOrder.AscendingOrder)

    _click_header(window, NAME)
    assert window.tab.table.shown()[RANKED] == list(reversed(first))
    assert _arrow(window) == (NAME, Qt.SortOrder.DescendingOrder)


def test_a_header_without_a_sort_changes_nothing(shown_window: RankingWindow) -> None:
    window = shown_window
    for column in (MISSING,):
        _click_header(window, column)

        assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
        assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)  # Qt moved it: put back


def test_the_box_and_the_headers_take_turns(shown_window: RankingWindow) -> None:
    window = shown_window  # sorted by profit, best on top

    window.tab.sort.setCurrentIndex(window.tab.sort.findData("min_price_or_cost"))
    assert _arrow(window) is None and not window.tab.turned_around()
    assert window.tab.chosen_sort().id == "min_price_or_cost" and window.tab.sort.currentText().startswith("min(")

    _click_header(window, PROFIT)  # back to the headers: a first click, so best on top, not turned around
    assert window.tab.sort.currentIndex() == -1  # the box empty again
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def _pick(window: RankingWindow, sort_id: str) -> None:
    """The user chooses an entry of the box, as Qt reports it: the index changes (if it does), then
    ``activated``, which comes also when the entry was already chosen."""
    index = window.tab.sort.findData(sort_id)
    window.tab.sort.setCurrentIndex(index)
    window.tab.sort.activated.emit(index)


def test_choosing_the_box_entry_again_turns_the_ranking_around(shown_window: RankingWindow) -> None:
    window = shown_window
    _pick(window, "min_price_or_cost")
    best_on_top = window.tab.table.shown()[RANKED]
    others = {title: rows for title, rows in window.tab.table.shown().items() if title != RANKED}
    assert len(best_on_top) > 1 and not window.tab.turned_around()

    _pick(window, "min_price_or_cost")
    assert window.tab.table.shown()[RANKED] == list(reversed(best_on_top))
    assert {title: rows for title, rows in window.tab.table.shown().items() if title != RANKED} == others
    assert window.tab.sort.currentText().endswith(" (reversed)") and _arrow(window) is None

    _pick(window, "min_price_or_cost")
    assert window.tab.table.shown()[RANKED] == best_on_top
    assert not window.tab.sort.currentText().endswith(" (reversed)")


def test_another_box_entry_or_a_header_starts_best_on_top(shown_window: RankingWindow) -> None:
    window = shown_window
    window.tab.user_level.setValue(30)
    _pick(window, "min_price_or_cost")
    _pick(window, "min_price_or_cost")  # turned around

    _pick(window, "cost_per_xp")  # another entry: best on top, and no entry says it is turned
    assert not window.tab.turned_around()
    assert [window.tab.sort.itemText(i) for i in range(window.tab.sort.count())] == [
        "min(Price, Manufacturing cost)",
        "Manufacturing cost/XP",
        "Profit/XP",
    ]

    _pick(window, "cost_per_xp")  # turned around again
    _click_header(window, PROFIT)  # a header: best on top, the box empty
    assert not window.tab.turned_around() and window.tab.sort.currentIndex() == -1
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]

    _pick(window, "cost_per_xp")  # back to the box after a header: a first choice, so best on top
    assert not window.tab.turned_around()


def test_the_level_range_filters(qt: QApplication, app: App) -> None:
    window = _window(app)
    _choose_sort(window, "level")

    window.tab.first_level.setValue(15)
    window.tab.last_level.setValue(25)

    assert window.tab.table.shown()[RANKED] == ["D", "B", "E"]  # highest level first; E has a level but no price


def test_a_backwards_range_is_refused(qt: QApplication, app: App) -> None:
    window = _window(app)
    _choose_sort(window, "level")

    window.tab.first_level.setValue(25)
    window.tab.last_level.setValue(15)

    assert window.tab.table.shown() == {}  # nothing ranked until the range is valid
    assert "Invalid level range" in window.statusBar().currentMessage()

    window.tab.last_level.setValue(30)

    assert window.tab.table.shown()[RANKED] == ["C", "D"]
    assert window.tab.first_level.property("tone") is None  # no longer in the loss colour


def test_xp_sorts_ask_for_the_profession_level_instead_of_a_range(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.show()

    _choose_sort(window, "cost_per_xp")
    assert window.tab.user_level.isVisible() and not window.tab.first_level.isVisible()

    _choose_sort(window, "profit")
    assert window.tab.first_level.isVisible() and not window.tab.user_level.isVisible()
    window.close()


def test_incomplete_items_say_what_is_missing(qt: QApplication, app: App) -> None:
    window = _window(app)

    header = window.tab.table.topLevelItem(1)
    assert header is not None and header.text(0).startswith(INCOMPLETE)
    row = header.child(0)
    assert row is not None
    assert (row.text(NAME), row.text(PROFIT), row.text(MISSING)) == ("[E]", "incomplete", "price")


def test_changing_profession_or_server_loads_its_files(qt: QApplication, app: App) -> None:
    app.config.servers = [SERVER, "outro"]
    window = _window(app)
    window.tab.every_item.setChecked(False)  # only the items with a price

    window.tab.profession.setCurrentIndex(1)
    assert window.tab.table.shown() == {RANKED: ["Chapéu"]}

    window.server.setCurrentIndex(1)  # nothing stored for that server yet
    assert window.tab.table.shown() == {}


def test_all_professions_ranks_every_professions_items_together(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.tab.every_item.setChecked(False)  # only the items with a price

    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    assert window.tab.profession.currentText() == "All professions"
    shown = window.tab.table.shown()
    assert "Chapéu" in shown[RANKED] and "A" in shown[RANKED]  # the tailor's and the smith's
    assert shown[INCOMPLETE] == ["E"]


def test_one_profession_counts_an_ingredient_another_one_manufactures_at_the_cheaper(
    qt: QApplication, app: App
) -> None:
    # The README's manufacturing cost rule: it does not take "All professions"
    app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Placa": 1}}})
    app.write_recipes("tailor", {"Placa": {"level": 5, "recipe": {"Ferro": 100}}})
    prices = {"Ferro": 1, "Placa": 500}
    app.write_resources({name: {"price": price, "time_updated": ts(1)} for name, price in prices.items()})
    window = _window(app)
    assert window.tab.profession.currentData() == "smith"

    def cost() -> str:
        ranked = window.tab.table.topLevelItem(0)
        assert ranked is not None
        row = ranked.child(0)
        assert row is not None and row.text(NAME) == "[A]"
        return row.text(COST)

    window.recursive.setChecked(True)
    assert cost() == "100\u00a0₭ ⚒"  # manufactured by the tailor, rather than bought for 500
    window.recursive.setChecked(False)
    assert cost() == "500\u00a0₭"


def _xp_entries_enabled(window: RankingWindow) -> list[bool]:
    """Whether each XP sort's entry of the box can be chosen."""
    model = window.tab.sort.model()
    assert isinstance(model, QStandardItemModel)
    return [model.item(window.tab.sort.findData(sort.id)).isEnabled() for sort in SORTS if sort.uses_xp]


def test_all_professions_turns_the_xp_sorts_off(qt: QApplication, app: App) -> None:
    window = _window(app)
    _choose_sort(window, "cost_per_xp")

    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    assert _xp_entries_enabled(window) == [False, False]
    assert window.tab.chosen_sort().id == "profit"  # back to the ranking by profit
    assert window.tab.first_level.isVisibleTo(window) and not window.tab.user_level.isVisibleTo(window)

    window.tab.profession.setCurrentIndex(window.tab.profession.findData("tailor"))
    assert _xp_entries_enabled(window) == [True, True]


def test_an_opened_box_shows_every_entry(qt: QApplication, app: App) -> None:
    theme.apply(qt, "dark", 100)
    window = _window(app)
    window.show()
    for box in (window.tab.sort, window.tab.profession, window.server):
        box.setFocus()  # as a click does: the list used to come out too short only then
        qt.processEvents()
        box.showPopup()
        qt.processEvents()
        bar = box.view().verticalScrollBar()
        hidden = bar.maximum() - bar.minimum()
        box.hidePopup()
        assert hidden == 0  # nothing left to scroll to


def test_all_professions_is_offered_only_with_more_than_one(qt: QApplication, app: App) -> None:
    app.config.professions = ["smith"]

    window = _window(app)

    assert window.tab.profession.findData(ALL_PROFESSIONS) == -1
    # The smith manufactures no resource: its ingredients are listed with All professions
    resources = window.pages["resources"].profession
    assert [resources.itemData(i) for i in range(resources.count())] == [ALL_PROFESSIONS]


def test_a_broken_data_file_is_reported_and_left_alone(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "smith")
    path.write_text("{not json", encoding="utf-8")

    window = _window(app)

    assert window.tab.table.shown() == {RANKED: ["Chapéu"]}  # the tailor's: only the smith's are not shown
    assert "Error in a data file" in window.statusBar().currentMessage()
    # Which file, the problem, and what to do about it
    lines = window.log.toPlainText().splitlines()
    assert lines[0] == "Error in a data file. The data was not loaded, and the file below was not changed."
    assert lines[1] == f"File: {path}" and lines[2].startswith("Problem: ")
    assert lines[3] == "Fix the file, or put back a copy of it if you kept one."
    assert path.read_text(encoding="utf-8") == "{not json"


def test_without_professions_the_window_says_so(qt: QApplication, app: App) -> None:
    app.config.professions = []

    window = _window(app)

    assert window.tab.table.shown() == {}
    assert "No server or profession" in window.statusBar().currentMessage()


# ---------------------------------------------------------------- the resources tab
RESOURCES = {
    "Madeira": {"price": 50, "time_updated": ts(1)},
    "Couro": {},  # never priced
    "Ferro": {"price": 100, "time_updated": ts(1)},
    "Lã": {"price": 50, "time_updated": ts(1)},  # the same price as Madeira, later in the file
}
BOUGHT = "Ingredients nobody manufactures (bought)"


def _resource_tab(window: RankingWindow) -> MarketTab:
    """The Resources tab."""
    return window.pages["resources"]


def _bought(window: RankingWindow) -> list[tuple[str, str]]:
    """The ingredients bought the Resources tab lists, top to bottom: (name, price), as shown."""
    return [(name, price.removesuffix("\u00a0₭")) for name, _level, price in _resource_tab(window).table.bought_shown()]


@pytest.mark.parametrize("by_price", [False, True], ids=["by name", "by price"])
def test_the_resources_tab_lists_the_ingredients_bought(qt: QApplication, app: App, by_price: bool) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)  # from A
    if by_price:
        _resource_tab(window).sort_by_column(PRICE)  # the dearest first
        _resource_tab(window).sort_by_column(PRICE)  # again: the cheapest first

    shown = _bought(window)

    if by_price:  # cheapest first, ties by name, unknown last
        assert shown == [("Lã", "50"), ("Madeira", "50"), ("Ferro", "100"), ("Couro", "unknown")]
    else:
        assert [name for name, _ in shown] == ["Couro", "Ferro", "Lã", "Madeira"]


def test_resources_of_one_name_are_listed_with_their_level(qt: QApplication, app: App) -> None:
    high = app.add_item("Pá", "resources", level=40)
    low = app.add_item("Pá", "resources", level=5)
    app.write_resources(
        {
            "Ferro": {"price": 1, "time_updated": ts(1)},
            high: {"price": 7, "time_updated": ts(1)},
            low: {"price": 7, "time_updated": ts(1)},
        }
    )
    window = _window(app)

    shown = _bought(window)

    assert shown == [("Ferro", "1"), ("Pá (level 5)", "7"), ("Pá (level 40)", "7")]  # one name: by level


def test_names_are_sorted_ignoring_case_and_accents(qt: QApplication, app: App) -> None:
    names = ["ferro", "Água", "Couro", "Ébano", "asa", "Zinco"]
    app.write_resources({name: {} for name in names})
    window = _window(app)
    _resource_tab(window).every_item.setChecked(False)  # those with a price record

    shown = _bought(window)

    assert [name for name, _ in shown] == ["Água", "asa", "Couro", "Ébano", "ferro", "Zinco"]
    _resource_tab(window).sort_by_column(NAME)  # from A
    assert [name for name, _ in _bought(window)] == ["Água", "asa", "Couro", "Ébano", "ferro", "Zinco"]
    _resource_tab(window).sort_by_column(NAME)  # again: from Z
    assert [name for name, _ in _bought(window)] == ["Zinco", "ferro", "Ébano", "Couro", "asa", "Água"]


def test_the_ingredients_bought_follow_the_price_header(qt: QApplication, app: App) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    page = _resource_tab(window)

    page.sort_by_column(PRICE)  # the dearest first, ties still by name
    assert _bought(window) == [("Ferro", "100"), ("Lã", "50"), ("Madeira", "50"), ("Couro", "unknown")]

    page.sort_by_column(PRICE)  # again: the cheapest first, unknown still last
    assert _bought(window) == [("Lã", "50"), ("Madeira", "50"), ("Ferro", "100"), ("Couro", "unknown")]

    page.sort_by_column(PROFIT)  # a sort the ingredients have no value for: from A
    assert [name for name, _ in _bought(window)] == ["Couro", "Ferro", "Lã", "Madeira"]


def test_the_tabs_list_each_kind_of_item(qt: QApplication, app: App) -> None:
    window = _window(app)

    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == ["Equipment", "Consumables", "Resources"]
    assert window.tab is window.pages["equipment"]
    assert _bought(window) == [("Ferro", "1")]
    header = _resource_tab(window).table.headerItem()
    assert header is not None and header.text(PRICE) == "Price"  # the price of what is manufactured and of the rest


def test_the_resources_tab_is_read_again_with_the_rest(qt: QApplication, app: App) -> None:
    window = _window(app)
    assert _bought(window) == [("Ferro", "1")]

    app.write_resources(RESOURCES)
    window.load_data()

    assert len(_bought(window)) == 4


def test_prices_typed_in_the_dialog_show_in_the_resources_tab(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(app)

    def type_and_close(dialog: PriceDialog) -> int:
        dialog.fields[1].edit.setText("7")  # Ferro, the first ingredient
        dialog.reject()  # closing saves it
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_and_close)
    _select(window, "A")
    window.tab.edit_prices.click()

    assert _bought(window) == [("Ferro", "7")]


def test_names_are_shown_in_brackets(qt: QApplication, app: App) -> None:
    window = _window(app)

    ranked = window.tab.table.topLevelItem(0)
    assert ranked is not None and ranked.text(NAME) == "Ranking (4)"  # a group's title has none
    assert [child.text(NAME) for child in (ranked.child(i) for i in range(4)) if child is not None] == [
        "[D]",
        "[A]",
        "[B]",
        "[C]",
    ]
    assert [row.text(NAME) for row in _table_rows(_resource_tab(window).table)] == ["[Ferro]"]


def test_the_ingredients_bought_follow_the_level_header(qt: QApplication, app: App) -> None:
    for name, level in (("Prata", 20), ("Cobre", 5), ("Ouro", 20)):
        app.add_item(name, "resources", level=level)
    app.write_resources({name: {"price": 1, "time_updated": ts(1)} for name in ("Ferro", "Prata", "Cobre", "Ouro")})
    window = _window(app)
    page = _resource_tab(window)
    assert [level for _, level, _ in page.table.bought_shown()] == ["5", "unknown", "20", "20"]  # from A

    page.sort_by_column(LEVEL)  # the highest on top, as the items
    assert [name for name, _ in _bought(window)] == ["Ouro", "Prata", "Cobre", "Ferro"]  # one level: from A
    assert [level for _, level, _ in page.table.bought_shown()] == ["20", "20", "5", "unknown"]  # unknown last

    page.sort_by_column(LEVEL)  # again: the lowest on top
    assert [name for name, _ in _bought(window)] == ["Cobre", "Ouro", "Prata", "Ferro"]  # unknown still last

    page.first_level.setValue(10)  # the range leaves out the known levels outside it, not the unknown
    assert [name for name, _ in _bought(window)] == ["Ouro", "Prata", "Ferro"]


def test_every_item_lists_the_recipes_ingredients_without_a_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10, "Linho": 3}}})
    app.write_recipes("jeweller", {"Anel": {"level": 1, "recipe": {"Ouro": 1}}})  # a profession not chosen
    before = get_resource_prices_path(SERVER).read_bytes()
    window = _window(app)
    page = _resource_tab(window)
    page.every_item.setChecked(False)
    assert _bought(window) == [("Ferro", "1")]

    page.every_item.setChecked(True)

    # Each once: Ferro has a record and is an ingredient too; the jeweller is not one of the professions
    assert _bought(window) == [("Ferro", "1"), ("Linho", "unknown")]
    page.sort_by_column(PRICE)  # the dearest first: unknown prices still last
    assert [name for name, _ in _bought(window)] == ["Ferro", "Linho"]
    page.item_search.setText("lin")
    assert [row.text(NAME) for row in _table_rows(page.table) if not row.isHidden()] == ["[Linho]"]

    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10, "Linho": 3, "Prata": 1}}})
    window.load_data()  # the recipes are read again with the rest
    page.item_search.clear()
    assert [name for name, _ in _bought(window)] == ["Ferro", "Linho", "Prata"]

    page.every_item.setChecked(False)
    assert _bought(window) == [("Ferro", "1")]
    assert get_resource_prices_path(SERVER).read_bytes() == before  # listing writes nothing


def test_show_only_manufacturable_hides_the_ingredients_bought(qt: QApplication, app: App) -> None:
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tábua", "Madeira"])
    app.write_items("lumberjack", {"Tábua": {"price": 600, "time_updated": ts(1)}})
    app.write_resources(RESOURCES)
    app.config.professions = ["smith", "lumberjack"]
    window = _window(app)
    page = _resource_tab(window)
    window.tabs.setCurrentIndex(2)
    page.profession.setCurrentIndex(page.profession.findData(ALL_PROFESSIONS))
    assert page.table.shown() == {RANKED: ["Tábua"], BOUGHT: ["Couro", "Ferro", "Lã", "Madeira"]}
    assert window.statusBar().currentMessage().endswith(" · Ingredients bought: 4")

    page.only_manufacturable.setChecked(True)

    assert page.table.shown() == {RANKED: ["Tábua"]}
    assert "Ingredients bought" not in window.statusBar().currentMessage()


def test_a_damaged_file_of_one_profession_leaves_the_others_shown(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "tailor")
    path.write_text("{not json", encoding="utf-8")

    window = _window(app)  # the smith's files are fine

    assert [window.tab.profession.itemData(i) for i in range(window.tab.profession.count())] == ["smith"]
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _bought(window) == [("Ferro", "1")]  # with All professions, of those read
    assert f"File: {path}" in window.log.toPlainText()
    assert "Error in a data file" in window.statusBar().currentMessage()
    assert path.read_text(encoding="utf-8") == "{not json"


def test_each_tab_offers_only_the_professions_with_items_of_its_kind(qt: QApplication, app: App) -> None:
    app.write_recipes("alchemist", {"Poção": {"level": 10, "recipe": {"Flor": 2}}, "Tinta": {"recipe": {"Flor": 1}}})
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tinta", "Tábua", "Flor", "Madeira"], ["Poção"])
    app.config.professions = ["tailor", "alchemist", "smith", "lumberjack"]

    window = _window(app)

    def offered(kind: str) -> list[str]:
        box = window.pages[kind].profession
        return [box.itemData(i) for i in range(box.count())]

    assert offered("equipment") == ["smith", "tailor", ALL_PROFESSIONS]
    assert offered("consumables") == ["alchemist"]  # one: All professions would list the same
    # The ingredients of the tailor's and the smith's recipes are resources too: All professions lists them
    assert offered("resources") == ["alchemist", "lumberjack", ALL_PROFESSIONS]
    window.tabs.setCurrentIndex(1)
    assert window.tab.table.shown() == {INCOMPLETE: ["Poção"]}
    assert window.statusBar().currentMessage().startswith("Ranked: 0 · Incomplete calculation: 1")
    resources = _resource_tab(window)
    # The alchemist's: without the lumberjack's Tábua, with the ingredients of its recipes
    assert resources.table.shown() == {UNKNOWN: ["Tinta"], BOUGHT: ["Flor"]}
    resources.profession.setCurrentIndex(resources.profession.findData(ALL_PROFESSIONS))
    assert resources.table.shown() == {INCOMPLETE: ["Tábua"], UNKNOWN: ["Tinta"], BOUGHT: ["Ferro", "Flor", "Madeira"]}


def test_professions_are_in_alphabetical_order_in_the_interfaces_language(qt: QApplication, app: App) -> None:
    app.config.professions = ["tailor", "smith"]
    window = _window(app)
    box = window.tab.profession
    box.setCurrentIndex(box.findData("tailor"))

    def names() -> list[str]:
        return [box.itemText(i) for i in range(box.count())]

    assert names() == ["Smith", "Tailor", "All professions"]
    i18n.set_language("pt")
    window.tab.retranslate()

    assert names() == ["Alfaiate", "Ferreiro", "Todas as profissões"]
    assert box.currentData() == "tailor"


def test_each_tab_keeps_its_own_profession(qt: QApplication, app: App) -> None:
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tábua", "Madeira"])
    app.config.professions = ["smith", "tailor", "lumberjack"]
    window = _window(app)
    resources = _resource_tab(window)
    resources.profession.setCurrentIndex(resources.profession.findData(ALL_PROFESSIONS))

    window.tab.profession.setCurrentIndex(window.tab.profession.findData("tailor"))

    assert window.tab.table.shown() == {RANKED: ["Chapéu"]}
    assert resources.profession.currentData() == ALL_PROFESSIONS  # the other tab keeps its own
    assert resources.table.shown()[INCOMPLETE] == ["Tábua"]
    window.load_data()  # read again: the choices stay
    assert window.tab.profession.currentData() == "tailor"
    assert resources.profession.currentData() == ALL_PROFESSIONS


def test_a_tab_no_profession_has_items_for_says_so(qt: QApplication, app: App) -> None:
    window = _window(app)

    window.tabs.setCurrentIndex(1)  # neither the smith nor the tailor manufactures consumables

    assert window.tab.profession.count() == 0 and window.tab.table.shown() == {}
    assert window.statusBar().currentMessage() == (
        "None of the professions in config/config.yaml has items of this kind."
    )


def test_a_damaged_catalogue_shows_nothing_and_says_why(qt: QApplication, app: App) -> None:
    path = get_game_items_path("pt")
    path.write_text("{not json", encoding="utf-8")

    window = _window(app)

    assert all(page.table.shown() == {} and page.profession.count() == 0 for page in window.pages.values())
    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert f"File: {path}" in window.log.toPlainText()


def test_every_item_is_on_a_tab(qt: QApplication, app: App) -> None:
    rune = app.add_item("Runa", "runes", level=1)
    soul = app.add_item("Pedra de alma", "souls", level=1)
    app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Ferro": 1}}, rune: {"level": 1, "recipe": {"Ferro": 1}}})
    app.write_recipes("tailor", {soul: {"level": 1, "recipe": {"Ferro": 1}}})
    app.write_items("smith", {404404: {"price": 5, "time_updated": ts(1)}})  # gone from the catalogue
    window = _window(app)  # the tailor's Chapéu keeps its price

    def listed(kind: str) -> set[str]:
        page = window.pages[kind]
        page.profession.setCurrentIndex(max(page.profession.findData(ALL_PROFESSIONS), 0))
        page.only_manufacturable.setChecked(True)
        return {name for names in page.table.shown().values() for name in names}

    assert listed("equipment") == {"A", "Chapéu", "Item 404404 (not in the catalogue)"}
    assert listed("consumables") == {"Pedra de alma"}  # a soul stone
    assert listed("resources") == {"Runa"}  # a rune


# ---------------------------------------------------------------- searching
def _shown_rows(window: RankingWindow) -> dict[str, list[str]]:
    """Each group's title with its count, as shown -> the item names shown in it."""
    groups: dict[str, list[str]] = {}
    for i in range(window.tab.table.topLevelItemCount()):
        header = window.tab.table.topLevelItem(i)
        assert header is not None
        if header.isHidden():
            continue
        children = [header.child(j) for j in range(header.childCount())]
        groups[header.text(NAME)] = [c.text(NAME) for c in children if c is not None and not c.isHidden()]
    return groups


def test_the_item_search_shows_only_the_names_with_the_text(qt: QApplication, app: App) -> None:
    window = _window(app)

    window.tab.item_search.setText("  a  ")  # spaces do not count

    assert _shown_rows(window) == {"Ranking (1 of 4)": ["[A]"]}  # E (incomplete) and F hidden: no match

    window.tab.item_search.setText("")
    assert _shown_rows(window) == {
        "Ranking (4)": ["[D]", "[A]", "[B]", "[C]"],  # best first; brackets do not match "a"
        "Incomplete calculation (not ranked) (1)": ["[E]"],
        "Unknown level (not ranked, not filtered by level) (1)": ["[F]"],
    }


def test_the_item_search_shows_the_items_of_a_set_its_name_or_part_of_it(qt: QApplication, app: App) -> None:
    app.put_in_set("Conjunto do Papatudo", ["B", "C"])
    window = _window(app)

    window.tab.item_search.setText("papatudo")  # part of the set's name: neither B nor C has it in theirs
    assert _shown_rows(window) == {"Ranking (2 of 4)": ["[B]", "[C]"]}

    window.tab.item_search.setText("CONJUNTO DO PAPATUDO")  # the whole name, case aside
    assert _shown_rows(window) == {"Ranking (2 of 4)": ["[B]", "[C]"]}

    window.tab.item_search.setText("a")  # items by their own name still: A, with no set
    assert _shown_rows(window) == {"Ranking (3 of 4)": ["[A]", "[B]", "[C]"]}  # "conjunto do papatudo" has an a

    window.tab.item_search.setText("d")  # D by its name, B and C by their set's
    assert _shown_rows(window) == {"Ranking (3 of 4)": ["[D]", "[B]", "[C]"]}

    window.tab.item_search.setText("conjunto x")
    assert _shown_rows(window) == {}


def test_an_item_in_a_set_names_it_when_pointed_at(qt: QApplication, app: App) -> None:
    app.put_in_set("Conjunto do Papatudo", ["B"])
    window = _window(app)

    tips = {row.text(NAME): row.toolTip(NAME) for row in _rows(window)}

    assert tips["[B]"] == "Conjunto do Papatudo" and tips["[A]"] == ""


def _point_at_name(table: RankingTable, row: QTreeWidgetItem) -> None:
    """Rest the pointer on the row's name, as for its tooltip."""
    rect = table.visualItemRect(row)
    position = QPoint(table.columnViewportPosition(NAME) + 2, rect.center().y())
    event = QHelpEvent(QEvent.Type.ToolTip, position, table.viewport().mapToGlobal(position))
    QApplication.sendEvent(table.viewport(), event)


def test_an_item_shows_its_picture_beside_its_set_once_pointed_at(qt: QApplication, app: App) -> None:
    asked: list[int] = []

    def download(session: object, icon: int) -> Path:
        asked.append(icon)
        path = icon_path(icon)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PNG_SIGNATURE)
        return path

    reset_icon_loader(IconLoader(download, session=lambda: requests.Session()))
    app.put_in_set("Conjunto do Papatudo", ["B"])
    app.give_icon("B", 7)
    app.give_icon("A", 8)
    window = _window(app)
    table = window.tab.table
    rows = {row.text(NAME): row for row in _rows(window)}
    assert rows["[B]"].toolTip(NAME) == "Conjunto do Papatudo"  # the picture is not on disk yet

    _point_at_name(table, rows["[B]"])
    deadline = time.monotonic() + 5
    while "<img" not in rows["[B]"].toolTip(NAME) and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.005)

    tip = rows["[B]"].toolTip(NAME)
    assert "Conjunto do Papatudo" in tip and QUrl.fromLocalFile(str(icon_path(7))).toString() in tip
    assert asked == [7]  # only the picture pointed at: A's waits for A to be pointed at
    assert rows["[A]"].toolTip(NAME) == ""

    _point_at_name(table, rows["[B]"])  # on disk now: not asked again
    assert asked == [7]


def test_a_picture_already_on_disk_shows_at_once(qt: QApplication, app: App) -> None:
    icon_path(8).parent.mkdir(parents=True, exist_ok=True)
    icon_path(8).write_bytes(PNG_SIGNATURE)
    app.give_icon("A", 8)
    window = _window(app)

    tips = {row.text(NAME): row.toolTip(NAME) for row in _rows(window)}

    assert tips["[A]"].startswith("<img") and "<table" not in tips["[A]"]  # no set: the picture alone
    assert tips["[B]"] == ""


def _rows(window: RankingWindow) -> list[QTreeWidgetItem]:
    """Every item's row, in every group."""
    return _table_rows(window.tab.table)


def test_the_search_ignores_case_accents_and_punctuation(qt: QApplication, app: App) -> None:
    app.write_resources(
        {n: {"price": 1, "time_updated": ts(1)} for n in ("Lã de Rama", "Lâmina", "Madeira", "Poção-Ácida")}
    )
    window = _window(app)
    search = _resource_tab(window).item_search

    search.setText("LA")
    assert [n for n, _ in _visible_resources(window)] == ["[Lã de Rama]", "[Lâmina]"]  # "la de rama" < "lamina"
    search.setText("pocao acida")
    assert [n for n, _ in _visible_resources(window)] == ["[Poção-Ácida]"]


def _visible_resources(window: RankingWindow) -> list[tuple[str, str]]:
    """The rows the Resources tab shows, as shown, with their prices."""
    rows = _table_rows(_resource_tab(window).table)
    return [(r.text(NAME), r.text(PRICE).removesuffix("\u00a0₭")) for r in rows if not r.isHidden()]


def test_the_search_stays_when_the_tables_are_shown_again(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.tab.item_search.setText("b")
    _resource_tab(window).item_search.setText("nada")

    window.tab.sort.setCurrentIndex(window.tab.sort.findData("min_price_or_cost"))
    window.load_data()

    assert [names for names in _shown_rows(window).values()] == [["[B]"]]
    assert _visible_resources(window) == []


def test_hidden_rows_are_not_acted_on(qt: QApplication, app: App) -> None:
    window = _window(app)
    _select(window, "A")
    assert window.tab.table.selected_items() == [app.id("A")] and window.tab.table.selected_item() == app.id("A")

    window.tab.item_search.setText("b")  # A is hidden, still selected underneath

    assert window.tab.table.selected_items() == [] and window.tab.table.selected_item() is None
    assert not window.tab.update_selected.isEnabled() and not window.tab.edit_prices.isEnabled()


# ---------------------------------------------------------------- typing prices
def _select(window: RankingWindow, name: str) -> None:
    """Select the ranking's row of ``name``."""
    for i in range(window.tab.table.topLevelItemCount()):
        header = window.tab.table.topLevelItem(i)
        assert header is not None
        for j in range(header.childCount()):
            row = header.child(j)
            if row is not None and row.text(0) == f"[{name}]":
                window.tab.table.setCurrentItem(row)
                return
    raise AssertionError(f"{name} is not shown")


def _saved(path: Path) -> dict[str, Any]:
    """A price file's records, by the items' names (no two of them share one here)."""
    catalogue = GameItems.load("pt")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {catalogue.name(int(item)): entry for item, entry in data.items()}


def _items() -> dict[str, Any]:
    """The smith's item prices as saved."""
    return _saved(get_item_prices_path(SERVER, "smith"))


def _resources() -> dict[str, Any]:
    """The resource prices as saved."""
    return _saved(get_resource_prices_path(SERVER))


def _files() -> tuple[bytes, bytes]:
    """Both price files' bytes, to check that nothing was written."""
    return get_item_prices_path(SERVER, "smith").read_bytes(), get_resource_prices_path(SERVER).read_bytes()


def _dialog(qt: QApplication, app: App, item: str = "E") -> PriceDialog:
    """E's dialog, open: E has no price, and its recipe is Ferro ×100."""
    window = _window(app)
    assert window.tab.data is not None
    dialog = PriceDialog(window.tab.data, app.id(item), game_language="pt")
    dialog.show()
    qt.processEvents()
    return dialog


def _type(qt: QApplication, field: PriceField, text: str, key: Qt.Key = Qt.Key.Key_Return) -> None:
    """Click the field, type ``text`` and press ``key``."""
    field.edit.setFocus()
    qt.processEvents()
    field.edit.clear()
    QTest.keyClicks(field.edit, text)
    QTest.keyClick(field.edit, key)
    qt.processEvents()


def test_each_price_is_saved_as_soon_as_it_is_confirmed(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields
    assert (sell.name, ferro.name) == ("E", "Ferro")  # the price, then each ingredient

    _type(qt, sell, "1,500")  # Enter

    assert _items()["E"] == {"price": 1500, "time_updated": ts(0)}  # before the next price is typed
    assert ferro.edit.hasFocus()  # Enter goes on to the next price
    assert (sell.status.text(), sell.edit.placeholderText()) == ("saved", "current: 1,500\u00a0₭")

    _type(qt, ferro, "7", Qt.Key.Key_Tab)  # leaving the field confirms it too

    assert _resources()["Ferro"] == {"price": 7, "time_updated": ts(0)}
    assert dialog.saved == ["E", "Ferro"]


def test_an_item_price_typed_for_an_ingredient_is_its_resource_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"E": 2}}})  # E is manufactured and used
    dialog = _dialog(qt, app)

    _type(qt, dialog.fields[0], "1500")

    assert _resources()["E"] == {"price": 1500, "time_updated": ts(0)}


def test_a_price_typed_for_a_manufactured_ingredient_is_its_item_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("smith", {"E": {"level": 15, "recipe": {"Ferro": 100}}, "G": {"level": 20, "recipe": {"E": 2}}})
    dialog = _dialog(qt, app, "G")
    _sell, ingredient = dialog.fields

    _type(qt, ingredient, "1500")

    assert _items()["E"] == {"price": 1500, "time_updated": ts(0)}


def test_a_price_typed_for_another_professions_item_is_its_item_price_there(qt: QApplication, app: App) -> None:
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"E": 2}}})  # the smith manufactures E
    window = _window(app)
    window.tab.profession.setCurrentIndex(1)  # tailor
    assert window.tab.data is not None
    dialog = PriceDialog(window.tab.data, app.id("Chapéu"), game_language="pt")
    dialog.show()
    qt.processEvents()

    _type(qt, dialog.fields[1], "1500")

    assert _items()["E"] == {"price": 1500, "time_updated": ts(0)}  # the smith's file
    assert "E" not in app.items("tailor")


def test_a_price_typed_for_an_item_no_recipe_uses_is_not_a_resource_price(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)

    _type(qt, dialog.fields[0], "1500")

    assert list(_resources()) == ["Ferro"]


def test_confirming_the_same_text_again_saves_nothing_new(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]
    _type(qt, sell, "1500")
    app.clock.advance(hours=1)

    sell.edit.setFocus()
    QTest.keyClick(sell.edit, Qt.Key.Key_Return)

    assert _items()["E"]["time_updated"] == ts(0)
    assert dialog.saved == ["E"]


def test_an_invalid_price_is_refused_and_asked_again_without_touching_the_others(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields
    resources_before = get_resource_prices_path(SERVER).read_bytes()

    _type(qt, sell, "1500")
    _type(qt, ferro, "1.5")  # not a whole number of kamas

    assert ferro.edit.hasFocus()  # asked again
    assert ferro.status.text() == "invalid, not saved"
    assert not dialog.error.isHidden() and "Ferro" in dialog.error.text()
    assert get_resource_prices_path(SERVER).read_bytes() == resources_before
    assert _items()["E"]["price"] == 1500  # the price typed before stays saved

    _type(qt, ferro, "15")

    assert (ferro.status.text(), dialog.error.isHidden()) == ("saved", True)
    assert _resources()["Ferro"]["price"] == 15


def test_an_empty_field_keeps_the_price(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    before = _files()

    _type(qt, ferro, "")
    _type(qt, ferro, "   ")

    assert _files() == before
    assert dialog.saved == []
    assert ferro.edit.placeholderText() == "current: 1\u00a0₭"


def test_closing_saves_what_was_typed_and_not_confirmed(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    dialog.fields[0].edit.setText("2000")  # typed, Enter not pressed

    close = dialog.findChild(QPushButton)  # Fechar
    assert close is not None
    close.click()

    assert not dialog.isVisible()
    assert _items()["E"]["price"] == 2000
    assert dialog.saved == ["E"]


def test_closing_with_an_invalid_price_stays_open_once_to_say_so(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    dialog.fields[1].edit.setText("abc")
    before = _files()

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert dialog.isVisible() and "Ferro" in dialog.error.text()

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert not dialog.isVisible()
    assert _files() == before


def test_a_price_that_could_not_be_saved_is_saved_by_confirming_it_again(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    path = get_resource_prices_path(SERVER)
    good = path.read_bytes()
    path.write_text("{damaged", encoding="utf-8")

    _type(qt, ferro, "15")

    assert dialog.isVisible() and ferro.edit.hasFocus()
    assert ferro.status.text() == "not saved" and not dialog.error.isHidden()
    assert path.read_text(encoding="utf-8") == "{damaged"

    path.write_bytes(good)  # the file is fixed
    QTest.keyClick(ferro.edit, Qt.Key.Key_Return)  # the same text

    assert not dialog.isVisible()  # saved, in the last field
    assert (ferro.status.text(), dialog.error.isHidden()) == ("saved", True)
    assert _resources()["Ferro"]["price"] == 15
    assert dialog.saved == ["Ferro"]


def test_closing_tries_again_to_save_a_price_that_could_not_be_saved(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    path = get_resource_prices_path(SERVER)
    good = path.read_bytes()
    path.write_text("{damaged", encoding="utf-8")
    _type(qt, dialog.fields[1], "15")

    path.write_bytes(good)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert not dialog.isVisible()
    assert _resources()["Ferro"]["price"] == 15
    assert dialog.saved == ["Ferro"]


def test_a_price_that_cannot_be_saved_keeps_the_dialog_open_only_once(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    get_resource_prices_path(SERVER).write_text("{damaged", encoding="utf-8")
    _type(qt, ferro, "15")

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert dialog.isVisible() and not dialog.error.isHidden()

    _type(qt, ferro, "16")
    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert dialog.isVisible()  # another price: it keeps the dialog open once too

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert not dialog.isVisible()
    assert dialog.saved == []


def test_each_name_goes_to_the_clipboard_when_its_turn_comes(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]

    _type(qt, sell, "1500")  # Enter: Ferro's turn
    assert copied == ["E", "Ferro"]  # each name copied before its price is asked

    # Back from the game to the same field: the clipboard is left alone
    focus_in = QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)
    QApplication.sendEvent(dialog.fields[1].edit, focus_in)
    assert copied == ["E", "Ferro"]


def test_the_dialog_says_which_name_was_copied(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)

    dialog.fields[1].edit.setFocus()
    qt.processEvents()

    assert copied[-1] == "Ferro"
    assert dialog.copied.isVisible() and dialog.copied.text() == "[Ferro] copied to the clipboard"


def test_enter_in_the_last_price_saves_it_and_closes_the_dialog(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields

    _type(qt, sell, "1500")
    assert dialog.isVisible() and ferro.edit.hasFocus()  # Enter: the next price
    _type(qt, ferro, "abc")
    assert dialog.isVisible()  # refused: the dialog stays open to say so
    _type(qt, ferro, "30")

    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.saved == ["E", "Ferro"]


def test_items_of_one_name_are_shown_with_their_level_and_searched_by_their_name(
    qt: QApplication, app: App, copied: list[str]
) -> None:
    low = app.add_item("Gultar", "equipment", level=30)
    high = app.add_item("Gultar", "equipment", level=60)
    pa = app.add_item("Pá", "resources", level=1)
    app.add_item("Pá", "resources", level=40)
    app.write_recipes("tailor", {low: {"level": 30, "recipe": {pa: 2}}, high: {"level": 60, "recipe": {"Ferro": 2}}})
    app.write_items("tailor", {item: {"price": 900, "time_updated": ts(1)} for item in (low, high)})
    window = _window(app)
    window.tab.profession.setCurrentIndex(1)  # tailor

    assert window.tab.table.shown() == {
        RANKED: ["Gultar (level 60)"],
        INCOMPLETE: ["Gultar (level 30)"],  # its Pá has no price yet
    }
    _select(window, "Gultar (level 30)")
    assert window.tab.table.selected_item() == low
    assert window.tab.data is not None
    dialog = PriceDialog(window.tab.data, low, game_language="pt")
    dialog.show()
    qt.processEvents()
    assert dialog.windowTitle() == "Prices of [Gultar (level 30)]"
    assert [(field.name, field.shown) for field in dialog.fields] == [
        ("Gultar", "Gultar (level 30)"),
        ("Pá", "Pá (level 1)"),
    ]

    _type(qt, dialog.fields[0], "1500")  # Enter: Pá's turn

    assert copied == ["Gultar", "Pá"]  # the market's search knows only the name
    assert dialog.saved == ["Gultar (level 30)"]
    assert app.items_by_id("tailor")[low]["price"] == 1500


def _cell(window: RankingWindow, name: str, column: int) -> str:
    """The text of ``name``'s cell in ``column`` of the ranking."""
    for i in range(window.tab.table.topLevelItemCount()):
        header = window.tab.table.topLevelItem(i)
        assert header is not None
        for j in range(header.childCount()):
            row = header.child(j)
            if row is not None and row.text(NAME) == f"[{name}]":
                return row.text(column)
    raise AssertionError(f"{name} is not in the ranking")


@pytest.mark.parametrize("interface, game, refused, typed", TYPED_PRICES)
def test_prices_are_typed_and_shown_in_the_window_as_each_language_writes_them(
    qt: QApplication,
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    interface: str,
    game: str,
    refused: str,
    typed: str,
) -> None:
    # The texts stay in English: only the numbers are this test's
    numbers_in(monkeypatch, interface)
    app.config.game_language = game
    app.name_in(game, {"E": "E", "Ferro": "Ferro"})
    grouped = group_thousands(1500)
    window = _window(app)
    seen: list[object] = []

    def type_them(dialog: PriceDialog) -> int:
        sell = dialog.fields[0]
        sell.edit.setText(refused)
        seen.extend([dialog.confirm(sell), dialog.error.text()])
        sell.edit.setText(typed)
        seen.extend([dialog.confirm(sell), sell.edit.placeholderText()])
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_them)
    _select(window, "E")
    window.tab.edit_prices.click()

    assert seen[0] is False and f"(e.g. 1500 or {grouped})" in str(seen[1])  # refused, the example in the interface's
    assert seen[2:] == [True, f"current: {grouped}\u00a0₭"]
    assert _items()["E"]["price"] == 1500
    assert _cell(window, "E", PRICE) == format_kamas(1500)  # the ranking shows it in the interface's language

    def type_the_list(dialog: PriceListDialog) -> int:
        dialog.edits[0].setText(refused)
        dialog.accept()  # refused: it stays open
        seen.append(dialog.error.text())
        dialog.edits[0].setText(typed)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(PriceListDialog, "exec", type_the_list)
    answers = window.updates.questions.ask_price_list("Price", "resources", [PriceRequest("Ferro", "Ferro", 1500)])

    assert f"(e.g. 1500 or {grouped})" in str(seen[-1])
    assert answers == [1500]


def test_a_closed_price_list_is_destroyed_at_once(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    # Left to the garbage collector, it could be destroyed while Qt goes through the window's children: a crash
    window = _window(app)
    opened: list[PriceListDialog] = []
    real_exec = PriceListDialog.exec

    def close(dialog: PriceListDialog) -> int:
        opened.append(dialog)
        dialog.edits[0].setText("1500")
        QTimer.singleShot(0, dialog.accept)
        return real_exec(dialog)  # the real one: it is what leaves the dialog to Python

    monkeypatch.setattr(PriceListDialog, "exec", close)

    answers = window.updates.questions.ask_price_list("Price", "resources", [PriceRequest("Ferro", "Ferro", None)])

    assert answers == [1500]
    assert len(opened) == 1 and not shiboken6.isValid(opened[0])


@pytest.mark.parametrize("accepted", [True, False])
@pytest.mark.parametrize(
    ("dialog_class", "open_it"),
    [
        (PreferencesDialog, lambda window: window.preferences_action.trigger()),
        (SettingsDialog, lambda window: window.settings.ask_settings(THRESHOLDS_TAB)),
        (TipsDialog, lambda window: window.tips_action.trigger()),
        (PriceDialog, lambda window: window.tab.edit_prices.click()),
        (ResourcePriceDialog, lambda window: _resource_tab(window).edit_prices.click()),
    ],
)
def test_no_dialog_is_left_after_closing(
    qt: QApplication,
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    dialog_class: type[QDialog],
    open_it: Callable[[RankingWindow], object],
    accepted: bool,
) -> None:
    # Left in the window, each one took memory and was dressed again at every theme change
    app.write_config()
    app.write_resources(RESOURCES)
    window = _window(app)
    _select(window, "E")
    _select_resources(window, ["Ferro"])
    opened: list[QDialog] = []
    real_exec = dialog_class.exec

    def close(dialog: QDialog) -> int:
        opened.append(dialog)
        QTimer.singleShot(0, dialog.accept if accepted else dialog.reject)
        return real_exec(dialog)  # the real one: it is what leaves the dialog to Python

    monkeypatch.setattr(dialog_class, "exec", close)

    open_it(window)

    assert len(opened) == 1 and not shiboken6.isValid(opened[0])
    assert window.findChildren(QDialog) == []


def test_a_test_notification_answered_after_the_settings_closed_is_ignored(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    app.config.local_notifications = None
    monkeypatch.setattr(settings_dialog_module, "send_notification", lambda **_kwargs: True)
    sending: list[Callable[[], None]] = []
    dialog = SettingsDialog(app.config, start=sending.append)
    dialog.topic.setText("abc")
    dialog.test_button.click()
    shiboken6.delete(dialog)  # closed while the server had not answered yet

    sending[0]()

    assert not caplog.records


def test_a_clipboard_that_cannot_be_used_is_said_and_typing_goes_on(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(text: str) -> None:
        raise PyperclipException("nenhum programa de área de transferência")

    monkeypatch.setattr(clipboard, "copy", fail)
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]
    sell.edit.setFocus()
    qt.processEvents()

    assert "clipboard" in dialog.error.text() and not dialog.error.isHidden()

    _type(qt, sell, "1500")
    assert _items()["E"]["price"] == 1500


def test_a_price_that_cannot_be_saved_is_said_and_the_others_are_kept(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def resources_cannot_be_written(data: dict[int, Any], filename: Path) -> None:
        if filename.name == "resources.json":
            raise DataFileWriteError(filename, "disco cheio")
        save_by_id(data, filename)

    monkeypatch.setattr(price_book, "save_by_id", resources_cannot_be_written)
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields

    _type(qt, sell, "1500")
    _type(qt, ferro, "15")

    assert ferro.status.text() == "not saved" and ferro.edit.hasFocus()
    error = dialog.error.text()
    assert "resources.json" in error and "disco cheio" in error and "copy" in error
    assert _items()["E"]["price"] == 1500
    assert _resources()["Ferro"]["price"] == 1
    assert dialog.saved == ["E"]


def test_prices_saved_meanwhile_by_another_window_are_kept(qt: QApplication, app: App) -> None:
    ouro = app.add_item("Ouro", "resources")
    dialog = _dialog(qt, app)  # loaded before the other window saves
    PriceBook.items(get_item_prices_path(SERVER, "smith")).set_price(app.id("A"), 999)
    PriceBook.resources(get_resource_prices_path(SERVER)).set_price(ouro, 50)
    sell, ferro = dialog.fields

    _type(qt, sell, "1500")
    _type(qt, ferro, "7")

    assert (_items()["A"]["price"], _items()["E"]["price"]) == (999, 1500)
    assert (_resources()["Ouro"]["price"], _resources()["Ferro"]["price"]) == (50, 7)


def test_an_item_without_recipe_only_asks_its_price(qt: QApplication, app: App) -> None:
    app.write_items("smith", {"Avulso": {"price": 10, "time_updated": ts(1)}})

    assert [field.name for field in _dialog(qt, app, "Avulso").fields] == ["Avulso"]


def test_saving_in_the_dialog_ranks_again(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    assert "E" in window.tab.table.shown()[INCOMPLETE]

    def type_and_close(dialog: PriceDialog) -> int:
        dialog.fields[0].edit.setText("5000")
        dialog.reject()  # closing saves it
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_and_close)
    _select(window, "E")
    window.tab.edit_prices.click()

    assert INCOMPLETE not in window.tab.table.shown()
    assert window.tab.table.shown()[RANKED][0] == "E"  # profit 4800: the best


def test_editing_needs_an_item_selected(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    opened: list[str] = []

    def record(dialog: PriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0  # closed without typing

    monkeypatch.setattr(PriceDialog, "exec", record)
    assert not window.tab.edit_prices.isEnabled()

    header = window.tab.table.topLevelItem(0)
    assert header is not None
    window.tab.table.setCurrentItem(header)  # a group header is not an item
    assert not window.tab.edit_prices.isEnabled()
    window.tab.open_price_dialog()
    assert opened == []

    _select(window, "A")
    assert window.tab.edit_prices.isEnabled()
    window.tab.table.itemDoubleClicked.emit(window.tab.table.currentItem(), 0)
    assert opened == ["Prices of [A]"]


def _select_resources(window: RankingWindow, names: list[str]) -> None:
    """Select the rows of ``names`` in the Resources tab, in that order, as Ctrl-clicks would."""
    rows = _table_rows(_resource_tab(window).table)
    for name in names:
        row = next(row for row in rows if row.text(NAME) == f"[{name}]")
        row.setSelected(True)


def test_the_resources_selected_are_edited_in_one_form(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    assert _cost(window, "A") == 40_000  # Ferro ×400 at 100
    opened: list[tuple[str, list[str]]] = []

    def type_and_close(dialog: ResourcePriceDialog) -> int:
        opened.append((dialog.windowTitle(), [field.shown for field in dialog.fields]))
        dialog.fields[0].edit.setText("30")  # Couro
        dialog.fields[1].edit.setText("2")  # Ferro
        dialog.reject()  # closing saves them
        return dialog.result()

    monkeypatch.setattr(ResourcePriceDialog, "exec", type_and_close)
    page = _resource_tab(window)
    assert not page.edit_prices.isEnabled()  # nothing selected

    _select_resources(window, ["Ferro", "Couro"])
    assert page.edit_prices.isEnabled()
    page.edit_prices.click()

    assert opened == [("Prices of 2 resources", ["Couro", "Ferro"])]  # as the table lists them
    assert (_resources()["Couro"]["price"], _resources()["Ferro"]["price"]) == (30, 2)
    assert _bought(window)[:2] == [("Couro", "30"), ("Ferro", "2")]  # shown again
    assert _cost(window, "A") == 800  # and the items ranked again with the new price


def test_a_double_click_edits_that_resource(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    opened: list[str] = []

    def record(dialog: ResourcePriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0  # closed without typing: nothing shown again

    monkeypatch.setattr(ResourcePriceDialog, "exec", record)
    page = _resource_tab(window)
    row = _table_rows(page.table)[2]  # Lã
    page.table.setCurrentItem(row)
    page.table.itemDoubleClicked.emit(row, NAME)
    assert opened == ["Price of [Lã]"]

    page.item_search.setText("madeira")  # Lã hidden: neither the button nor a double-click acts on it
    assert not page.edit_prices.isEnabled()
    page.open_price_dialog()
    assert opened == ["Price of [Lã]"]


def test_the_resource_form_types_as_the_items_dialog(qt: QApplication, app: App, copied: list[str]) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    assert window.tab.data is not None
    dialog = ResourcePriceDialog(window.tab.data, [app.id("Couro"), app.id("Lã")], game_language="pt")
    dialog.show()
    qt.processEvents()
    couro, la = dialog.fields
    assert la.edit.placeholderText() == "current: 50\u00a0₭"

    _type(qt, couro, "1,200")  # Enter: saved, and Lã's turn

    assert _resources()["Couro"] == {"price": 1200, "time_updated": ts(0)}
    assert la.edit.hasFocus() and copied == ["Couro", "Lã"]
    _type(qt, la, "abc")
    assert la.status.text() == "invalid, not saved" and dialog.error.text().startswith("Invalid price for [Lã]:")
    assert dialog.saved == ["Couro"]


def test_many_resources_scroll_in_the_form(qt: QApplication, app: App) -> None:
    names = [f"Recurso {i:02}" for i in range(60)]
    app.write_resources({name: {} for name in names})
    window = _window(app)
    assert window.tab.data is not None
    dialog = ResourcePriceDialog(window.tab.data, [app.id(name) for name in names], game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll, prices = dialog._scroll, dialog._prices
    assert len(dialog.fields) == 60
    assert dialog.height() < prices.sizeHint().height()  # not as tall as every price: they scroll
    assert dialog.height() == qt.primaryScreen().availableGeometry().height() * 2 // 3  # as tall as Qt allows
    # as wide as they need: only the height scrolls
    assert scroll.minimumSizeHint().width() >= prices.sizeHint().width()

    dialog.fields[-1].edit.setFocus()  # as Enter or Tab would reach it
    qt.processEvents()

    assert scroll.verticalScrollBar().value() > 0  # scrolled down to it
    dialog.close()


def test_a_short_form_shows_every_price_and_makes_room_for_an_error(qt: QApplication, app: App) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    assert window.tab.data is not None
    dialog = ResourcePriceDialog(window.tab.data, [app.id("Couro"), app.id("Lã")], game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll, prices = dialog._scroll, dialog._prices
    assert scroll.height() >= prices.sizeHint().height()  # nothing to scroll
    shown = dialog.size()

    dialog.fields[1].edit.setFocus()  # another name copied: the line saying so was kept for it
    qt.processEvents()
    assert dialog.copied.isVisible() and dialog.size() == shown

    _type(qt, dialog.fields[1], "abc")  # an error under the prices: the dialog grows, the prices stay in sight
    assert dialog.error.isVisible() and dialog.height() > shown.height()
    assert scroll.height() >= prices.sizeHint().height()
    dialog.close()


# ---- the recipe update at start
def _starting_window(
    app: App,
    download: Callable[[], None],
    pending: list[Callable[[], None]] | None = None,
    names: Callable[[str], None] = lambda language: pytest.fail("no names may be downloaded"),
) -> RankingWindow:
    """A window on the test server whose downloads, of the recipes and of a language's ``names``, run
    at once, or wait in ``pending``."""
    start: Callable[[Callable[[], None]], None] = pending.append if pending is not None else lambda work: work()
    return RankingWindow(app.config, start=start, download=lambda language: download(), download_names=names)


def _cost(window: RankingWindow, name: str) -> int | None:
    """The manufacturing cost the ranking shows for ``name``."""
    return next(row[3] for rows in _window_rows(window).values() for row in rows if row[0] == f"[{name}]")


def test_recent_recipes_are_not_downloaded_again(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window.downloads.update_recipes_if_old()

    assert not window.updating_recipes and window.log.toPlainText() == ""
    assert window.server.isEnabled() and _cost(window, "A") == 400


def test_old_recipes_are_downloaded_with_the_window_locked_and_empty(qt: QApplication, app: App) -> None:
    app.write_config()  # state.yaml is written next to it
    app.clock.advance(hours=1)
    seen: dict[str, object] = {}

    def download() -> None:
        # Nothing is ranked or typed while the recipes are replaced, and a download is not stopped
        seen["locked"] = not (window.server.isEnabled() or window.update_prices.isEnabled() or window.stop.isEnabled())
        seen["shown"] = window.tab.table.shown()
        app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Ferro": 100}}})

    window = _starting_window(app, download)
    window.downloads.update_recipes_if_old()

    assert seen == {"locked": True, "shown": {}}
    assert not window.updating_recipes and window.server.isEnabled() and not window.stop.isEnabled()
    assert _cost(window, "A") == 100  # the files were read again
    assert window.log.toPlainText() == "Updating the recipes from the API…\nRecipes updated from the API."
    assert load_config().last_api_update == app.clock.current


def test_an_unreachable_api_keeps_the_local_recipes(qt: QApplication, app: App) -> None:
    def offline() -> None:
        raise ApiError("failed to download equipamentos (ConnectionError: sem rede)")

    window = _starting_window(app, offline)
    window.downloads.update_recipes_if_old()

    # The warning, word for word
    assert window.log.toPlainText().splitlines()[1:] == [
        "Warning: the recipes could not be updated from the API: failed to download equipamentos "
        "(ConnectionError: sem rede).",
        "The local data was kept and will be used. It will be tried again next time the program starts.",
    ]
    assert window.statusBar().currentMessage().startswith("Warning: the recipes could not be updated")
    assert _cost(window, "A") == 400 and window.server.isEnabled()
    assert app.config.last_api_update is None  # the next start tries again


def test_a_state_file_that_cannot_be_written_is_explained(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)
    window = _starting_window(app, lambda: None)

    window.downloads.update_recipes_if_old()

    assert window.log.toPlainText().splitlines()[1:] == [
        "Error in a data file. The recipe update was interrupted, and the file below was not changed.",
        f"File: {Path('config/state.yaml')}",
        "Problem: disco cheio",
        "Fix the file, or put back a copy of it if you kept one.",
    ]
    assert _cost(window, "A") == 400 and window.server.isEnabled()


def test_an_unexpected_error_in_the_download_unlocks_the_window(
    qt: QApplication, app: App, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise RuntimeError("C:\\Users\\jogador\\segredo")

    window = _starting_window(app, broken)
    window.downloads.update_recipes_if_old()

    log = window.log.toPlainText()
    assert "an unexpected error" in log and "segredo" not in log  # the details are only logged (see error_reports.py)
    assert "the recipe update failed" in caplog.text
    assert _cost(window, "A") == 400 and window.server.isEnabled()
    assert app.config.last_api_update is None


def test_closing_during_the_download_waits_for_it(qt: QApplication, app: App) -> None:
    app.write_config()
    pending: list[Callable[[], None]] = []
    window = _starting_window(app, lambda: None, pending)
    window.show()
    window.downloads.update_recipes_if_old()

    assert not window.close() and window.isVisible()
    assert window.statusBar().currentMessage() == "The window closes when the download ends."

    pending.pop()()  # the download ends

    assert not window.isVisible()
    assert load_config().last_api_update == app.clock.current


def test_a_broken_data_file_after_the_download_stays_in_the_status_bar(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "smith")

    def download() -> None:
        path.write_text("{not json", encoding="utf-8")

    window = _starting_window(app, download)
    window.downloads.update_recipes_if_old()

    assert window.log.toPlainText().splitlines()[1:3] == [
        "Recipes updated from the API.",
        "Error in a data file. The data was not loaded, and the file below was not changed.",
    ]
    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert window.tab.table.shown() == {RANKED: ["Chapéu"]} and window.server.isEnabled()  # the tailor's


# ---- the game's language
def _choose_language(window: RankingWindow, name: str) -> None:
    """Choose a game language by its name, as Preferences' Save does."""
    window.downloads.choose_game_language(_code(name))


def _code(name: str) -> str:
    """A language's code, by its name."""
    return next(code for code, own in LANGUAGES.items() if own == name)


def test_choosing_another_game_language_shows_its_names_and_keeps_the_prices(qt: QApplication, app: App) -> None:
    app.write_config()
    app.name_in("en", {"A": "A in English"})  # on disk since an earlier change
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))
    before = _window_rows(window)

    _choose_language(window, "English")

    assert window.log.toPlainText() == (
        "Game language: English. The item names are in that language; the prices were kept."
    )
    assert app.config.game_language == "en" and window.server.isEnabled()
    renamed = {
        group: [("[A in English]", *row[1:]) if row[0] == "[A]" else row for row in rows]
        for group, rows in before.items()
    }
    assert _window_rows(window) == renamed  # the same prices, by the new name
    assert load_config().game_language == "en"

    _choose_language(window, "Português")  # and back

    assert _window_rows(window) == before


def test_choosing_the_same_game_language_changes_nothing(qt: QApplication, app: App) -> None:
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    _choose_language(window, "Português")

    assert window.log.toPlainText() == "" and window.server.isEnabled()


def test_a_game_language_not_on_disk_is_downloaded_with_the_window_locked(qt: QApplication, app: App) -> None:
    app.write_config()
    get_game_items_path("es").unlink()
    pending: list[Callable[[], None]] = []
    asked: list[str] = []

    def names(language: str) -> None:
        asked.append(language)
        app.name_in(language, {"A": "A en español"})

    window = _starting_window(app, lambda: pytest.fail("the recipes may not be downloaded"), pending, names)

    _choose_language(window, "Español")

    assert window.updating_recipes and window.tab.table.shown() == {}
    assert {page.table.empty_text for page in window.pages.values()} == {"Downloading the item names in Español…"}
    assert not (window.server.isEnabled() or window.stop.isEnabled() or window.preferences_action.isEnabled())
    pending.pop()()
    assert asked == ["es"]
    assert window.log.toPlainText() == (
        "Downloading the item names in Español…\n"
        "Game language: Español. The item names are in that language; the prices were kept."
    )
    assert window.server.isEnabled() and window.preferences_action.isEnabled()
    assert load_config().game_language == "es" and _cost(window, "A en español") == 400

    _choose_language(window, "Português")
    _choose_language(window, "Español")  # both on disk now

    assert asked == ["es"] and not pending


@pytest.mark.parametrize(
    "error, said",
    [
        (
            ApiError("sem rede"),
            "The item names in Español could not be downloaded: sem rede. The language stays Português.",
        ),
        (
            RuntimeError("segredo"),
            "The item names in Español could not be downloaded: an unexpected error. The language stays Português.",
        ),
        (
            DataFileWriteError(Path("data/game/items.es.json"), "disco cheio"),
            "Error in a data file. The language change was interrupted, and the file below was not changed.",
        ),
    ],
    ids=["offline", "unexpected", "full-disk"],
)
def test_a_game_language_that_cannot_be_downloaded_is_not_chosen(
    qt: QApplication, app: App, error: Exception, said: str
) -> None:
    get_game_items_path("es").unlink()

    def names(language: str) -> None:
        raise error

    window = _starting_window(app, lambda: pytest.fail("the recipes may not be downloaded"), names=names)

    _choose_language(window, "Español")

    assert window.log.toPlainText().splitlines()[1] == said and "segredo" not in window.log.toPlainText()
    assert window.statusBar().currentMessage() == said
    assert app.config.game_language == "pt" and _cost(window, "A") == 400 and window.server.isEnabled()


def test_a_game_language_that_cannot_be_saved_is_not_shown_as_chosen(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    _choose_language(window, "Français")

    assert app.config.game_language == "pt"
    assert window.log.toPlainText().splitlines()[0] == (
        "Error in a data file. The language change was interrupted, and the file below was not changed."
    )
    assert "Problem: disco cheio" in window.log.toPlainText()
    assert window.server.isEnabled()


def test_the_game_language_cannot_change_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window._lock(True)
    assert not window.preferences_action.isEnabled()  # where the game's language is chosen
    window._lock(False)
    assert window.preferences_action.isEnabled()


# ---- the interface's language
def _choose_interface_language(window: RankingWindow, name: str) -> None:
    """Choose the program's language by its name, as Preferences' Save does."""
    window.choose_interface_language(_code(name))


def test_choosing_the_interface_language_changes_every_text_at_once_and_next_time(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app.write_config()
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))
    window.tab.item_search.setText("a")
    before = _window_rows(window)

    _choose_interface_language(window, "Português")

    assert (app.config.interface_language, i18n.language()) == ("pt", "pt")
    assert window.tabs.tabText(0) == "Equipamentos"
    assert window.preferences_action.text() == "Preferências…"
    assert (
        window.tab.table.headerItem().text(LEVEL) == "Nível"
        and _resource_tab(window).table.headerItem().text(1) == "Nível"
    )
    assert list(window.tab.table.shown())[0] == "Classificação"  # the groups too
    group = window.tab.table.topLevelItem(0)
    assert group is not None and group.text(NAME) == "Classificação (1 de 4)"  # with the search kept
    assert window.tab.profession.currentText() == "Ferreiro"
    assert window.tab.sort.itemText(window.tab.sort.findData("cost_per_xp")) == "Custo de manufatura/XP"
    assert window.tab.edit_prices.text() == "Editar preços…"
    assert window.statusBar().currentMessage() == "Idioma do programa: Português."
    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Sim"  # Qt's own buttons too
    assert window.tab.item_search.text() == "a"  # what the player chose stays
    assert app.config.game_language == "pt"
    assert saved_interface_language() == "pt" and load_config().interface_language == "pt"

    _choose_interface_language(window, "English")  # and back

    assert window.tabs.tabText(0) == "Equipment" and _window_rows(window) == before
    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Yes"
    assert saved_interface_language() == "en"


def test_a_window_opened_in_another_language_shows_it(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app.config.interface_language = "en"
    i18n.set_language("en")  # as the window's start does, from state.yaml

    window = _window(app)

    assert window.tabs.tabText(0) == "Equipment"
    assert _resource_tab(window).table.bought_shown()[0][1] == "unknown"


def test_an_interface_language_that_cannot_be_saved_is_still_shown_but_said(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = _window(app)

    _choose_interface_language(window, "Español")

    assert i18n.language() == "es"
    assert window.statusBar().currentMessage().startswith("La elección no se guardó para las próximas veces")


def test_a_longer_profession_name_still_fits_after_a_language_change(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    translate_to(monkeypatch, tmp_path / "locale", "fr", {"smith": "forgeron au nom bien plus long"})
    monkeypatch.setattr(window_module, "save_state", lambda config: None)
    window = _window(app)
    window.show()  # sized to the Portuguese names first
    qt.processEvents()

    _choose_interface_language(window, "Français")

    box = window.tab.profession
    assert box.currentText() == "Forgeron au nom bien plus long"
    # The row is laid out again over several passes of the event loop: its group first, then the box
    deadline = time.monotonic() + 5
    while box.width() <= box.fontMetrics().horizontalAdvance(box.currentText()) and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.005)
    assert box.width() > box.fontMetrics().horizontalAdvance(box.currentText())
    window.close()


# ---------------------------------------------------------------- adding and removing servers
def _servers_shown(window: RankingWindow) -> list[str]:
    return [window.server.itemText(i) for i in range(window.server.count())]


def test_a_server_added_in_the_window_is_chosen_and_kept(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    asked: list[str | None] = []
    names = iter(["a/b", "DRACO", "  Hell Mina "])

    def answer(problem: str | None) -> str:
        asked.append(problem)
        return next(names)

    monkeypatch.setattr(window.servers, "ask_server_name", answer)

    window.add_server_button.click()

    # Each refused name asked again, saying why
    assert asked[0] is None
    assert asked[1] is not None and asked[1].startswith("Invalid server name")
    assert asked[2] == "Draco is already on the server list."
    assert _servers_shown(window) == ["Draco", "Hell Mina"] and window.server.currentData() == "hell mina"
    assert window.statusBar().currentMessage() == "Server Hell Mina added."
    assert load_config().servers == [SERVER, "hell mina"]


def test_adding_a_server_can_be_cancelled(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    monkeypatch.setattr(window.servers, "ask_server_name", lambda problem: None)

    window.add_server_button.click()

    assert _servers_shown(window) == ["Draco"] and app.config.servers == [SERVER]


def test_a_server_removed_in_the_window_keeps_its_prices(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.config.servers = [SERVER, "orukam"]
    app.write_config()
    window = _window(app)
    before = get_resource_prices_path(SERVER).read_bytes()
    questions: list[str] = []

    def confirm(text: str) -> bool:
        questions.append(text)
        return True

    monkeypatch.setattr(window.servers, "confirm_server_removal", confirm)

    window.remove_server_button.click()  # the server chosen: Draco

    assert (
        "Its prices are not deleted" in questions[0]
        and str(server_controller.server_prices_dir(SERVER)) in questions[0]
    )
    assert _servers_shown(window) == ["Orukam"] and window.server.currentData() == "orukam"
    assert window.statusBar().currentMessage() == "Server Draco removed from the list."
    assert load_config().servers == ["orukam"]
    assert get_resource_prices_path(SERVER).read_bytes() == before


def test_removing_a_server_in_the_window_asks_first_and_keeps_the_last_one(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.config.servers = [SERVER, "orukam"]
    window = _window(app)
    monkeypatch.setattr(window.servers, "confirm_server_removal", lambda text: False)

    window.remove_server_button.click()

    assert _servers_shown(window) == ["Draco", "Orukam"] and app.config.servers == [SERVER, "orukam"]

    app.config.servers = [SERVER]
    window = _window(app)
    monkeypatch.setattr(window.servers, "confirm_server_removal", lambda text: pytest.fail("not asked"))

    window.remove_server_button.click()

    assert window.statusBar().currentMessage() == "The only server on the list cannot be removed."
    assert _servers_shown(window) == ["Draco"]


def test_a_server_list_that_cannot_be_saved_is_not_changed_in_the_window(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    app.config.servers = [SERVER, "orukam"]
    window = _window(app)
    monkeypatch.setattr(server_controller, "save_state", full_disk)
    monkeypatch.setattr(window.servers, "ask_server_name", lambda problem: "Hell Mina")
    monkeypatch.setattr(window.servers, "confirm_server_removal", lambda text: True)

    window.add_server_button.click()
    assert window.statusBar().currentMessage().startswith("The server list was not saved")
    window.remove_server_button.click()

    assert window.statusBar().currentMessage().startswith("The server list was not saved")
    assert _servers_shown(window) == ["Draco", "Orukam"] and app.config.servers == [SERVER, "orukam"]


def test_choosing_the_same_interface_language_changes_nothing(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.statusBar().showMessage("before")

    _choose_interface_language(window, "English")

    assert window.statusBar().currentMessage() == "before"


@pytest.mark.parametrize(
    "language, yes", [("pt", "&Sim"), ("en", "&Yes"), ("fr", "&Oui"), ("es", "&Sí"), ("de", "&Ja")]
)
def test_qts_own_buttons_follow_the_interface_language(qt: QApplication, language: str, yes: str) -> None:
    qt_texts.translate_qt(language)

    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == yes
    qt_texts.translate_qt("pt")


def _untranslated_widgets(root: QWidget) -> list[str]:
    """The texts of ``root`` and its widgets (in ``Pseudo``) that were never translated: every
    label, button, tooltip, placeholder, tab, header and list entry. The lists of servers and
    languages hold names, as the program's name on the band, and the price fields hold prices: none is
    translated."""
    # The program's name on the band is a name too
    names: tuple[QWidget, ...] = ()
    if isinstance(root, RankingWindow):
        names = (root.server, root.header.wordmark)
    elif isinstance(root, PreferencesDialog):
        names = (root.interface_language_box, root.game_language_box)
    elif isinstance(root, SettingsDialog):
        names = (root.server, root.abort_key_box)  # an address as placeholder, and the names of keys
    texts: list[str] = [root.windowTitle()] if root.windowTitle() != "Dofus Profits" else []
    for widget in [root, *root.findChildren(QWidget)]:
        if widget in names or widget.objectName().startswith("qt_"):
            continue
        texts.append(widget.toolTip())
        if isinstance(root, TipsDialog) and widget is root.list:
            texts.extend(root.shown_tips())  # a rich-text list: its markup is not read
        elif isinstance(widget, (QLabel, QAbstractButton)):
            texts.append(widget.text())
        if isinstance(widget, QLineEdit):
            texts.append(widget.placeholderText())
        if isinstance(widget, QComboBox):
            texts.extend(widget.itemText(i) for i in range(widget.count()))
        if isinstance(widget, QTabWidget):
            texts.extend(widget.tabText(i) for i in range(widget.count()))
        if isinstance(widget, QTreeWidget):
            header = widget.headerItem()
            texts.extend(header.text(i) for i in range(widget.columnCount()))
            rows = [widget.topLevelItem(i) for i in range(widget.topLevelItemCount())]
            texts.extend(row.text(0) for row in rows if row is not None)
    left = []
    for text in texts:
        bare = re.sub(r"\[[^\]]*\]|[\d\W_]", "", text.replace(OPEN, "").replace(CLOSE, ""))
        if bare and not text.startswith(OPEN):
            left.append(text)
    return left


def test_every_text_of_the_window_is_translated(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    window = _window(app)
    window.show_prices()

    assert _untranslated_widgets(window) == []
    window.settings_menu.aboutToShow.emit()
    menu = [window.settings_menu.title(), *(a.text() for a in window.settings_menu.actions() if not a.isSeparator())]
    assert [text for text in menu if not text.startswith(OPEN)] == []
    assert window.statusBar().currentMessage().startswith(OPEN)
    assert window.progress.format().startswith(OPEN)
    assert window.log.placeholderText().startswith(OPEN)
    assert window.tab.data is not None
    dialogs: list[QWidget] = [
        PriceDialog(window.tab.data, app.id("E"), game_language="pt"),
        ResourcePriceDialog(window.tab.data, [app.id("Ferro")], game_language="pt"),
        ResourcePriceDialog(window.tab.data, [app.id("Ferro"), app.id("Ferro")], game_language="pt"),
        PriceListDialog("Price", "equipment", [PriceRequest("A", "A", None)], game_language="pt"),
        SettingsDialog(app.config),
        PreferencesDialog("system", 100, "en", "pt"),
        TipsDialog(),
    ]
    help_menu = [window.help_menu.title(), *(a.text() for a in window.help_menu.actions())]
    assert [text for text in help_menu if not text.startswith(OPEN)] == []
    for dialog in dialogs:
        assert _untranslated_widgets(dialog) == [], dialog


# ---- the menu bar's Help
def test_help_tips_shows_the_tips_with_the_sorts_named_as_in_sort_by(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(app)
    shown: list[list[str]] = []

    def show(dialog: TipsDialog) -> QDialog.DialogCode:
        shown.append(dialog.shown_tips())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(TipsDialog, "exec", show)
    assert (window.help_menu.title(), [a.text() for a in window.help_menu.actions()]) == ("&Help", ["Tips…"])
    window.tips_action.trigger()

    assert len(shown) == 1 and shown[0] == tips()
    sorts = [window.tab.sort.itemText(i) for i in range(window.tab.sort.count())]
    assert {"Manufacturing cost/XP", "Profit/XP", "min(Price, Manufacturing cost)"} <= set(sorts)
    assert "Manufacturing cost/XP" in shown[0][2] and "Profit/XP" in shown[0][2]
    assert "min(Price, Manufacturing cost)" in shown[0][3]


# ---- a newer version of the program
def _look_for_version(app: App, monkeypatch: pytest.MonkeyPatch, current: str | None, newer: str | None) -> Any:
    """The window once it has looked, and the versions it asked about."""
    asked: list[str] = []

    def newer_version(version: str) -> str | None:
        asked.append(version)
        return newer

    monkeypatch.setattr(package_entries_module, "package_version", lambda: current)
    monkeypatch.setattr(package_entries_module, "newer_version", newer_version)
    window = RankingWindow(app.config, start=lambda work: work())
    assert not window.new_version_action.isVisible()
    window.package.look_for_new_version()
    return window, asked


def test_a_newer_version_is_shown_in_the_menu_bar_and_opens_its_page(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, asked = _look_for_version(app, monkeypatch, "1.0.1", "1.1.0")
    action = window.new_version_action
    assert asked == ["1.0.1"]
    assert action.isVisible() and action in window.menuBar().actions()
    assert action.text() == "Download version 1.1.0"

    opened: list[str] = []
    opens = True

    def open_url(url: QUrl) -> bool:
        opened.append(url.toString())
        return opens

    monkeypatch.setattr(QDesktopServices, "openUrl", open_url)
    action.trigger()
    assert opened == [DOWNLOAD_PAGE]
    assert not window.status.shows_error

    opens = False
    action.trigger()
    assert window.status.shows_error
    assert DOWNLOAD_PAGE in window.statusBar().currentMessage()


def test_a_newer_version_is_said_in_the_language_chosen_after_it_was_found(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _asked = _look_for_version(app, monkeypatch, "1.0.1", "1.1.0")
    _choose_interface_language(window, "Português")
    assert window.new_version_action.text() == "Baixar a versão 1.1.0"
    assert window.new_version_action.isVisible()


def test_nothing_is_shown_without_a_newer_version(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window, asked = _look_for_version(app, monkeypatch, "1.0.1", None)
    assert asked == ["1.0.1"] and not window.new_version_action.isVisible()


def test_the_source_code_does_not_look_for_a_version(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, asked = _look_for_version(app, monkeypatch, None, "9.0.0")
    assert asked == [] and not window.new_version_action.isVisible()


# ---- the menu bar's View, in the Linux package
def test_the_packaged_program_goes_in_the_application_menu_and_out(
    qt: QApplication, app: App, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not _window(app).menu_entry_action.isVisible()  # from the source code, a script does it

    program = tmp_path / "DofusProfits"
    monkeypatch.setattr(desktop_entry, "packaged_program", lambda: program)
    monkeypatch.setattr(desktop_entry, "applications_dir", lambda: tmp_path / "applications")
    window = _window(app)
    action = window.menu_entry_action
    window.view_menu.aboutToShow.emit()
    assert action.isVisible() and not action.isChecked()

    action.trigger()
    assert desktop_entry.installed(program)
    assert window.statusBar().currentMessage().startswith("Added to the application menu")
    window.view_menu.aboutToShow.emit()
    assert action.isChecked()

    action.trigger()
    assert not desktop_entry.entry_path().exists()
    assert window.statusBar().currentMessage() == "Removed from the application menu."

    (tmp_path / "applications").rmdir()
    (tmp_path / "applications").write_text("a file where the folder goes", encoding="utf-8")
    action.trigger()
    assert window.status.shows_error
    window.view_menu.aboutToShow.emit()
    assert not action.isChecked()


def test_the_tips_stay_open_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = _window(app)

    window._lock(True)
    assert window.tips_action.isEnabled()  # it only reads
    window._lock(False)


# ---- the menu bar's Settings
def _menu_texts(window: RankingWindow) -> list[str]:
    """The Settings menu's entries, as the player reads them."""
    return [action.text() for action in window.settings_menu.actions() if not action.isSeparator()]


def test_the_settings_menu_offers_its_tabs_and_the_recipe_update(qt: QApplication, app: App) -> None:
    window = _window(app)

    assert window.settings_menu.title() == "&Settings"
    assert _menu_texts(window) == [
        "Freshness thresholds…",
        "Notifications…",
        "Sale tax…",
        "XP sorts…",
        "Reading from the game…",
        "Update the recipes from the API now",
    ]


def test_a_recipe_update_is_refused_while_the_last_download_is_recent(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    app.write_config()
    app.clock.advance(hours=2)
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window.settings_menu.aboutToShow.emit()

    assert window.recipes_action.text() == "Update the recipes from the API now (possible again in 10 h 00 min)"
    assert not window.recipes_action.isEnabled()
    window.downloads.request_recipes_update()  # as from a shortcut, or a menu left open past the end of the wait
    assert window.statusBar().currentMessage() == "The recipes can be updated from the API again in 10 h 00 min."
    assert not window.updating_recipes


def test_a_recipe_update_asked_for_runs_as_at_start(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    app.write_config()
    app.clock.advance(hours=12)
    pending: list[Callable[[], None]] = []
    window = _starting_window(
        app, lambda: app.write_recipes("smith", {"A": {"level": 10, "recipe": {"Ferro": 7}}}), pending
    )
    window.settings_menu.aboutToShow.emit()
    assert window.recipes_action.isEnabled()

    window.recipes_action.trigger()

    # Locked and empty meanwhile, the settings too
    assert window.updating_recipes and window.tab.table.shown() == {}
    assert window.tab.table.empty_text == "Updating the recipes from the API…"
    assert not (window.server.isEnabled() or window.thresholds_action.isEnabled() or window.recipes_action.isEnabled())
    pending.pop()()
    assert window.log.toPlainText() == "Updating the recipes from the API…\nRecipes updated from the API."
    assert _cost(window, "A") == 7 and window.thresholds_action.isEnabled()
    assert load_config().last_api_update == app.clock.current
    assert not window.recipes_action.isEnabled()  # until the cooldown is over again


def test_a_failed_recipe_update_asked_for_says_why(qt: QApplication, app: App) -> None:
    def offline() -> None:
        raise ApiError("sem rede")

    window = _starting_window(app, offline)
    window.downloads.request_recipes_update()

    assert window.log.toPlainText().splitlines()[1:] == [
        "The recipes could not be updated from the API: sem rede. The local data was kept."
    ]
    assert window.recipes_action.text() == "Update the recipes from the API now (possible again in 30 minutes)"


def test_the_settings_cannot_change_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = _window(app)

    window._lock(True)
    assert not any(
        a.isEnabled() for a in (window.thresholds_action, window.notifications_action, window.recipes_action)
    )
    window._lock(False)
    assert all(a.isEnabled() for a in (window.thresholds_action, window.notifications_action, window.recipes_action))


def test_settings_chosen_in_the_window_are_saved_and_used(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    tabs: list[int] = []

    def chosen(
        tab: int,
    ) -> ChosenSettings:
        tabs.append(tab)
        return ChosenSettings(
            Thresholds(6, 1, 48),
            None,
            2,
            24,
            NotificationOptions(),
            ReadingOptions(),
        )

    monkeypatch.setattr(window.settings, "ask_settings", chosen)
    window.notifications_action.trigger()

    assert tabs == [NOTIFICATIONS_TAB] and window.statusBar().currentMessage() == "Settings saved."
    loaded = load_config()
    assert loaded.thresholds == Thresholds(6, 1, 48)


def test_settings_cancelled_change_nothing(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_config()
    window = _window(app)
    monkeypatch.setattr(window.settings, "ask_settings", lambda tab: None)

    window.thresholds_action.trigger()

    assert "thresholds" not in get_state_path().read_text(encoding="utf-8")
    assert app.config.thresholds == Thresholds(12, 2, 24)


def test_settings_that_cannot_be_saved_are_said(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(settings_controller, "save_state", full_disk)
    window = _window(app)
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(Thresholds(6, 1, 48), None, 2, 24, NotificationOptions(), ReadingOptions()),
    )

    window.settings.open_settings()

    assert window.statusBar().currentMessage().startswith("The settings were not saved:")
    assert app.config.thresholds == Thresholds(12, 2, 24)


def test_settings_accepted_as_they_were_do_nothing(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    monkeypatch.setattr(window.settings, "ask_settings", lambda tab: ChosenSettings.of(app.config))
    window.statusBar().showMessage("before")

    window.settings.open_settings()

    assert window.statusBar().currentMessage() == "before"


def test_a_setting_refused_is_said_and_changes_nothing(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(app)
    before = ChosenSettings.of(app.config)
    monkeypatch.setattr(window.settings, "ask_settings", lambda tab: replace(before, sale_tax_percent=1000))

    window.settings.open_settings()

    assert window.status.shows_error
    assert window.status.currentMessage().startswith("Enter a whole percentage")
    assert ChosenSettings.of(app.config) == before


# ---- the settings dialog
def _settings_dialog(app: App, tab: int = THRESHOLDS_TAB) -> SettingsDialog:
    """The dialog on the test server."""
    app.write_config()
    return SettingsDialog(app.config, tab=tab)


def _opened_on(qt: QApplication, app: App, tab: int) -> SettingsDialog:
    """The dialog shown, opened on ``tab``."""
    dialog = _settings_dialog(app, tab=tab)
    dialog.show()
    qt.processEvents()
    return dialog


def test_the_dialog_shows_every_tab_and_is_as_tall_as_the_tab_shown(qt: QApplication, app: App) -> None:
    tabs = range(_opened_on(qt, app, THRESHOLDS_TAB).tabs.count())
    sizes = {}  # each tab's size when the dialog opens on it
    for tab in tabs:
        dialog = _opened_on(qt, app, tab)
        bar = dialog.tabs.tabBar()
        assert bar.width() >= bar.sizeHint().width()  # every tab's name in sight, none behind scroll buttons
        sizes[tab] = dialog.size()
        dialog.close()
    assert len({size.width() for size in sizes.values()}) == 1  # one width, the widest tab's
    assert len({size.height() for size in sizes.values()}) > 1  # the tabs are not all as tall

    for first in tabs:  # from any tab to any other, the size it opens with
        dialog = _opened_on(qt, app, first)
        for tab in [*tabs, first]:
            dialog.tabs.setCurrentIndex(tab)
            qt.processEvents()
            assert dialog.size() == sizes[tab], (first, tab)
        dialog.close()


def test_the_dialog_shows_the_thresholds_within_what_may_be_saved(qt: QApplication, app: App) -> None:
    dialog = _settings_dialog(app)

    assert dialog.tabs.currentIndex() == THRESHOLDS_TAB
    assert {key: box.value() for key, box in dialog.hours.items()} == {
        "item_update_hours": 12,
        "resource_update_hours": 2,
        "api_update_hours": 24,
    }
    assert dialog.hours["api_update_hours"].minimum() == API_COOLDOWN_HOURS
    dialog.hours["api_update_hours"].setValue(1)
    assert dialog.thresholds == Thresholds(12, 2, API_COOLDOWN_HOURS)


def test_the_dialogs_restore_defaults_puts_config_yamls_back_in_the_fields(qt: QApplication, app: App) -> None:
    dialog = _settings_dialog(app)
    app.config.thresholds = Thresholds(1, 1, 100)  # as the player saved them
    dialog = SettingsDialog(app.config)

    dialog.restore_defaults()

    assert dialog.thresholds == Thresholds(12, 2, 24)
    assert app.config.thresholds == Thresholds(1, 1, 100)  # nothing saved before Save


def test_a_manufacturing_cost_with_manufactured_ingredients_is_marked_and_names_them_when_pointed_at(
    qt: QApplication,
) -> None:
    table = RankingTable()
    manufactured = Valuation(price=2000, manufacturing_cost=500, manufactured_ingredients=("Minor Locker",))
    bought = Valuation(price=2000, manufacturing_cost=500)

    table.fill(Ranking([Row(1, "Locker", 100, manufactured), Row(2, "Espada", 10, bought)], [], []), turned=False)

    cells = {row.text(NAME): (row.text(COST), row.toolTip(COST)) for row in _table_rows(table)}
    assert cells == {
        "[Locker]": ("500\u00a0₭ ⚒", "Manufacturing, not buying: [Minor Locker]"),
        "[Espada]": ("500\u00a0₭", ""),
    }


def _ages(window: RankingWindow) -> dict[str, tuple[str, str]]:
    """Each item's name -> the ages of its price and of its cost, as shown."""
    return {row.text(NAME)[1:-1]: (row.text(PRICE_AGE), row.text(COST_AGE)) for row in _table_rows(window.tab.table)}


def test_each_price_shows_its_age_and_each_cost_that_of_its_oldest_ingredient(qt: QApplication, app: App) -> None:
    recipe = {"level": 10, "recipe": {"Ferro": 1, "Ouro": 1}}
    app.write_recipes("smith", {"A": recipe, "B": recipe, "C": {"level": 10, "recipe": {"Prata": 1}}})
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(0.5)}, "Ouro": {"price": 1, "time_updated": ts(72)}})
    app.write_items("smith", {"A": {"price": 10, "time_updated": ts(5)}, "B": {"price": 10}})
    window = _window(app)

    assert _ages(window) == {"A": ("5 h", "3 d"), "B": ("unknown", "3 d"), "C": ("", "")}
    row = next(row for row in _table_rows(window.tab.table) if row.text(NAME) == "[A]")
    assert "[Ouro]" in row.toolTip(COST_AGE) and "threshold of 2 h" in row.toolTip(COST_AGE)
    assert "threshold" not in row.toolTip(PRICE_AGE)  # 5 h, under the 12 of an item's price
    palette = theme.current()
    assert row.foreground(PRICE_AGE).color().name().upper() == palette.ink_muted.upper()
    assert row.foreground(COST_AGE).color().name().upper() == palette.ink.upper()


def test_clicking_an_age_puts_the_oldest_prices_on_top_then_the_newest(qt: QApplication, app: App) -> None:
    app.write_items("smith", {n: {"price": 1000, "time_updated": ts(h)} for n, h in {"A": 5, "B": 50, "C": 1}.items()})
    window = _window(app)

    _click_header(window, PRICE_AGE)
    assert window.tab.table.shown()[RANKED] == ["B", "A", "C"]
    assert _arrow(window) == (PRICE_AGE, Qt.SortOrder.DescendingOrder)
    assert window.tab.sort.placeholderText() == "Age of the price"  # both columns are titled Age

    _click_header(window, PRICE_AGE)
    assert window.tab.table.shown()[RANKED] == ["C", "A", "B"]
    _click_header(window, COST_AGE)
    assert window.tab.sort.placeholderText() == "Age of the manufacturing cost"


def test_the_hammer_stands_right_before_the_cost(dressed: QApplication) -> None:
    table = RankingTable()
    table.resize(1400, 200)
    marked = Valuation(price=2000, manufacturing_cost=500, manufactured_ingredients=("Minor Locker",))
    plain = Valuation(price=2000, manufacturing_cost=500)
    table.fill(Ranking([Row(1, "A", 1, marked), Row(2, "B", 1, plain)], [], []), turned=False)
    table.show()
    dressed.processEvents()
    left, width = table.columnViewportPosition(COST), table.columnWidth(COST)

    def drawn(row: QTreeWidgetItem) -> list[int]:
        """The columns of pixels with something drawn, from the cell's left."""
        image = table.viewport().grab(table.visualItemRect(row).adjusted(0, 2, 0, -2)).toImage()
        empty = image.pixelColor(left + 1, image.height() // 2)
        return [x for x in range(width) if any(image.pixelColor(left + x, y) != empty for y in range(image.height()))]

    with_hammer, without = (drawn(row) for row in _table_rows(table))
    assert with_hammer[-1] == without[-1]  # the numbers still line up
    assert 0 < without[0] - with_hammer[0] <= icons.icon_size() + 2 * theme.TIGHT


def test_the_ages_grow_while_the_window_stays_open(qt: QApplication, app: App) -> None:
    window = _window(app)
    assert _ages(window)["A"] == ("1 h", "1 h")

    app.clock.advance(hours=12)
    window.tab.table.show_ages()

    assert _ages(window)["A"] == ("13 h", "13 h")
    row = next(row for row in _table_rows(window.tab.table) if row.text(NAME) == "[A]")
    assert "threshold of 12 h" in row.toolTip(PRICE_AGE)


def test_other_thresholds_say_at_once_which_ages_are_old(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(app)
    config = app.config
    chosen = ChosenSettings(
        Thresholds(1, 1, 24), config.window_notifications, config.sale_tax_percent, config.xp_level_window,
        config.notification_options, config.reading_options,
    )  # fmt: skip
    monkeypatch.setattr(window.settings, "ask_settings", lambda _tab: chosen)

    window.settings.open_settings()

    assert all(
        "threshold of 1 h" in row.toolTip(PRICE_AGE) for row in _table_rows(window.tab.table) if row.text(PRICE_AGE)
    )


def _table_rows(table: RankingTable) -> list[QTreeWidgetItem]:
    """Every item's row of ``table``, in every group."""
    rows: list[QTreeWidgetItem] = []
    for i in range(table.topLevelItemCount()):
        header = table.topLevelItem(i)
        assert header is not None
        rows += [child for j in range(header.childCount()) if (child := header.child(j)) is not None]
    return rows


# ---- the theme and the log
@pytest.fixture
def dressed(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[QApplication]:
    """The application undressed again once the test is over, as the other tests know it."""
    monkeypatch.setattr(theme, "_current", theme.IVORY)
    monkeypatch.setattr(theme, "_scale", 1.0)
    font = qt.font()
    yield qt
    qt.setFont(font)
    qt.setStyleSheet("")
    qt.setPalette(QPalette())
    qt.styleHints().setColorScheme(Qt.ColorScheme.Unknown)


def _profit_colour(window: RankingWindow) -> str:
    """The colour of the first ranked item's profit."""
    group = window.tab.table.topLevelItem(0)
    assert group is not None and group.childCount()
    row = group.child(0)
    assert row is not None
    return row.foreground(PROFIT).color().name().upper()


def test_choosing_a_theme_dresses_the_window_at_once_and_next_time(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    assert window.theme_actions["system"].isChecked()
    assert _profit_colour(window) in (theme.IVORY.profit, theme.IVORY.loss)

    window.theme_actions["dark"].trigger()

    assert theme.current() is theme.EBONY and theme.EBONY.page in dressed.styleSheet()
    assert _profit_colour(window) in (theme.EBONY.profit, theme.EBONY.loss)  # the rows coloured again
    assert window.theme_actions["dark"].isChecked() and not window.theme_actions["system"].isChecked()
    assert window.statusBar().currentMessage() == "Theme: Dark."
    assert load_config().theme == "dark"

    window.statusBar().showMessage("before")
    window.appearance.choose_theme("dark")  # the same again: nothing changes

    assert window.statusBar().currentMessage() == "before"


def test_a_theme_that_cannot_be_saved_is_still_shown_but_said(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = _window(app)

    window.theme_actions["light"].trigger()

    assert theme.current() is theme.IVORY and theme.IVORY.page in dressed.styleSheet()
    assert window.statusBar().currentMessage().startswith("The choice was not saved for next time")


def test_the_window_follows_the_system_while_its_theme_is_the_systems(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(app)
    dark = [False]
    monkeypatch.setattr(theme, "system_is_dark", lambda: dark[0])

    dark[0] = True
    window.appearance.follow_system()

    assert theme.current() is theme.EBONY
    assert _profit_colour(window) in (theme.EBONY.profit, theme.EBONY.loss)

    app.config.theme = "light"  # chosen by the player: the system no longer counts
    dark[0] = False
    window.appearance.follow_system()
    dark[0] = True
    window.appearance.follow_system()

    assert theme.current() is theme.EBONY  # unchanged: nothing was dressed again


def test_the_font_size_saved_in_preferences_is_shown_at_once_and_next_time(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    search_width = window.tab.item_search.width()

    def save_150(dialog: PreferencesDialog) -> QDialog.DialogCode:
        assert dialog.font_size == 100
        dialog.size_box.setValue(150)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PreferencesDialog, "exec", save_150)

    window.preferences_action.trigger()

    large = theme.TEXT_PT * 1.5
    assert window.tab.table.font().pointSizeF() == large
    assert window.header.wordmark.font().pointSizeF() == theme.WORDMARK_PT * 1.5
    assert window.tab.item_search.maximumWidth() > search_width
    group = window.tab.table.topLevelItem(0)
    assert group is not None and group.font(0).pointSizeF() == theme.GROUP_PT * 1.5
    assert window.statusBar().currentMessage() == "Font size: 150%."
    assert load_config().font_size == 150

    window.statusBar().showMessage("before")
    window.appearance.choose_font_size(150)  # the same again: nothing changes

    assert window.statusBar().currentMessage() == "before"


def test_preferences_cancelled_change_nothing(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    monkeypatch.setattr(PreferencesDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected)

    window.preferences_action.trigger()

    assert app.config.font_size == 100


def test_preferences_restore_the_default_size(qt: QApplication) -> None:
    dialog = PreferencesDialog("dark", 130, "fr", "pt")

    dialog.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).click()

    assert dialog.font_size == 100 and dialog.theme == "system"
    assert dialog.interface_language == "fr" and dialog.game_language == "pt"  # who plays, not the look


def test_a_font_size_that_cannot_be_saved_is_still_shown_but_said(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = _window(app)

    window.appearance.choose_font_size(120)

    assert window.tab.table.font().pointSizeF() == theme.TEXT_PT * 1.2
    assert window.statusBar().currentMessage().startswith("The choice was not saved for next time")


def test_the_theme_is_previewed_and_put_back_when_preferences_are_cancelled(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    seen: list[str] = []

    def cancel(dialog: PreferencesDialog) -> QDialog.DialogCode:
        dialog.theme_box.setCurrentIndex(dialog.theme_box.findData("dark"))
        seen.append(theme.current().name)
        window.appearance.follow_system()  # the preview is kept while the dialog is open
        seen.append(theme.current().name)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(PreferencesDialog, "exec", cancel)

    window.preferences_action.trigger()

    assert seen == ["dark", "dark"] and theme.current() is theme.IVORY
    assert app.config.theme == "system" and window.theme_actions["system"].isChecked()
    assert not get_state_path().exists() or "theme: dark" not in get_state_path().read_text(encoding="utf-8")


def test_preferences_save_the_theme_and_both_languages(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    app.name_in("en", {"A": "A in English"})
    window = _window(app)

    def save(dialog: PreferencesDialog) -> QDialog.DialogCode:
        assert (dialog.theme, dialog.interface_language, dialog.game_language) == ("system", "en", "pt")
        dialog.theme_box.setCurrentIndex(dialog.theme_box.findData("dark"))
        dialog.interface_language_box.setCurrentIndex(dialog.interface_language_box.findData("pt"))
        dialog.game_language_box.setCurrentIndex(dialog.game_language_box.findData("en"))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PreferencesDialog, "exec", save)

    window.preferences_action.trigger()

    assert theme.current() is theme.EBONY and window.theme_actions["dark"].isChecked()
    assert window.tabs.tabText(0) == "Equipamentos"
    assert "[A in English]" in [row[0] for rows in _window_rows_translated(window) for row in rows]
    loaded = load_config()
    assert (loaded.theme, loaded.interface_language, loaded.game_language) == ("dark", "pt", "en")


def _window_rows_translated(window: RankingWindow) -> list[list[tuple[str]]]:
    """The names in each group of the tab shown, whatever the language of the values."""
    table = window.tab.table
    groups = [table.topLevelItem(i) for i in range(table.topLevelItemCount())]
    return [
        [(child.text(NAME),) for j in range(group.childCount()) if (child := group.child(j)) is not None]
        for group in groups
        if group is not None
    ]


def test_ctrl_comma_opens_preferences_and_no_longer_the_thresholds(qt: QApplication, app: App) -> None:
    window = _window(app)

    assert QKeySequence("Ctrl+,") in window.preferences_action.shortcuts()
    assert window.thresholds_action.shortcuts() == []


# ---- what is remembered for the next run
def test_the_window_remembers_its_size_and_each_tabs_choices(qt: QApplication, app: App) -> None:
    app.write_config()
    window = _window(app)
    window.resize(780, 550)
    window.tab.profession.setCurrentIndex(window.tab.profession.findData("tailor"))
    window.tab.first_level.setValue(3)
    window.tab.last_level.setValue(40)
    _choose_sort(window, "level")
    resources = _resource_tab(window)
    resources.sort.setCurrentIndex(resources.sort.findData("min_price_or_cost"))
    resources.user_level.setValue(70)

    window.close()
    app.config = load_config()
    again = _window(app)

    assert (again.width(), again.height()) == (780, 550)
    assert again.tab.profession.currentData() == "tailor"
    assert (again.tab.first_level.value(), again.tab.last_level.value()) == (3, 40)
    assert again.tab.chosen_sort().id == "level" and not again.tab.turned_around()
    assert _resource_tab(again).chosen_sort().id == "min_price_or_cost"
    assert _resource_tab(again).user_level.value() == 70


def test_a_remembered_profession_not_offered_yet_is_chosen_once_it_is(qt: QApplication, app: App) -> None:
    app.config.tabs = {"equipment": TabChoices(profession="tailor", sort="roi", turned=True)}
    window = _window(app)
    assert window.tab.profession.currentData() == "tailor" and window.tab.turned_around()

    page = window.tab
    page.offer_professions(["smith"], every=False)  # its recipes are not there for now
    assert page.profession.currentData() == "smith" and page.choices().profession == "tailor"
    page.offer_professions(["smith", "tailor"], every=False)

    assert page.profession.currentData() == "tailor"


def test_closing_with_nothing_changed_writes_nothing(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    window.close()
    monkeypatch.setattr(window_module, "save_state", lambda config: pytest.fail("nothing changed"))

    window.close()


def test_choices_that_cannot_be_saved_do_not_keep_the_window_open(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = _window(app)
    window.show()

    assert window.close()

    assert "were not saved for next time" in caplog.text


# ---- the notifications tab
def test_the_notifications_tab_saves_a_topic_made_up(qt: QApplication, app: App) -> None:
    app.config.local_notifications = None
    app.write_config()
    dialog = SettingsDialog(app.config, tab=NOTIFICATIONS_TAB)
    assert dialog.tabs.currentIndex() == NOTIFICATIONS_TAB and dialog.topic.text() == ""

    dialog.generate_button.click()

    settings = dialog.notifications
    assert settings is not None and settings.server == "https://ntfy.sh"
    assert re.fullmatch(r"dofus-profits-[0-9a-f]{16}", settings.topic)


@pytest.mark.parametrize(
    "topic, server, refusal",
    [("meu tópico", "", "A topic is made of"), ("ok", "http://ntfy.sh", "The server must be")],
)
def test_wrong_notification_fields_keep_the_dialog_open(
    qt: QApplication, app: App, topic: str, server: str, refusal: str
) -> None:
    app.config.local_notifications = None
    dialog = SettingsDialog(app.config)
    dialog.topic.setText(topic)
    dialog.server.setText(server)

    dialog.save.click()

    assert dialog.result() == QDialog.DialogCode.Rejected and dialog.tabs.currentIndex() == NOTIFICATIONS_TAB
    assert dialog.outcome.text().startswith(refusal)
    dialog.test_button.click()  # nor is anything sent to them
    assert dialog.outcome.text().startswith(refusal)


@pytest.mark.parametrize("sent, said", [(True, "Sent."), (False, "It could not be sent")])
def test_a_test_notification_goes_to_the_topic_typed_before_it_is_saved(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, sent: bool, said: str
) -> None:
    app.config.local_notifications = None
    sends: list[NotificationSettings] = []

    def send(*, settings: NotificationSettings, title: str, message: str) -> bool:
        sends.append(settings)
        return sent

    monkeypatch.setattr(settings_dialog_module, "send_notification", send)
    dialog = SettingsDialog(app.config, start=lambda work: work())
    dialog.test_button.click()
    assert dialog.outcome.text() == "Enter or generate a topic first." and not sends

    dialog.topic.setText("abc")
    dialog.server.setText("https://ntfy.example.com/")
    dialog.test_button.click()

    assert sends == [NotificationSettings("abc", "https://ntfy.example.com")]
    assert dialog.outcome.text().startswith(said) and dialog.test_button.isEnabled()
    assert app.config.window_notifications is None


def test_local_yamls_topic_is_shown_and_not_changed_in_the_window(qt: QApplication, app: App) -> None:
    app.config.window_notifications = NotificationSettings("saved-before")
    dialog = SettingsDialog(app.config)

    assert dialog.topic.text() == "dofus-profits-teste" and dialog.topic.isReadOnly()
    assert not dialog.generate_button.isEnabled()
    assert dialog.notifications == NotificationSettings("saved-before")


def test_the_settings_saved_include_the_notifications(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    chosen = NotificationSettings("abc")
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(
            app.config.thresholds,
            chosen,
            2,
            24,
            NotificationOptions(),
            ReadingOptions(),
        ),
    )

    window.notifications_action.trigger()

    assert load_config().window_notifications == chosen


def test_the_notifications_numbers_chosen_in_the_dialog_are_saved(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)

    def fill(dialog: SettingsDialog) -> QDialog.DialogCode:
        dialog.after_reads_box.setValue(0)
        dialog.best_items_box.setValue(5)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", fill)
    window.notifications_action.trigger()

    assert load_config().notification_options == NotificationOptions(after_reads=0, best_items=5)
    dialog = _settings_dialog(app)
    assert dialog.notification_options == NotificationOptions(after_reads=0, best_items=5)
    dialog.restore_defaults()
    assert dialog.notification_options == NotificationOptions()


def test_the_stop_key_and_waits_chosen_in_the_dialog_are_saved_and_used(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)

    def fill(dialog: SettingsDialog) -> QDialog.DialogCode:
        assert dialog.tabs.currentIndex() == READING_TAB
        dialog.abort_key_box.setCurrentText("F12")
        dialog.search_wait_box.setValue(10)
        dialog.panel_wait_box.setValue(8)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", fill)
    window.reading_action.trigger()

    chosen = ReadingOptions("F12", 10, 8)
    assert load_config().reading_options == chosen
    assert "F12" in how_prices_come(app.config) or not app.config.automation
    dialog = _settings_dialog(app)
    assert dialog.reading_options == chosen
    dialog.restore_defaults()
    assert dialog.reading_options == ReadingOptions()


def test_the_log_is_folded_away_until_something_is_written_in_it(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.show()

    assert window.log.isHidden() and not window.log_toggle.isChecked()

    window.log.appendPlainText("Reading the Equipment market…")

    assert not window.log.isHidden() and window.log_toggle.arrowType() == Qt.ArrowType.DownArrow

    window.log_toggle.click()  # folded by the player

    assert window.log.isHidden() and window.log_toggle.arrowType() == Qt.ArrowType.RightArrow
    assert window.log.toPlainText() == "Reading the Equipment market…"  # still there


def test_update_prices_is_the_main_action_and_the_band_holds_the_server(qt: QApplication, app: App) -> None:
    window = _window(app)

    assert window.update_prices.property("role") == "primary"
    band = window.header
    for widget in (window.server, window.add_server_button, window.remove_server_button):
        assert widget.parentWidget() is band


# ---- reading the table, and the window with the keyboard
def _keys(window: RankingWindow, keys: str, qt: QApplication) -> None:
    """Press ``keys`` (as Ctrl+F) in the window, on what has the focus."""
    QTest.keySequence(window, QKeySequence(keys))
    qt.processEvents()


def test_the_window_opens_ready_to_search_and_its_keys_do_the_rest(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.show()
    window.activateWindow()
    qt.processEvents()
    assert window.focusWidget() is window.tab.item_search

    _keys(window, "Ctrl+3", qt)
    assert window.tab.kind == "resources"
    _keys(window, "Ctrl+1", qt)
    assert window.tab.kind == "equipment"
    window.tab.item_search.setText("A")
    window.tab.table.setFocus()
    _keys(window, "Ctrl+F", qt)
    assert window.focusWidget() is window.tab.item_search and window.tab.item_search.selectedText() == "A"
    _keys(window, "Ctrl+L", qt)
    QTest.qWait(200)  # the button shows itself pressed for a moment, as a click on it would
    assert window.log.isVisible()
    for button in (window.update_prices, window.tab.update_selected):
        assert button.shortcut().toString() in button.toolTip()  # the keys are said where the button is


def test_enter_on_an_item_edits_its_prices(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    window.show()
    opened: list[str] = []

    def record(dialog: PriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(PriceDialog, "exec", record)
    window.activateWindow()
    _select(window, "A")
    window.tab.table.setFocus()
    qt.processEvents()
    QTest.keyClick(window.tab.table, Qt.Key.Key_Return)

    assert len(opened) == 1


def test_the_price_dialog_opens_on_the_first_price_and_ends_on_close(
    qt: QApplication, app: App, copied: list[str]
) -> None:
    dialog = _dialog(qt, app)

    first = dialog.fields[0].edit
    assert dialog.focusWidget() is first and copied == ["E"]
    for _field in dialog.fields:  # Tab: each price, then Close
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
    last = dialog.focusWidget()
    assert isinstance(last, QPushButton) and last.text() == "Close"


def _explained(window: RankingWindow) -> str:
    """What the table says in the place of its rows: "" when it has some."""
    table = window.tab.table
    table.grab()  # drawn without an error
    return table.accessibleDescription()


def test_an_empty_table_says_why(qt: QApplication, app: App) -> None:
    app.write_recipes("smith", {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()})
    app.write_items("smith", {n: {"price": price, "time_updated": ts(1)} for n, (_, price, _) in ITEMS.items()})
    window = _window(app)
    window.show()
    assert _explained(window) == ""

    window.tab.item_search.setText("no such item")
    assert _explained(window).startswith("Nothing matches the search.")
    window.tab.item_search.clear()
    assert _explained(window) == ""

    window.tab.first_level.setValue(199)
    window.tab.last_level.setValue(200)
    assert _explained(window) == "No item at these levels.\nChoose other levels, or another profession."
    window.tab.first_level.setValue(200)
    window.tab.last_level.setValue(1)
    assert _explained(window) == window.status.currentMessage() != ""


def test_hiding_the_items_without_a_price_says_how_to_list_them(qt: QApplication, app: App) -> None:
    app.write_items("smith", {})
    window = _window(app)
    window.show()

    window.tab.every_item.setChecked(False)

    assert _explained(window) == ("No item here has a price yet.\nTick Every item of the profession to list them all.")


def test_the_table_is_sorted_by_a_title_with_the_keyboard(shown_window: RankingWindow, qt: QApplication) -> None:
    shown_window.activateWindow()
    table = shown_window.tab.table
    table.setFocus()
    qt.processEvents()
    QTest.keyClick(table, Qt.Key.Key_Tab)
    header = table.header()
    assert shown_window.focusWidget() is header  # on the title sorted by
    assert table.accessibleName() == "Ranking"

    QTest.keyClick(header, Qt.Key.Key_Return)
    assert _arrow(shown_window) == (PROFIT, Qt.SortOrder.AscendingOrder)  # again: turned around
    for _press in range(PROFIT - PRICE):
        QTest.keyClick(header, Qt.Key.Key_Left)
    QTest.keyClick(header, Qt.Key.Key_Space)
    assert shown_window.tab.chosen_sort().id == SORT_COLUMNS[PRICE]

    framed = header.grab().toImage()
    QTest.keyClick(header, Qt.Key.Key_Right)
    assert header.grab().toImage() != framed  # the frame moved
    for _press in range(9):  # it stops at the last title
        QTest.keyClick(header, Qt.Key.Key_Right)
    QTest.keyClick(header, Qt.Key.Key_Return)
    assert shown_window.tab.chosen_sort().id == SORT_COLUMNS[PRICE]  # Missing has no sort
    QTest.keyClick(header, Qt.Key.Key_Tab)
    assert shown_window.focusWidget() is not header


def test_the_sort_box_names_the_header_sorted_by(shown_window: RankingWindow) -> None:
    tab = shown_window.tab
    assert tab.sort.placeholderText() == "Profit"
    _click_header(shown_window, PROFIT)
    assert tab.sort.placeholderText() == "Profit (reversed)"
    _click_header(shown_window, PRICE)
    assert tab.sort.placeholderText() == "Price"


def test_numbers_line_up_under_their_titles_and_what_is_unknown_is_muted(shown_window: RankingWindow) -> None:
    table = shown_window.tab.table
    right = Qt.AlignmentFlag.AlignRight
    muted = theme.current().ink_muted
    for row in _table_rows(table):
        for column in (LEVEL, PRICE, PRICE_AGE, COST, COST_AGE, PROFIT, ROI):
            assert table.headerItem().textAlignment(column) & right and row.textAlignment(column) & right
        if row.text(PRICE) == "unknown":
            assert row.foreground(PRICE).color().name().upper() == muted


@pytest.mark.parametrize("width", [900, 1200, 1900])
def test_the_table_fills_its_width_without_cutting_a_number(
    shown_window: RankingWindow, qt: QApplication, width: int
) -> None:
    shown_window.resize(width, 600)
    qt.processEvents()
    table = shown_window.tab.table

    assert table.horizontalScrollBar().maximum() == 0
    assert table.header().length() == table.viewport().width()
    for column in (LEVEL, PRICE, PRICE_AGE, COST, COST_AGE, PROFIT, ROI):
        title = table.header().sectionSizeHint(column)
        if column in (PRICE_AGE, COST_AGE):  # Qt keeps room for an arrow in every title, sorted by or not
            title = table.header().fontMetrics().horizontalAdvance("Age") + 2 * theme.NEAR
        assert table.columnWidth(column) >= max(table.sizeHintForColumn(column), title)


def test_the_window_fits_a_small_screen_in_every_language_at_the_largest_size(
    qt: QApplication, app: App, dressed: QApplication
) -> None:
    theme.load_fonts(dressed)
    theme.apply(dressed, "light", 160)
    for language in LANGUAGES:
        i18n.set_language(language)
        window = _window(app)
        assert window.minimumSizeHint().width() <= 1366, language
        window.close()
    i18n.set_language("en")


def test_an_error_in_the_status_bar_is_marked(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    ordinary = window.status.shows_error

    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(server_controller, "save_state", full_disk)
    monkeypatch.setattr(window.servers, "ask_server_name", lambda problem: "Hell Mina")
    window.add_server_button.click()

    assert (ordinary, window.status.shows_error) == (False, True)
    assert "disk full" in window.status.currentMessage()


def test_a_new_sale_tax_changes_the_profits_shown_at_once(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = _window(app)
    before = [data.tax_percent for data in window.loaded.by_name.values()]
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(
            app.config.thresholds,
            None,
            10,
            24,
            NotificationOptions(),
            ReadingOptions(),
        ),
    )

    window.sale_tax_action.trigger()

    assert before and set(before) == {2}
    assert {data.tax_percent for data in window.loaded.by_name.values()} == {10}
    assert load_config().sale_tax_percent == 10


def test_a_new_level_window_is_used_at_once(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_config()
    window = _window(app)
    window.tab.user_level.setValue(100)
    _choose_sort(window, "cost_per_xp")
    before = window.tab.update_levels(window._config.xp_level_window)
    monkeypatch.setattr(
        window.settings,
        "ask_settings",
        lambda tab: ChosenSettings(app.config.thresholds, None, 2, 40, NotificationOptions(), ReadingOptions()),
    )

    window.xp_sorts_action.trigger()

    assert before == (76, 100)
    assert window.tab.update_levels(window._config.xp_level_window) == (60, 100)
    assert {data.xp_level_window for data in window.loaded.by_name.values()} == {40}
    assert load_config().xp_level_window == 40
