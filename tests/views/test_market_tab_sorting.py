"""Sorting a tab: every sort lists the best item first, chosen by a column's header or in the box."""

from __future__ import annotations

import pytest
from fakes import SERVER, App
from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QApplication
from window_harness import (
    INCOMPLETE,
    RANKED,
    UNKNOWN,
    Shown,
    choose_sort,
    click_header,
    every_kind_of_row,
    header_arrow,
    open_window,
    window_rows,
)

from app.models.game_items import GameItems
from app.models.numbers import format_decimal
from app.models.profession import Profession, Row
from app.models.professions import ALL_PROFESSIONS
from app.models.ranking import SORTS, sort_named
from app.views.ranking_table import COST, LEVEL, MISSING, NAME, PRICE, PROFIT, ROI
from app.views.texts import missing_inputs
from app.views.window import RankingWindow


# ---------------------------------------------------------------- every sort, best first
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
    every_kind_of_row(app)

    window = open_window(app)
    choose_sort(window, sort_id)
    if "-" in answer:
        first, last = map(int, answer.split("-"))
        window.tab.first_level.setValue(first)
        window.tab.last_level.setValue(last)
    else:
        window.tab.user_level.setValue(int(answer))

    assert window_rows(window) == _model_rows(sort_id, answer)


# ---------------------------------------------------------------- the column headers
def test_the_window_opens_sorted_by_profit_best_on_top(shown_window: RankingWindow) -> None:
    window = shown_window
    assert window.tab.sort.currentIndex() == -1 and window.tab.sort.currentText() == ""  # empty: sorted by a header
    assert [window.tab.sort.itemData(i) for i in range(window.tab.sort.count())] == [
        "min_price_or_cost",
        "cost_per_xp",
        "profit_per_xp",
    ]  # the others: the headers
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert header_arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def test_clicking_the_header_again_turns_the_ranking_around(shown_window: RankingWindow) -> None:
    window = shown_window
    others = {title: rows for title, rows in window.tab.table.shown().items() if title != RANKED}

    click_header(window, PROFIT)
    assert window.tab.table.shown()[RANKED] == ["C", "B", "A", "D"]  # worst on top
    assert {
        title: rows for title, rows in window.tab.table.shown().items() if title != RANKED
    } == others  # as they were
    assert header_arrow(window) == (PROFIT, Qt.SortOrder.AscendingOrder)

    click_header(window, PROFIT)
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert header_arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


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
    click_header(window, PROFIT)  # turned around: another column starts best on top all the same

    click_header(window, column)
    values = _ranked_values(window, column)
    assert len(values) >= 4 and values == sorted(values, reverse=best_first)
    assert header_arrow(window) == (column, order) and not window.tab.turned_around()
    first = window.tab.table.shown()[RANKED]

    click_header(window, column)
    assert window.tab.table.shown()[RANKED] == list(reversed(first))
    assert header_arrow(window) == (column, Qt.SortOrder.AscendingOrder if best_first else Qt.SortOrder.DescendingOrder)


def test_the_item_header_sorts_by_name(shown_window: RankingWindow) -> None:
    window = shown_window

    click_header(window, NAME)
    first = window.tab.table.shown()[RANKED]
    assert first == sorted(first) and len(first) > 4  # every item has a name: all ranked
    assert header_arrow(window) == (NAME, Qt.SortOrder.AscendingOrder)

    click_header(window, NAME)
    assert window.tab.table.shown()[RANKED] == list(reversed(first))
    assert header_arrow(window) == (NAME, Qt.SortOrder.DescendingOrder)


def test_a_header_without_a_sort_changes_nothing(shown_window: RankingWindow) -> None:
    window = shown_window
    for column in (MISSING,):
        click_header(window, column)

        assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
        assert header_arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)  # Qt moved it: put back


def test_the_box_and_the_headers_take_turns(shown_window: RankingWindow) -> None:
    window = shown_window  # sorted by profit, best on top

    window.tab.sort.setCurrentIndex(window.tab.sort.findData("min_price_or_cost"))
    assert header_arrow(window) is None and not window.tab.turned_around()
    assert window.tab.chosen_sort().id == "min_price_or_cost" and window.tab.sort.currentText().startswith("min(")

    click_header(window, PROFIT)  # back to the headers: a first click, so best on top, not turned around
    assert window.tab.sort.currentIndex() == -1  # the box empty again
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert header_arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


# ---------------------------------------------------------------- the box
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
    assert window.tab.sort.currentText().endswith(" (reversed)") and header_arrow(window) is None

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
    click_header(window, PROFIT)  # a header: best on top, the box empty
    assert not window.tab.turned_around() and window.tab.sort.currentIndex() == -1
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]

    _pick(window, "cost_per_xp")  # back to the box after a header: a first choice, so best on top
    assert not window.tab.turned_around()


def test_the_sort_box_names_the_header_sorted_by(shown_window: RankingWindow) -> None:
    tab = shown_window.tab
    assert tab.sort.placeholderText() == "Profit"
    click_header(shown_window, PROFIT)
    assert tab.sort.placeholderText() == "Profit (reversed)"
    click_header(shown_window, PRICE)
    assert tab.sort.placeholderText() == "Price"


def test_xp_sorts_ask_for_the_profession_level_instead_of_a_range(qt: QApplication, app: App) -> None:
    window = open_window(app)
    window.show()

    choose_sort(window, "cost_per_xp")
    assert window.tab.user_level.isVisible() and not window.tab.first_level.isVisible()

    choose_sort(window, "profit")
    assert window.tab.first_level.isVisible() and not window.tab.user_level.isVisible()
    window.close()


def _xp_entries_enabled(window: RankingWindow) -> list[bool]:
    """Whether each XP sort's entry of the box can be chosen."""
    model = window.tab.sort.model()
    assert isinstance(model, QStandardItemModel)
    return [model.item(window.tab.sort.findData(sort.id)).isEnabled() for sort in SORTS if sort.uses_xp]


def test_all_professions_turns_the_xp_sorts_off(qt: QApplication, app: App) -> None:
    window = open_window(app)
    choose_sort(window, "cost_per_xp")

    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    assert _xp_entries_enabled(window) == [False, False]
    assert window.tab.chosen_sort().id == "profit"  # back to the ranking by profit
    assert window.tab.first_level.isVisibleTo(window) and not window.tab.user_level.isVisibleTo(window)

    window.tab.profession.setCurrentIndex(window.tab.profession.findData("tailor"))
    assert _xp_entries_enabled(window) == [True, True]
