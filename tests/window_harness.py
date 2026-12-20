"""Test harness for the window: opening it on the fake application of ``fakes.py``, acting on it as the
player does, and reading what it shows. ``views/conftest.py`` gives the application its items."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fakes import App, ts
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTreeWidgetItem

from app.models.languages import LANGUAGES
from app.views.market_tab import MarketTab
from app.views.price_dialogs import PriceField
from app.views.ranking_table import COST, LEVEL, MISSING, NAME, PRICE, PROFIT, ROI, SORT_COLUMNS, RankingTable
from app.views.window import RankingWindow

RANKED, INCOMPLETE, UNKNOWN = (
    "Ranking",
    "Incomplete calculation (not ranked)",
    "Unknown level (not ranked, not filtered by level)",
)
BOUGHT = "Ingredients nobody manufactures (bought)"

# name: (level, price, manufacturing cost), as in test_ranking_characterization.py: every sort differs
ITEMS = {"A": (10, 1000, 400), "B": (20, 500, 450), "C": (30, 300, 600), "D": (25, 2000, 1000)}
RESOURCES = {
    "Madeira": {"price": 50, "time_updated": ts(1)},
    "Couro": {},  # never priced
    "Ferro": {"price": 100, "time_updated": ts(1)},
    "Lã": {"price": 50, "time_updated": ts(1)},  # the same price as Madeira, later in the file
}

# A row as the window shows it: (name, level, price, manufacturing cost, profit, ROI, what is missing)
Shown = tuple[str, int | None, int | None, int | None, int | None, str | None, list[str]]


# ---------------------------------------------------------------- opening it
def every_kind_of_row(app: App) -> None:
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


def open_window(app: App) -> RankingWindow:
    """The window on the test server."""
    return RankingWindow(app.config)


def starting_window(
    app: App,
    download: Callable[[], None],
    pending: list[Callable[[], None]] | None = None,
    names: Callable[[str], None] = lambda language: pytest.fail("no names may be downloaded"),
) -> RankingWindow:
    """A window on the test server whose downloads, of the recipes and of a language's ``names``, run
    at once, or wait in ``pending``."""
    start: Callable[[Callable[[], None]], None] = pending.append if pending is not None else lambda work: work()
    return RankingWindow(app.config, start=start, download=lambda language: download(), download_names=names)


# ---------------------------------------------------------------- acting on it
def choose_sort(window: RankingWindow, sort_id: str) -> None:
    """Profit, level, ROI and manufacturing cost by their column's header (one click); the rest in the box."""
    columns = {sort: column for column, sort in SORT_COLUMNS.items()}
    if sort_id in columns:
        window.tab.sort_by_column(columns[sort_id])
        if window.tab.turned_around():  # it was sorted by that column already: once more, best on top
            window.tab.sort_by_column(columns[sort_id])
    else:
        window.tab.sort.setCurrentIndex(window.tab.sort.findData(sort_id))
    assert window.tab.chosen_sort().id == sort_id


def click_header(window: RankingWindow, column: int) -> None:
    """A real click on the header, so Qt's own handling of the sort arrow takes part."""
    header = window.tab.table.header()
    x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))


def resource_tab(window: RankingWindow) -> MarketTab:
    """The Resources tab."""
    return window.pages["resources"]


def select_item(window: RankingWindow, name: str) -> None:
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


def select_resources(window: RankingWindow, names: list[str]) -> None:
    """Select the rows of ``names`` in the Resources tab, in that order, as Ctrl-clicks would."""
    rows = table_rows(resource_tab(window).table)
    for name in names:
        row = next(row for row in rows if row.text(NAME) == f"[{name}]")
        row.setSelected(True)


def choose_interface_language(window: RankingWindow, name: str) -> None:
    """Choose the program's language by its name, as Preferences' Save does."""
    window.choose_interface_language(language_code(name))


def language_code(name: str) -> str:
    """A language's code, by its name."""
    return next(code for code, own in LANGUAGES.items() if own == name)


def type_price(qt: QApplication, field: PriceField, text: str, key: Qt.Key = Qt.Key.Key_Return) -> None:
    """Click the field, type ``text`` and press ``key``."""
    field.edit.setFocus()
    qt.processEvents()
    field.edit.clear()
    QTest.keyClicks(field.edit, text)
    QTest.keyClick(field.edit, key)
    qt.processEvents()


# ---------------------------------------------------------------- reading what it shows
def header_arrow(window: RankingWindow) -> tuple[int, Qt.SortOrder] | None:
    """The column and direction of the ranking header's sort arrow, or None when it shows none."""
    header = window.tab.table.header()
    section = header.sortIndicatorSection()
    return None if section < 0 or section >= header.count() else (section, header.sortIndicatorOrder())


def table_rows(table: RankingTable) -> list[QTreeWidgetItem]:
    """Every item's row of ``table``, in every group."""
    rows: list[QTreeWidgetItem] = []
    for i in range(table.topLevelItemCount()):
        header = table.topLevelItem(i)
        assert header is not None
        rows += [child for j in range(header.childCount()) if (child := header.child(j)) is not None]
    return rows


def _number(text: str) -> int | None:
    """A number as the window shows it, back to an int; None when unknown or incomplete."""
    return None if text in ("unknown", "incomplete") else int(text.removesuffix("\u00a0₭").replace(",", ""))


def window_rows(window: RankingWindow) -> dict[str, list[Shown]]:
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


def cost_shown(window: RankingWindow, name: str) -> int | None:
    """The manufacturing cost the ranking shows for ``name``."""
    return next(row[3] for rows in window_rows(window).values() for row in rows if row[0] == f"[{name}]")


def bought(window: RankingWindow) -> list[tuple[str, str]]:
    """The ingredients bought the Resources tab lists, top to bottom: (name, price), as shown."""
    return [(name, price.removesuffix("\u00a0₭")) for name, _level, price in resource_tab(window).table.bought_shown()]


def colours(image: QImage) -> set[str]:
    """The colours of ``image``'s opaque pixels."""
    return {
        image.pixelColor(x, y).name().upper()
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() == 255
    }
