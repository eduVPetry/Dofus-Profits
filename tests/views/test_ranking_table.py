"""The table of ranked items: what each cell says, the ages, the pictures, and why it is empty."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import requests
from fakes import App, ts
from PySide6.QtCore import QEvent, QPoint, Qt, QUrl
from PySide6.QtGui import QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTreeWidgetItem
from window_harness import INCOMPLETE, ITEMS, RANKED, click_header, header_arrow, open_window, resource_tab, table_rows

from app.models.pricing import Valuation
from app.models.profession import Ranking, Row
from app.services.item_icons import PNG_SIGNATURE, icon_path
from app.views import icons, theme
from app.views.item_icons import IconLoader, reset_icon_loader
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
    TIP_ICON_SIZE,
    RankingTable,
    name_tooltip,
)
from app.views.window import RankingWindow


# ---------------------------------------------------------------- names and pictures
def test_names_are_shown_in_brackets(qt: QApplication, app: App) -> None:
    window = open_window(app)

    ranked = window.tab.table.topLevelItem(0)
    assert ranked is not None and ranked.text(NAME) == "Ranking (4)"  # a group's title has none
    assert [child.text(NAME) for child in (ranked.child(i) for i in range(4)) if child is not None] == [
        "[D]",
        "[A]",
        "[B]",
        "[C]",
    ]
    assert [row.text(NAME) for row in table_rows(resource_tab(window).table)] == ["[Ferro]"]


def test_an_item_in_a_set_names_it_when_pointed_at(qt: QApplication, app: App) -> None:
    app.put_in_set("Conjunto do Papatudo", ["B"])
    window = open_window(app)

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
    window = open_window(app)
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
    window = open_window(app)

    tips = {row.text(NAME): row.toolTip(NAME) for row in _rows(window)}

    assert tips["[A]"].startswith("<img") and "<table" not in tips["[A]"]  # no set: the picture alone
    assert tips["[B]"] == ""


def _rows(window: RankingWindow) -> list[QTreeWidgetItem]:
    """Every item's row, in every group."""
    return table_rows(window.tab.table)


def test_the_tooltip_shows_the_picture_beside_the_set_or_either_alone(tmp_path: Path) -> None:
    picture = tmp_path / "7.png"
    source = QUrl.fromLocalFile(str(picture)).toString()

    assert name_tooltip(None, None) == "" and name_tooltip("Gobball Set", None) == "Gobball Set"
    assert name_tooltip(None, picture) == f'<img src="{source}" width="{TIP_ICON_SIZE}" height="{TIP_ICON_SIZE}">'
    both = name_tooltip("Set <Gobball> & co", picture)
    assert f'src="{source}"' in both and "Set &lt;Gobball&gt; &amp; co" in both  # the name is text, not markup


# ---------------------------------------------------------------- costs and ages
def test_incomplete_items_say_what_is_missing(qt: QApplication, app: App) -> None:
    window = open_window(app)

    header = window.tab.table.topLevelItem(1)
    assert header is not None and header.text(0).startswith(INCOMPLETE)
    row = header.child(0)
    assert row is not None
    assert (row.text(NAME), row.text(PROFIT), row.text(MISSING)) == ("[E]", "incomplete", "price")


def test_a_manufacturing_cost_with_manufactured_ingredients_is_marked_and_names_them_when_pointed_at(
    qt: QApplication,
) -> None:
    table = RankingTable()
    manufactured = Valuation(price=2000, manufacturing_cost=500, manufactured_ingredients=("Minor Locker",))
    bought = Valuation(price=2000, manufacturing_cost=500)

    table.fill(Ranking([Row(1, "Locker", 100, manufactured), Row(2, "Espada", 10, bought)], [], []), turned=False)

    cells = {row.text(NAME): (row.text(COST), row.toolTip(COST)) for row in table_rows(table)}
    assert cells == {
        "[Locker]": ("500\u00a0₭ ⚒", "Manufacturing, not buying: [Minor Locker]"),
        "[Espada]": ("500\u00a0₭", ""),
    }


def _ages(window: RankingWindow) -> dict[str, tuple[str, str]]:
    """Each item's name -> the ages of its price and of its cost, as shown."""
    return {row.text(NAME)[1:-1]: (row.text(PRICE_AGE), row.text(COST_AGE)) for row in table_rows(window.tab.table)}


def test_each_price_shows_its_age_and_each_cost_that_of_its_oldest_ingredient(qt: QApplication, app: App) -> None:
    recipe = {"level": 10, "recipe": {"Ferro": 1, "Ouro": 1}}
    app.write_recipes("smith", {"A": recipe, "B": recipe, "C": {"level": 10, "recipe": {"Prata": 1}}})
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(0.5)}, "Ouro": {"price": 1, "time_updated": ts(72)}})
    app.write_items("smith", {"A": {"price": 10, "time_updated": ts(5)}, "B": {"price": 10}})
    window = open_window(app)

    assert _ages(window) == {"A": ("5 h", "3 d"), "B": ("unknown", "3 d"), "C": ("", "")}
    row = next(row for row in table_rows(window.tab.table) if row.text(NAME) == "[A]")
    assert "[Ouro]" in row.toolTip(COST_AGE) and "threshold of 2 h" in row.toolTip(COST_AGE)
    assert "threshold" not in row.toolTip(PRICE_AGE)  # 5 h, under the 12 of an item's price
    palette = theme.current()
    assert row.foreground(PRICE_AGE).color().name().upper() == palette.ink_muted.upper()
    assert row.foreground(COST_AGE).color().name().upper() == palette.ink.upper()


def test_clicking_an_age_puts_the_oldest_prices_on_top_then_the_newest(qt: QApplication, app: App) -> None:
    app.write_items("smith", {n: {"price": 1000, "time_updated": ts(h)} for n, h in {"A": 5, "B": 50, "C": 1}.items()})
    window = open_window(app)

    click_header(window, PRICE_AGE)
    assert window.tab.table.shown()[RANKED] == ["B", "A", "C"]
    assert header_arrow(window) == (PRICE_AGE, Qt.SortOrder.DescendingOrder)
    assert window.tab.sort.placeholderText() == "Age of the price"  # both columns are titled Age

    click_header(window, PRICE_AGE)
    assert window.tab.table.shown()[RANKED] == ["C", "A", "B"]
    click_header(window, COST_AGE)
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

    with_hammer, without = (drawn(row) for row in table_rows(table))
    assert with_hammer[-1] == without[-1]  # the numbers still line up
    assert 0 < without[0] - with_hammer[0] <= icons.icon_size() + 2 * theme.TIGHT


def test_the_ages_grow_while_the_window_stays_open(qt: QApplication, app: App) -> None:
    window = open_window(app)
    assert _ages(window)["A"] == ("1 h", "1 h")

    app.clock.advance(hours=12)
    window.tab.table.show_ages()

    assert _ages(window)["A"] == ("13 h", "13 h")
    row = next(row for row in table_rows(window.tab.table) if row.text(NAME) == "[A]")
    assert "threshold of 12 h" in row.toolTip(PRICE_AGE)


# ---------------------------------------------------------------- an empty table
def _explained(window: RankingWindow) -> str:
    """What the table says in the place of its rows: "" when it has some."""
    table = window.tab.table
    table.grab()  # drawn without an error
    return table.accessibleDescription()


def test_an_empty_table_says_why(qt: QApplication, app: App) -> None:
    app.write_recipes("smith", {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()})
    app.write_items("smith", {n: {"price": price, "time_updated": ts(1)} for n, (_, price, _) in ITEMS.items()})
    window = open_window(app)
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
    window = open_window(app)
    window.show()

    window.tab.every_item.setChecked(False)

    assert _explained(window) == ("No item here has a price yet.\nTick Every item of the profession to list them all.")


# ---------------------------------------------------------------- the columns
def test_numbers_line_up_under_their_titles_and_what_is_unknown_is_muted(shown_window: RankingWindow) -> None:
    table = shown_window.tab.table
    right = Qt.AlignmentFlag.AlignRight
    muted = theme.current().ink_muted
    for row in table_rows(table):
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


# ---------------------------------------------------------------- the keyboard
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
    assert header_arrow(shown_window) == (PROFIT, Qt.SortOrder.AscendingOrder)  # again: turned around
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
