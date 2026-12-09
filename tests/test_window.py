"""The window: the same results as the terminal's ranking, best item first, and prices typed
as in the terminal. Both interfaces must always agree, so many tests compare them directly."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from flow_harness import (
    CLOSE,
    NOW,
    OPEN,
    SERVER,
    TYPED_PRICES,
    App,
    parse_items,
    pseudo_language,
    split_ranking,
    translate_to,
    ts,
    unknown_level_names,
)
from pyperclip import PyperclipException
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QWidget,
)

from app.controllers import recipes
from app.controllers import servers as server_controller
from app.controllers.conversion import Conversion, Converted, NeedsInternet
from app.controllers.refresh import PriceRequest
from app.models import backup, i18n, price_book
from app.models.backup import BackupError
from app.models.config import load_config, saved_interface_language
from app.models.game_items import GameItems
from app.models.io_utils import DataFileWriteError, save_by_id, save_data
from app.models.numbers import format_kamas
from app.models.path_utils import (
    get_game_items_path,
    get_game_recipes_path,
    get_item_prices_path,
    get_prices_dir,
    get_profession_path,
    get_resource_prices_path,
    get_resources_path,
)
from app.models.price_book import PriceBook
from app.models.price_copy import CopyError, LeftOut
from app.models.ranking import SORTS
from app.services import clipboard
from app.services.game_api import ApiError
from app.views import terminal_conversion, terminal_options
from app.views import window as window_module
from app.views.price_dialogs import PriceDialog, PriceField, PriceListDialog, ResourcePriceDialog
from app.views.ranking_table import COST, LEVEL, MISSING, NAME, PROFIT, ROI, SELL, SORT_COLUMNS
from app.views.resource_table import RESOURCE_LEVEL, RESOURCE_NAME, RESOURCE_PRICE
from app.views.window import RankingWindow, StartDialogs

RANKED, INCOMPLETE, UNKNOWN = (
    "Classificação",
    "Cálculo incompleto (fora da classificação)",
    "Nível desconhecido (fora da classificação e do filtro de nível)",
)

# name: (level, sell price, craft cost), as in test_ranking_characterization.py: every sort differs
ITEMS = {"A": (10, 1000, 400), "B": (20, 500, 450), "C": (30, 300, 600), "D": (25, 2000, 1000)}


@pytest.fixture(scope="module")
def qt() -> Iterator[QApplication]:
    """The Qt application, made once for the module."""
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with ferreiro's items: complete, incomplete and of unknown level."""
    app = App(monkeypatch)
    recipes = {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()}
    recipes["E"] = {"level": 15, "recipe": {"Ferro": 100}}  # no sell price: incomplete
    recipes["F"] = {"recipe": {"Ferro": 100}}  # typed by the user, no level
    app.write_recipes("ferreiro", recipes)
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(1)}})
    items = {n: {"sell_price": sell, "time_updated": ts(1)} for n, (_, sell, _) in ITEMS.items()}
    items["E"] = {}
    items["F"] = {"sell_price": 500, "time_updated": ts(1)}
    app.write_items("ferreiro", items)
    app.write_items("alfaiate", {"Chapéu": {"sell_price": 700, "time_updated": ts(1)}})
    app.write_recipes("alfaiate", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10}}})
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


def _choose_sort(window: RankingWindow, number: int) -> None:
    """Profit, level, ROI and craft cost by their column's header (one click); the rest in the box."""
    columns = {sort: column for column, sort in SORT_COLUMNS.items()}
    if number in columns:
        window.sort_by_column(columns[number])
        if window.turned_around():  # it was sorted by that column already: once more, best on top
            window.sort_by_column(columns[number])
    else:
        window.sort.setCurrentIndex(window.sort.findData(number))
    assert window.chosen_sort().number == number


# ---------------------------------------------------------------- the same results as the terminal's ranking
# A row as both show it: (name, level, sell price, craft cost, profit, ROI, what is missing)
Shown = tuple[str, int | None, int | None, int | None, int | None, str | None, list[str]]

_TERMINAL_ROI = re.compile(
    r"\\?\[(?P<name>[^\]\n]+)\]\[/#00AAFF\][^\n]*\n(?:[^\n]*\n){2}Lucro: [^\n]*\(ROI: (?P<roi>[^)]+)\)"
)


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
    app.write_recipes("ferreiro", recipes)
    items: dict[str, Any] = {n: {"sell_price": sell, "time_updated": ts(1)} for n, (_, sell, _) in ITEMS.items()}
    items |= {
        "E": {},
        "F": {"sell_price": 500, "time_updated": ts(1)},
        "G": {"sell_price": 90, "time_updated": ts(1)},
        "H": {"sell_price": 80, "time_updated": ts(2), "suspicious_reading": ts(1)},
        "Sem receita": {"sell_price": 70, "time_updated": ts(1)},
    }
    app.write_items("ferreiro", items)


def _number(text: str) -> int | None:
    """A number as the window shows it, back to an int; None when unknown or incomplete."""
    return None if text in ("desconhecido", "incompleto") else int(text.replace(".", ""))


def _window_rows(window: RankingWindow) -> dict[str, list[Shown]]:
    """The window's rows, by group title."""
    groups: dict[str, list[Shown]] = {}
    for i in range(window.table.topLevelItemCount()):
        header = window.table.topLevelItem(i)
        assert header is not None
        rows: list[Shown] = []
        for j in range(header.childCount()):
            child = header.child(j)
            assert child is not None
            name, level, sell, cost, profit, roi, missing = (child.text(c) for c in range(7))
            rows.append(
                (
                    name,
                    _number(level),
                    _number(sell),
                    _number(cost),
                    _number(profit),
                    roi or None,
                    missing.split(", ") if missing else [],
                )
            )
        groups[header.text(NAME).rsplit(" (", 1)[0]] = rows
    return groups


def _terminal_rows(rendered: str) -> dict[str, list[Shown]]:
    """The terminal ranking's output as the window shows it: turned around, best first."""
    items = parse_items(rendered)
    roi = {m["name"]: m["roi"] for m in _TERMINAL_ROI.finditer(rendered)}

    def rows(names: list[str]) -> list[Shown]:
        shown = [(n, items[n]) for n in names]  # each name in brackets, as both show it
        return [(f"[{n}]", i.level, i.sell_price, i.craft_cost, i.profit, roi.get(n), i.missing) for n, i in shown]

    ranked, incomplete = split_ranking(rendered)
    groups = {
        RANKED: rows(list(reversed(ranked))),
        INCOMPLETE: rows(incomplete),
        UNKNOWN: rows(unknown_level_names(rendered)),
    }
    return {title: shown for title, shown in groups.items() if shown}


CASES = [
    (sort.number, answer) for sort in SORTS if not sort.uses_xp for answer in ("1-200", "10-25", "26-200", "12-12")
]
CASES += [(sort.number, answer) for sort in SORTS if sort.uses_xp for answer in ("30", "20", "12")]


@pytest.mark.parametrize("number, terminal_answer", CASES)
def test_every_sort_and_filter_shows_what_option_2_shows_best_first(
    qt: QApplication, app: App, number: int, terminal_answer: str
) -> None:
    _every_kind_of_row(app)
    app.run(terminal_options.option2, ["1", str(number), terminal_answer])

    window = _window(app)
    _choose_sort(window, number)
    if "-" in terminal_answer:
        first, last = map(int, terminal_answer.split("-"))
        window.first_level.setValue(first)
        window.last_level.setValue(last)
    else:
        window.user_level.setValue(int(terminal_answer))

    assert _window_rows(window) == _terminal_rows(app.displayed[-1])


# ---------------------------------------------------------------- sorting by the column headers
def _click_header(window: RankingWindow, column: int) -> None:
    """A real click on the header, so Qt's own handling of the sort arrow takes part."""
    header = window.table.header()
    x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))


def _arrow(window: RankingWindow) -> tuple[int, Qt.SortOrder] | None:
    """The column and direction of the ranking header's sort arrow, or None when it shows none."""
    header = window.table.header()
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
    assert window.sort.currentIndex() == -1 and window.sort.currentText() == ""  # empty: sorted by a header
    assert [window.sort.itemData(i) for i in range(window.sort.count())] == [5, 6, 7]  # the others: the headers
    assert window.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def test_clicking_the_header_again_turns_the_ranking_around(shown_window: RankingWindow) -> None:
    window = shown_window
    others = {title: rows for title, rows in window.table.shown().items() if title != RANKED}

    _click_header(window, PROFIT)
    assert window.table.shown()[RANKED] == ["C", "B", "A", "D"]  # worst on top
    assert {title: rows for title, rows in window.table.shown().items() if title != RANKED} == others  # as they were
    assert _arrow(window) == (PROFIT, Qt.SortOrder.AscendingOrder)

    _click_header(window, PROFIT)
    assert window.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def _ranked_values(window: RankingWindow, column: int) -> list[float]:
    """The numbers of one column in the ranked group, top to bottom, as Portuguese writes them
    ("1.000" -> 1000, "8,89%" -> 8.89)."""
    header = window.table.topLevelItem(0)
    assert header is not None and header.text(NAME).startswith(RANKED)
    rows = [header.child(i) for i in range(header.childCount())]
    return [
        float(row.text(column).replace(".", "").replace(",", ".").replace("%", "")) for row in rows if row is not None
    ]


@pytest.mark.parametrize(
    "column, best_first, order",
    [
        (LEVEL, True, Qt.SortOrder.DescendingOrder),  # highest level on top
        (SELL, True, Qt.SortOrder.DescendingOrder),  # highest sell price on top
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
    assert _arrow(window) == (column, order) and not window.turned_around()
    first = window.table.shown()[RANKED]

    _click_header(window, column)
    assert window.table.shown()[RANKED] == list(reversed(first))
    assert _arrow(window) == (column, Qt.SortOrder.AscendingOrder if best_first else Qt.SortOrder.DescendingOrder)


def test_the_item_header_sorts_by_name(shown_window: RankingWindow) -> None:
    window = shown_window

    _click_header(window, NAME)
    first = window.table.shown()[RANKED]
    assert first == sorted(first) and len(first) > 4  # every item has a name: all ranked
    assert _arrow(window) == (NAME, Qt.SortOrder.AscendingOrder)

    _click_header(window, NAME)
    assert window.table.shown()[RANKED] == list(reversed(first))
    assert _arrow(window) == (NAME, Qt.SortOrder.DescendingOrder)


def test_a_header_without_a_sort_changes_nothing(shown_window: RankingWindow) -> None:
    window = shown_window
    for column in (MISSING,):
        _click_header(window, column)

        assert window.table.shown()[RANKED] == ["D", "A", "B", "C"]
        assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)  # Qt moved it: put back


def test_the_box_and_the_headers_take_turns(shown_window: RankingWindow) -> None:
    window = shown_window  # sorted by profit, best on top

    window.sort.setCurrentIndex(window.sort.findData(5))  # min(sell, cost)
    assert _arrow(window) is None and not window.turned_around()
    assert window.chosen_sort().number == 5 and window.sort.currentText().startswith("min(")

    _click_header(window, PROFIT)  # back to the headers: a first click, so best on top, not turned around
    assert window.sort.currentIndex() == -1  # the box empty again
    assert window.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert _arrow(window) == (PROFIT, Qt.SortOrder.DescendingOrder)


def _pick(window: RankingWindow, number: int) -> None:
    """The user chooses an entry of the box, as Qt reports it: the index changes (if it does), then
    ``activated``, which comes also when the entry was already chosen."""
    index = window.sort.findData(number)
    window.sort.setCurrentIndex(index)
    window.sort.activated.emit(index)


def test_choosing_the_box_entry_again_turns_the_ranking_around(shown_window: RankingWindow) -> None:
    window = shown_window
    _pick(window, 5)  # min(sell, cost)
    best_on_top = window.table.shown()[RANKED]
    others = {title: rows for title, rows in window.table.shown().items() if title != RANKED}
    assert len(best_on_top) > 1 and not window.turned_around()

    _pick(window, 5)
    assert window.table.shown()[RANKED] == list(reversed(best_on_top))
    assert {title: rows for title, rows in window.table.shown().items() if title != RANKED} == others
    assert window.sort.currentText().endswith(" (invertida)") and _arrow(window) is None

    _pick(window, 5)
    assert window.table.shown()[RANKED] == best_on_top
    assert not window.sort.currentText().endswith(" (invertida)")


def test_another_box_entry_or_a_header_starts_best_on_top(shown_window: RankingWindow) -> None:
    window = shown_window
    window.user_level.setValue(30)
    _pick(window, 5)
    _pick(window, 5)  # turned around

    _pick(window, 6)  # another entry: best on top, and no entry says it is turned
    assert not window.turned_around()
    assert [window.sort.itemText(i) for i in range(window.sort.count())] == [
        "min(Preço de Venda, Custo de Craft)",
        "Custo de Craft/XP",
        "Lucro*XP",
    ]

    _pick(window, 6)  # turned around again
    _click_header(window, PROFIT)  # a header: best on top, the box empty
    assert not window.turned_around() and window.sort.currentIndex() == -1
    assert window.table.shown()[RANKED] == ["D", "A", "B", "C"]

    _pick(window, 6)  # back to the box after a header: a first choice, so best on top
    assert not window.turned_around()


def test_the_level_range_filters(qt: QApplication, app: App) -> None:
    window = _window(app)
    _choose_sort(window, 2)

    window.first_level.setValue(15)
    window.last_level.setValue(25)

    assert window.table.shown()[RANKED] == ["D", "B", "E"]  # highest level first; E has a level but no price


def test_a_backwards_range_is_refused_as_in_the_terminal(qt: QApplication, app: App) -> None:
    # The terminal refuses 25-15 and asks again: run() fails if an answer is left unused
    app.run(terminal_options.option2, ["1", "2", "25-15", "15-25"])
    assert app.input.prompts.count(app.input.prompts[-1]) == 2  # the range was asked twice

    window = _window(app)
    _choose_sort(window, 2)

    window.first_level.setValue(25)
    window.last_level.setValue(15)

    assert window.table.shown() == {}  # nothing ranked until the range is valid
    assert "Intervalo de níveis inválido" in window.statusBar().currentMessage()

    window.last_level.setValue(30)

    assert window.table.shown()[RANKED] == ["C", "D"]
    assert window.first_level.styleSheet() == ""


def test_xp_sorts_ask_for_the_profession_level_instead_of_a_range(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.show()

    _choose_sort(window, 6)
    assert window.user_level.isVisible() and not window.first_level.isVisible()

    _choose_sort(window, 1)
    assert window.first_level.isVisible() and not window.user_level.isVisible()
    window.close()


def test_incomplete_items_say_what_is_missing(qt: QApplication, app: App) -> None:
    window = _window(app)

    header = window.table.topLevelItem(1)
    assert header is not None and header.text(0).startswith(INCOMPLETE)
    row = header.child(0)
    assert row is not None
    assert (row.text(0), row.text(4), row.text(6)) == ("[E]", "incompleto", "preço de venda")


def test_changing_profession_or_server_loads_its_files(qt: QApplication, app: App) -> None:
    app.config.servers = [SERVER, "outro"]
    window = _window(app)
    window.every_item.setChecked(False)  # only the items with a price

    window.profession.setCurrentIndex(1)
    assert window.table.shown() == {RANKED: ["Chapéu"]}

    window.server.setCurrentIndex(1)  # nothing stored for that server yet
    assert window.table.shown() == {}


def test_reload_reads_prices_changed_elsewhere(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.every_item.setChecked(False)  # only the items with a price
    assert INCOMPLETE in window.table.shown()

    app.write_items("ferreiro", {"E": {"sell_price": 5000, "time_updated": ts(0)}})
    window.reload.click()

    assert window.table.shown() == {RANKED: ["E"]}


def test_a_broken_data_file_is_reported_and_left_alone(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "ferreiro")
    path.write_text("{not json", encoding="utf-8")

    window = _window(app)

    assert window.table.shown() == {}
    assert "Erro em um arquivo de dados" in window.statusBar().currentMessage()
    # As the terminal explains it: which file, the problem, and how to restore a backup
    lines = window.log.toPlainText().splitlines()
    assert lines[0] == "Erro em um arquivo de dados. Os dados não foram carregados e o arquivo abaixo não foi alterado."
    assert lines[1] == f"Arquivo: {path}" and lines[2].startswith("Problema: ")
    assert lines[3] == "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py)."
    assert path.read_text(encoding="utf-8") == "{not json"


def test_without_professions_the_window_says_so(qt: QApplication, app: App) -> None:
    app.config.professions = []

    window = _window(app)

    assert window.table.shown() == {}
    assert "Nenhum servidor ou profissão" in window.statusBar().currentMessage()


# ---------------------------------------------------------------- the resources tab (the terminal's Ver preços de recursos)
RESOURCES = {
    "Madeira": {"price": 50, "time_updated": ts(1)},
    "Couro": {},  # never priced
    "Ferro": {"price": 100, "time_updated": ts(1)},
    "Lã": {"price": 50, "time_updated": ts(1)},  # the same price as Madeira, later in the file
}


def _terminal_order(app: App, capsys: pytest.CaptureFixture[str], choice: str) -> list[tuple[str, str]]:
    """The resources as the terminal lists them in the order chosen (``choice``)."""
    capsys.readouterr()
    app.run(terminal_options.option3, [choice])
    lines = capsys.readouterr().out.splitlines()
    return [tuple(line[1:].split("]: ", 1)) for line in lines if line.startswith("[")]  # type: ignore[misc]


@pytest.mark.parametrize("by_price", [False, True], ids=["by name", "by price"])
def test_the_resources_tab_lists_them_as_option_3_does(
    qt: QApplication, app: App, capsys: pytest.CaptureFixture[str], by_price: bool
) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)  # sorted by name
    if by_price:
        window.sort_resources_by_column(RESOURCE_PRICE)

    shown = window.resources.shown()

    assert shown == _terminal_order(app, capsys, "2" if by_price else "1")  # the terminal lists them alike
    if by_price:  # cheapest first, ties by name, unknown last
        assert shown == [("Lã", "50"), ("Madeira", "50"), ("Ferro", "100"), ("Couro", "desconhecido")]
    else:
        assert [name for name, _ in shown] == ["Couro", "Ferro", "Lã", "Madeira"]


def test_resources_of_one_name_are_listed_with_their_level_as_option_3_does(
    qt: QApplication, app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    high = app.add_item("Pá", "recursos", level=40)
    low = app.add_item("Pá", "recursos", level=5)
    app.write_resources(
        {
            "Ferro": {"price": 1, "time_updated": ts(1)},
            high: {"price": 7, "time_updated": ts(1)},
            low: {"price": 7, "time_updated": ts(1)},
        }
    )
    window = _window(app)

    shown = window.resources.shown()

    assert shown == _terminal_order(app, capsys, "1")  # the terminal lists them alike
    assert shown == [("Ferro", "1"), ("Pá (nível 5)", "7"), ("Pá (nível 40)", "7")]  # one name: by level


def test_names_are_sorted_as_option_3_ignoring_case_and_accents(
    qt: QApplication, app: App, capsys: pytest.CaptureFixture[str]
) -> None:
    names = ["ferro", "Água", "Couro", "Ébano", "asa", "Zinco"]
    app.write_resources({name: {} for name in names})
    window = _window(app)

    shown = window.resources.shown()

    assert shown == _terminal_order(app, capsys, "1")  # the terminal lists them the same
    assert [name for name, _ in shown] == ["Água", "asa", "Couro", "Ébano", "ferro", "Zinco"]
    window.sort_resources_by_column(RESOURCE_NAME)
    assert [name for name, _ in window.resources.shown()] == ["Zinco", "ferro", "Ébano", "Couro", "asa", "Água"]


def _resource_arrow(window: RankingWindow) -> tuple[int, Qt.SortOrder]:
    """The column and direction of the resources header's sort arrow."""
    header = window.resources.header()
    return header.sortIndicatorSection(), header.sortIndicatorOrder()


def _click_resource_header(window: RankingWindow, column: int) -> None:
    """Click a resources column's header, as the player would."""
    header = window.resources.header()
    x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))


def test_the_resources_are_sorted_by_their_headers(qt: QApplication, app: App) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    window.resize(1100, 500)
    window.show()  # the header needs a size to be clicked
    window.tabs.setCurrentIndex(1)
    assert _resource_arrow(window) == (RESOURCE_NAME, Qt.SortOrder.AscendingOrder)  # opens from A

    _click_resource_header(window, RESOURCE_NAME)  # again: from Z
    assert [name for name, _ in window.resources.shown()] == ["Madeira", "Lã", "Ferro", "Couro"]
    assert _resource_arrow(window) == (RESOURCE_NAME, Qt.SortOrder.DescendingOrder)

    _click_resource_header(window, RESOURCE_PRICE)  # another header: the cheapest first
    assert [name for name, _ in window.resources.shown()] == ["Lã", "Madeira", "Ferro", "Couro"]
    assert _resource_arrow(window) == (RESOURCE_PRICE, Qt.SortOrder.AscendingOrder)

    _click_resource_header(window, RESOURCE_PRICE)  # the dearest first, ties still by name
    assert window.resources.shown() == [("Ferro", "100"), ("Lã", "50"), ("Madeira", "50"), ("Couro", "desconhecido")]
    assert _resource_arrow(window) == (RESOURCE_PRICE, Qt.SortOrder.DescendingOrder)  # unknown still last

    _click_resource_header(window, RESOURCE_PRICE)
    assert not window.resources.turned_around()
    window.close()


def test_the_resources_tab_is_read_again_with_the_rest(qt: QApplication, app: App) -> None:
    window = _window(app)
    assert window.resources.shown() == [("Ferro", "1")]
    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == ["Itens", "Recursos"]

    app.write_resources(RESOURCES)
    window.reload.click()

    assert len(window.resources.shown()) == 4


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
    window.edit_prices.click()

    assert window.resources.shown() == [("Ferro", "7")]


def test_names_are_shown_in_brackets_as_the_terminal_shows_them(qt: QApplication, app: App) -> None:
    window = _window(app)

    ranked = window.table.topLevelItem(0)
    assert ranked is not None and ranked.text(NAME) == "Classificação (4)"  # a group's title has none
    assert [child.text(NAME) for child in (ranked.child(i) for i in range(4)) if child is not None] == [
        "[D]",
        "[A]",
        "[B]",
        "[C]",
    ]
    row = window.resources.topLevelItem(0)
    assert row is not None and row.text(RESOURCE_NAME) == "[Ferro]"


def test_the_resources_level_column_sorts_from_the_highest_then_turns_around(qt: QApplication, app: App) -> None:
    for name, level in (("Prata", 20), ("Cobre", 5), ("Ouro", 20)):
        app.add_item(name, "recursos", level=level)
    app.write_resources({name: {"price": 1, "time_updated": ts(1)} for name in ("Ferro", "Prata", "Cobre", "Ouro")})
    window = _window(app)
    window.resize(1100, 500)
    window.show()  # the header needs a size to be clicked
    window.tabs.setCurrentIndex(1)
    assert window.resources.levels() == ["5", "desconhecido", "20", "20"]  # Cobre, Ferro (no level), Ouro, Prata

    _click_resource_header(window, RESOURCE_LEVEL)  # the highest on top, as the items' Nível
    assert [name for name, _ in window.resources.shown()] == ["Ouro", "Prata", "Cobre", "Ferro"]  # one level: from A
    assert window.resources.levels() == ["20", "20", "5", "desconhecido"]  # unknown last
    assert _resource_arrow(window) == (RESOURCE_LEVEL, Qt.SortOrder.DescendingOrder)

    _click_resource_header(window, RESOURCE_LEVEL)  # again: the lowest on top
    assert [name for name, _ in window.resources.shown()] == ["Cobre", "Ouro", "Prata", "Ferro"]  # unknown still last
    assert _resource_arrow(window) == (RESOURCE_LEVEL, Qt.SortOrder.AscendingOrder)

    _click_resource_header(window, RESOURCE_NAME)  # another header: its own order, from A
    assert [name for name, _ in window.resources.shown()] == ["Cobre", "Ferro", "Ouro", "Prata"]
    assert _resource_arrow(window) == (RESOURCE_NAME, Qt.SortOrder.AscendingOrder)
    window.close()


def test_every_resource_lists_every_recipes_ingredients_without_a_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("alfaiate", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10, "Linho": 3}}})
    app.write_recipes("joalheiro", {"Anel": {"level": 1, "recipe": {"Ouro": 1}}})  # a profession not chosen
    before = get_resource_prices_path(SERVER).read_bytes()
    window = _window(app)
    assert window.resources.shown() == [("Ferro", "1")]

    window.every_resource.setChecked(True)

    # Each once: Ferro has a record and is an ingredient too
    assert window.resources.shown() == [("Ferro", "1"), ("Linho", "desconhecido"), ("Ouro", "desconhecido")]
    window.sort_resources_by_column(RESOURCE_PRICE)
    window.sort_resources_by_column(RESOURCE_PRICE)  # the dearest first: unknown prices still last
    assert [name for name, _ in window.resources.shown()] == ["Ferro", "Linho", "Ouro"]
    window.resource_search.setText("lin")
    assert [name for name, _ in _visible_resources(window)] == ["[Linho]"]

    app.write_recipes("joalheiro", {"Anel": {"level": 1, "recipe": {"Ouro": 1, "Prata": 1}}})
    window.reload.click()  # the recipes are read again with the rest
    window.resource_search.clear()
    assert [name for name, _ in window.resources.shown()] == ["Ferro", "Linho", "Ouro", "Prata"]

    window.every_resource.setChecked(False)
    assert window.resources.shown() == [("Ferro", "1")]
    assert get_resource_prices_path(SERVER).read_bytes() == before  # listing writes nothing


def test_a_damaged_recipe_file_is_said_and_the_resources_priced_are_still_listed(qt: QApplication, app: App) -> None:
    path = get_game_recipes_path("joalheiro")
    path.write_text("{not json", encoding="utf-8")
    window = _window(app)  # ferreiro's files are fine

    window.every_resource.setChecked(True)

    assert window.resources.shown() == [("Ferro", "1")]
    assert window.log.toPlainText().startswith(
        "Erro em um arquivo de dados. Os recursos sem preço não foram listados e o arquivo abaixo não foi alterado."
    )
    assert f"Arquivo: {path}" in window.log.toPlainText()
    assert "Erro em um arquivo de dados" in window.statusBar().currentMessage()
    assert path.read_text(encoding="utf-8") == "{not json"


# ---------------------------------------------------------------- searching
def _shown_rows(window: RankingWindow) -> dict[str, list[str]]:
    """Each group's title with its count, as shown -> the item names shown in it."""
    groups: dict[str, list[str]] = {}
    for i in range(window.table.topLevelItemCount()):
        header = window.table.topLevelItem(i)
        assert header is not None
        if header.isHidden():
            continue
        children = [header.child(j) for j in range(header.childCount())]
        groups[header.text(NAME)] = [c.text(NAME) for c in children if c is not None and not c.isHidden()]
    return groups


def test_the_item_search_shows_only_the_names_with_the_text(qt: QApplication, app: App) -> None:
    window = _window(app)

    window.item_search.setText("  a  ")  # spaces do not count

    assert _shown_rows(window) == {"Classificação (1 de 4)": ["[A]"]}  # E (incomplete) and F hidden: no match

    window.item_search.setText("")
    assert _shown_rows(window) == {
        "Classificação (4)": ["[D]", "[A]", "[B]", "[C]"],  # best first; brackets do not match "a"
        "Cálculo incompleto (fora da classificação) (1)": ["[E]"],
        "Nível desconhecido (fora da classificação e do filtro de nível) (1)": ["[F]"],
    }


def test_the_search_ignores_case_accents_and_punctuation(qt: QApplication, app: App) -> None:
    app.write_resources(
        {n: {"price": 1, "time_updated": ts(1)} for n in ("Lã de Rama", "Lâmina", "Madeira", "Poção-Ácida")}
    )
    window = _window(app)

    window.resource_search.setText("LA")
    assert [n for n, _ in _visible_resources(window)] == ["[Lã de Rama]", "[Lâmina]"]  # "la de rama" < "lamina"
    window.resource_search.setText("pocao acida")
    assert [n for n, _ in _visible_resources(window)] == ["[Poção-Ácida]"]


def _visible_resources(window: RankingWindow) -> list[tuple[str, str]]:
    """The resources shown, as shown, with their prices."""
    rows = [window.resources.topLevelItem(i) for i in range(window.resources.topLevelItemCount())]
    return [(r.text(RESOURCE_NAME), r.text(RESOURCE_PRICE)) for r in rows if r is not None and not r.isHidden()]


def test_the_search_stays_when_the_tables_are_shown_again(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.item_search.setText("b")
    window.resource_search.setText("nada")

    window.sort.setCurrentIndex(window.sort.findData(5))  # min(sell, cost)
    window.reload.click()

    assert [names for names in _shown_rows(window).values()] == [["[B]"]]
    assert _visible_resources(window) == []


def test_hidden_rows_are_not_acted_on(qt: QApplication, app: App) -> None:
    window = _window(app)
    _select(window, "A")
    assert window.table.selected_items() == [app.id("A")] and window.table.selected_item() == app.id("A")

    window.item_search.setText("b")  # A is hidden, still selected underneath

    assert window.table.selected_items() == [] and window.table.selected_item() is None
    assert not window.reread_items.isEnabled() and not window.edit_prices.isEnabled()


# ---------------------------------------------------------------- typing prices, as in the terminal
def _select(window: RankingWindow, name: str) -> None:
    """Select the ranking's row of ``name``."""
    for i in range(window.table.topLevelItemCount()):
        header = window.table.topLevelItem(i)
        assert header is not None
        for j in range(header.childCount()):
            row = header.child(j)
            if row is not None and row.text(0) == f"[{name}]":
                window.table.setCurrentItem(row)
                return
    raise AssertionError(f"{name} is not shown")


def _saved(path: Path) -> dict[str, Any]:
    """A price file's records, by the items' names (no two of them share one here)."""
    catalogue = GameItems.load()
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {catalogue.name(int(item)): entry for item, entry in data.items()}


def _items() -> dict[str, Any]:
    """ferreiro's item prices as saved."""
    return _saved(get_item_prices_path(SERVER, "ferreiro"))


def _resources() -> dict[str, Any]:
    """The resource prices as saved."""
    return _saved(get_resource_prices_path(SERVER))


def _files() -> tuple[bytes, bytes]:
    """Both price files' bytes, to check that nothing was written."""
    return get_item_prices_path(SERVER, "ferreiro").read_bytes(), get_resource_prices_path(SERVER).read_bytes()


def _dialog(qt: QApplication, app: App, item: str = "E") -> PriceDialog:
    """E's dialog, open: E has no sell price, and its recipe is Ferro ×100."""
    window = _window(app)
    assert window._data is not None
    dialog = PriceDialog(window._data, app.id(item), game_language="pt")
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
    assert (sell.name, ferro.name) == ("E", "Ferro")  # the sell price, then each ingredient

    _type(qt, sell, "1.500")  # Enter

    assert _items()["E"] == {"sell_price": 1500, "time_updated": ts(0)}  # before the next price is typed
    assert ferro.edit.hasFocus()  # Enter goes on to the next price, as the terminal asks for the next one
    assert (sell.status.text(), sell.edit.placeholderText()) == ("salvo", "atual: 1.500")

    _type(qt, ferro, "7", Qt.Key.Key_Tab)  # leaving the field confirms it too

    assert _resources()["Ferro"] == {"price": 7, "time_updated": ts(0)}
    assert dialog.saved == ["E", "Ferro"]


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

    assert ferro.edit.hasFocus()  # asked again, as in the terminal
    assert ferro.status.text() == "inválido, não salvo"
    assert not dialog.error.isHidden() and "Ferro" in dialog.error.text()
    assert get_resource_prices_path(SERVER).read_bytes() == resources_before
    assert _items()["E"]["sell_price"] == 1500  # the price typed before stays saved

    _type(qt, ferro, "15")

    assert (ferro.status.text(), dialog.error.isHidden()) == ("salvo", True)
    assert _resources()["Ferro"]["price"] == 15


def test_an_empty_field_keeps_the_price(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    before = _files()

    _type(qt, ferro, "")
    _type(qt, ferro, "   ")

    assert _files() == before
    assert dialog.saved == []
    assert ferro.edit.placeholderText() == "atual: 1"


def test_closing_saves_what_was_typed_and_not_confirmed(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    dialog.fields[0].edit.setText("2000")  # typed, Enter not pressed

    close = dialog.findChild(QPushButton)  # Fechar
    assert close is not None
    close.click()

    assert not dialog.isVisible()
    assert _items()["E"]["sell_price"] == 2000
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


def test_each_name_goes_to_the_clipboard_when_its_turn_comes(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]

    _type(qt, sell, "1500")  # Enter: Ferro's turn
    assert copied == ["E", "Ferro"]  # what the terminal copies before asking each price

    # Back from the game to the same field: the clipboard is left alone
    focus_in = QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)
    QApplication.sendEvent(dialog.fields[1].edit, focus_in)
    assert copied == ["E", "Ferro"]


def test_the_dialog_says_which_name_was_copied(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)

    dialog.fields[1].edit.setFocus()
    qt.processEvents()

    assert copied[-1] == "Ferro"
    assert dialog.copied.isVisible() and dialog.copied.text() == "[Ferro] copiado para a área de transferência"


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
    low = app.add_item("Gultar", "equipamentos", level=30)
    high = app.add_item("Gultar", "equipamentos", level=60)
    pa = app.add_item("Pá", "recursos", level=1)
    app.add_item("Pá", "recursos", level=40)
    app.write_recipes("alfaiate", {low: {"level": 30, "recipe": {pa: 2}}, high: {"level": 60, "recipe": {"Ferro": 2}}})
    app.write_items("alfaiate", {item: {"sell_price": 900, "time_updated": ts(1)} for item in (low, high)})
    window = _window(app)
    window.profession.setCurrentIndex(1)  # alfaiate

    assert window.table.shown() == {
        RANKED: ["Gultar (nível 60)"],
        INCOMPLETE: ["Gultar (nível 30)"],  # its Pá has no price yet
    }
    _select(window, "Gultar (nível 30)")
    assert window.table.selected_item() == low
    assert window._data is not None
    dialog = PriceDialog(window._data, low, game_language="pt")
    dialog.show()
    qt.processEvents()
    assert dialog.windowTitle() == "Preços de [Gultar (nível 30)]"
    assert [(field.name, field.shown) for field in dialog.fields] == [
        ("Gultar", "Gultar (nível 30)"),
        ("Pá", "Pá (nível 1)"),
    ]

    _type(qt, dialog.fields[0], "1500")  # Enter: Pá's turn

    assert copied == ["Gultar", "Pá"]  # the market's search knows only the name
    assert dialog.saved == ["Gultar (nível 30)"]
    assert app.items_by_id("alfaiate")[low]["sell_price"] == 1500


def _cell(window: RankingWindow, name: str, column: int) -> str:
    """The text of ``name``'s cell in ``column`` of the ranking."""
    for i in range(window.table.topLevelItemCount()):
        header = window.table.topLevelItem(i)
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
    # The terminal types the same texts alike (tests/test_flows.py). The texts stay as written: only
    # the numbers are this test's
    translate_to(monkeypatch, tmp_path / "locale", interface, {})
    app.config.game_language = game
    app.name_in(game, {"E": "E", "Ferro": "Ferro"})
    i18n.set_language(interface)
    grouped = format_kamas(1500)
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
    window.edit_prices.click()

    assert seen[0] is False and f"(ex.: 1500 ou {grouped})" in str(seen[1])  # refused, the example in the interface's
    assert seen[2:] == [True, f"atual: {grouped}"]
    assert _items()["E"]["sell_price"] == 1500
    assert _cell(window, "E", SELL) == grouped  # the ranking shows it in the interface's language

    def type_the_list(dialog: PriceListDialog) -> int:
        dialog.edits[0].setText(refused)
        dialog.accept()  # refused: it stays open
        seen.append(dialog.error.text())
        dialog.edits[0].setText(typed)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(PriceListDialog, "exec", type_the_list)
    answers = window.ask_price_list("Preço de compra", "recursos", [PriceRequest("Ferro", "Ferro", 1500)])

    assert f"(ex.: 1500 ou {grouped})" in str(seen[-1])
    assert answers == [1500]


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

    assert "área de transferência" in dialog.error.text() and not dialog.error.isHidden()

    _type(qt, sell, "1500")
    assert _items()["E"]["sell_price"] == 1500


def test_a_price_that_cannot_be_saved_is_said_and_the_others_are_kept(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def resources_cannot_be_written(data: dict[int, Any], filename: Path) -> None:
        if filename.name == "recursos.json":
            raise DataFileWriteError(filename, "disco cheio")
        save_by_id(data, filename)

    monkeypatch.setattr(price_book, "save_by_id", resources_cannot_be_written)
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields

    _type(qt, sell, "1500")
    _type(qt, ferro, "15")

    assert ferro.status.text() == "não salvo" and ferro.edit.hasFocus()
    error = dialog.error.text()
    assert "recursos.json" in error and "disco cheio" in error and "backup" in error
    assert _items()["E"]["sell_price"] == 1500
    assert _resources()["Ferro"]["price"] == 1
    assert dialog.saved == ["E"]


def test_prices_saved_meanwhile_by_the_terminal_are_kept(qt: QApplication, app: App) -> None:
    ouro = app.add_item("Ouro", "recursos")
    dialog = _dialog(qt, app)  # loaded before the terminal saves
    PriceBook.items(get_item_prices_path(SERVER, "ferreiro")).set_price(app.id("A"), 999)
    PriceBook.resources(get_resource_prices_path(SERVER)).set_price(ouro, 50)
    sell, ferro = dialog.fields

    _type(qt, sell, "1500")
    _type(qt, ferro, "7")

    assert (_items()["A"]["sell_price"], _items()["E"]["sell_price"]) == (999, 1500)
    assert (_resources()["Ouro"]["price"], _resources()["Ferro"]["price"]) == (50, 7)


def test_an_item_without_recipe_only_asks_its_sell_price(qt: QApplication, app: App) -> None:
    app.write_items("ferreiro", {"Avulso": {"sell_price": 10, "time_updated": ts(1)}})

    assert [field.name for field in _dialog(qt, app, "Avulso").fields] == ["Avulso"]


def test_saving_in_the_dialog_ranks_again(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    assert "E" in window.table.shown()[INCOMPLETE]

    def type_and_close(dialog: PriceDialog) -> int:
        dialog.fields[0].edit.setText("5000")
        dialog.reject()  # closing saves it
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_and_close)
    _select(window, "E")
    window.edit_prices.click()

    assert INCOMPLETE not in window.table.shown()
    assert window.table.shown()[RANKED][0] == "E"  # profit 4800: the best


def test_editing_needs_an_item_selected(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    opened: list[str] = []

    def record(dialog: PriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0  # closed without typing

    monkeypatch.setattr(PriceDialog, "exec", record)
    assert not window.edit_prices.isEnabled()

    header = window.table.topLevelItem(0)
    assert header is not None
    window.table.setCurrentItem(header)  # a group header is not an item
    assert not window.edit_prices.isEnabled()
    window.open_price_dialog()
    assert opened == []

    _select(window, "A")
    assert window.edit_prices.isEnabled()
    window.table.itemDoubleClicked.emit(window.table.currentItem(), 0)
    assert opened == ["Preços de [A]"]


def _select_resources(window: RankingWindow, names: list[str]) -> None:
    """Select the resources of ``names``, in that order, as Ctrl-clicks would."""
    rows = [window.resources.topLevelItem(i) for i in range(window.resources.topLevelItemCount())]
    for name in names:
        row = next(row for row in rows if row is not None and row.text(RESOURCE_NAME) == f"[{name}]")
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
    assert not window.edit_resources.isEnabled()  # nothing selected

    _select_resources(window, ["Ferro", "Couro"])
    assert window.edit_resources.isEnabled()
    window.edit_resources.click()

    assert opened == [("Preços de compra de 2 recursos", ["Couro", "Ferro"])]  # as the table lists them
    assert (_resources()["Couro"]["price"], _resources()["Ferro"]["price"]) == (30, 2)
    assert window.resources.shown()[:2] == [("Couro", "30"), ("Ferro", "2")]  # shown again
    assert _cost(window, "A") == 800  # and the items ranked again with the new price


def test_a_double_click_edits_that_resource(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    opened: list[str] = []

    def record(dialog: ResourcePriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0  # closed without typing: nothing shown again

    monkeypatch.setattr(ResourcePriceDialog, "exec", record)
    row = window.resources.topLevelItem(2)  # Lã
    assert row is not None
    window.resources.setCurrentItem(row)
    window.resources.itemDoubleClicked.emit(row, RESOURCE_NAME)
    assert opened == ["Preço de compra de [Lã]"]

    window.resource_search.setText("madeira")  # Lã hidden: neither the button nor a double-click acts on it
    assert not window.edit_resources.isEnabled()
    window.open_resource_dialog()
    assert opened == ["Preço de compra de [Lã]"]


def test_the_resource_form_types_as_the_items_dialog(qt: QApplication, app: App, copied: list[str]) -> None:
    app.write_resources(RESOURCES)
    window = _window(app)
    assert window._data is not None
    dialog = ResourcePriceDialog(window._data, [app.id("Couro"), app.id("Lã")], game_language="pt")
    dialog.show()
    qt.processEvents()
    couro, la = dialog.fields
    assert la.edit.placeholderText() == "atual: 50"

    _type(qt, couro, "1.200")  # Enter: saved, and Lã's turn

    assert _resources()["Couro"] == {"price": 1200, "time_updated": ts(0)}
    assert la.edit.hasFocus() and copied == ["Couro", "Lã"]
    _type(qt, la, "abc")
    assert la.status.text() == "inválido, não salvo" and dialog.error.text().startswith("Preço inválido para [Lã]:")
    assert dialog.saved == ["Couro"]


def test_many_resources_scroll_in_the_form(qt: QApplication, app: App) -> None:
    names = [f"Recurso {i:02}" for i in range(60)]
    app.write_resources({name: {} for name in names})
    window = _window(app)
    assert window._data is not None
    dialog = ResourcePriceDialog(window._data, [app.id(name) for name in names], game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll, prices = dialog._scroll, dialog._prices
    assert len(dialog.fields) == 60
    assert dialog.height() < prices.sizeHint().height()  # not as tall as every price: they scroll
    assert scroll.minimumWidth() >= prices.sizeHint().width()  # as wide as they need: only the height scrolls

    dialog.fields[-1].edit.setFocus()  # as Enter or Tab would reach it
    qt.processEvents()

    assert scroll.verticalScrollBar().value() > 0  # scrolled down to it
    dialog.close()


# ---- the recipe update at start, as in the terminal
def _starting_window(
    app: App, download: Callable[[], None], pending: list[Callable[[], None]] | None = None
) -> RankingWindow:
    """A window on the test server whose recipe download runs at once, or waits in ``pending``."""
    start: Callable[[Callable[[], None]], None] = pending.append if pending is not None else lambda work: work()
    return RankingWindow(app.config, start=start, download=download)


def _cost(window: RankingWindow, name: str) -> int | None:
    """The craft cost the ranking shows for ``name``."""
    return next(row[3] for rows in _window_rows(window).values() for row in rows if row[0] == f"[{name}]")


def test_recent_recipes_are_not_downloaded_again(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window.update_recipes_if_old()

    assert not window.updating_recipes and window.log.toPlainText() == ""
    assert window.server.isEnabled() and _cost(window, "A") == 400


def test_old_recipes_are_downloaded_with_the_window_locked_and_empty(qt: QApplication, app: App) -> None:
    app.write_config()  # state.yaml is written next to it
    app.clock.advance(hours=1)
    seen: dict[str, object] = {}

    def download() -> None:
        # Nothing is ranked or typed while the recipes are replaced, and a download is not stopped
        seen["locked"] = not (window.server.isEnabled() or window.update_prices.isEnabled() or window.stop.isEnabled())
        seen["shown"] = window.table.shown()
        app.write_recipes("ferreiro", {"A": {"level": 10, "recipe": {"Ferro": 100}}})

    window = _starting_window(app, download)
    window.update_recipes_if_old()

    assert seen == {"locked": True, "shown": {}}
    assert not window.updating_recipes and window.server.isEnabled() and not window.stop.isEnabled()
    assert _cost(window, "A") == 100  # the files were read again
    assert window.log.toPlainText() == "Atualizando as receitas pela API…\nReceitas atualizadas pela API."
    assert load_config().last_api_update == app.clock.current


def test_an_unreachable_api_keeps_the_local_recipes(qt: QApplication, app: App) -> None:
    def offline() -> None:
        raise ApiError("falha ao baixar equipamentos (ConnectionError: sem rede)")

    window = _starting_window(app, offline)
    window.update_recipes_if_old()

    # The terminal's warning, word for word
    assert window.log.toPlainText().splitlines()[1:] == [
        "Aviso: não foi possível atualizar as receitas pela API: falha ao baixar equipamentos "
        "(ConnectionError: sem rede).",
        "Os dados locais foram mantidos e serão usados. Uma nova tentativa será feita na próxima execução.",
    ]
    assert window.statusBar().currentMessage().startswith("Aviso: não foi possível atualizar as receitas")
    assert _cost(window, "A") == 400 and window.server.isEnabled()
    assert app.config.last_api_update is None  # the next start tries again


def test_a_state_file_that_cannot_be_written_is_explained(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)
    window = _starting_window(app, lambda: None)

    window.update_recipes_if_old()

    assert window.log.toPlainText().splitlines()[1:] == [
        "Erro em um arquivo de dados. A atualização das receitas foi interrompida e o arquivo abaixo não foi alterado.",
        f"Arquivo: {Path('config/state.yaml')}",
        "Problema: disco cheio",
        "Corrija o arquivo ou restaure-o a partir de um backup (scripts/backup_data.py).",
    ]
    assert _cost(window, "A") == 400 and window.server.isEnabled()


def test_an_unexpected_error_in_the_download_unlocks_the_window(
    qt: QApplication, app: App, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise RuntimeError("C:\\Users\\jogador\\segredo")

    window = _starting_window(app, broken)
    window.update_recipes_if_old()

    log = window.log.toPlainText()
    assert "erro inesperado" in log and "segredo" not in log  # the details go to the console's log only
    assert "the recipe update failed" in caplog.text
    assert _cost(window, "A") == 400 and window.server.isEnabled()
    assert app.config.last_api_update is None


def test_closing_during_the_download_waits_for_it(qt: QApplication, app: App) -> None:
    app.write_config()
    pending: list[Callable[[], None]] = []
    window = _starting_window(app, lambda: None, pending)
    window.show()
    window.update_recipes_if_old()

    assert not window.close() and window.isVisible()
    assert window.statusBar().currentMessage() == "A janela fecha quando a atualização das receitas terminar."

    pending.pop()()  # the download ends

    assert not window.isVisible()
    assert load_config().last_api_update == app.clock.current


def test_a_broken_data_file_after_the_download_stays_in_the_status_bar(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "ferreiro")

    def download() -> None:
        path.write_text("{not json", encoding="utf-8")

    window = _starting_window(app, download)
    window.update_recipes_if_old()

    assert window.log.toPlainText().splitlines()[1:3] == [
        "Receitas atualizadas pela API.",
        "Erro em um arquivo de dados. Os dados não foram carregados e o arquivo abaixo não foi alterado.",
    ]
    assert window.statusBar().currentMessage().startswith("Erro em um arquivo de dados")
    assert window.table.shown() == {} and window.server.isEnabled()


# ---- the game's language, as the terminal's "Idioma do jogo"
def _choose_language(window: RankingWindow, name: str) -> None:
    """Choose a language in the box at the top, as the player does."""
    index = window.game_language.findText(name)
    window.game_language.setCurrentIndex(index)
    window.game_language.activated.emit(index)


def test_choosing_another_game_language_shows_its_names_and_keeps_the_prices(qt: QApplication, app: App) -> None:
    app.write_config()
    app.name_in("en", {"A": "A in English"})  # as the last download brought it
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))
    assert window.game_language.currentText() == "Português"
    before = _window_rows(window)

    _choose_language(window, "English")

    assert window.log.toPlainText() == (
        "Idioma do jogo: English. Os nomes dos itens estão nesse idioma; os preços foram mantidos."
    )
    assert window.game_language.currentText() == "English" and window.server.isEnabled()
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


def test_a_game_language_never_downloaded_is_not_chosen_in_the_window(qt: QApplication, app: App) -> None:
    get_game_items_path("es").unlink()  # downloaded by an older version, and no internet since
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    _choose_language(window, "Español")

    assert window.log.toPlainText() == (
        "Os nomes em Español ainda não foram baixados: eles vêm com a próxima atualização das receitas, "
        "ao iniciar com internet. O idioma continua Português."
    )
    assert window.game_language.currentText() == "Português" and _cost(window, "A") == 400


def test_a_game_language_that_cannot_be_saved_is_not_shown_as_chosen(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(recipes, "save_state", full_disk)
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    _choose_language(window, "Français")

    assert window.game_language.currentText() == "Português" and app.config.game_language == "pt"
    assert window.log.toPlainText().splitlines()[0] == (
        "Erro em um arquivo de dados. A troca de idioma foi interrompida e o arquivo abaixo não foi alterado."
    )
    assert "Problema: disco cheio" in window.log.toPlainText()
    assert window.server.isEnabled()


def test_the_game_language_cannot_change_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))

    window._lock(True)
    assert not window.game_language.isEnabled() and not window.interface_language.isEnabled()
    window._lock(False)
    assert window.game_language.isEnabled() and window.interface_language.isEnabled()


# ---- the interface's language, as the terminal's "Idioma do programa"
ENGLISH = {
    "Recarregar": "Reload",
    "Itens": "Items",
    "Nível": "Level",
    "Classificação": "Ranking",
    "ferreiro": "smith",
    "Custo de Craft/XP": "Craft cost/XP",
    "Idioma do programa": "Interface language",
    "Idioma do programa: {language}.": "Interface language: {language}.",
    "desconhecido": "unknown",
}


def _choose_interface_language(window: RankingWindow, name: str) -> None:
    """Choose the program's language in the box at the top, as the player does."""
    index = window.interface_language.findText(name)
    window.interface_language.setCurrentIndex(index)
    window.interface_language.activated.emit(index)


def test_choosing_the_interface_language_changes_every_text_at_once_and_next_time(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    translate_to(monkeypatch, tmp_path / "locale", "en", ENGLISH)
    app.write_config()
    window = _starting_window(app, lambda: pytest.fail("nothing may be downloaded"))
    window.item_search.setText("a")
    before = _window_rows(window)

    _choose_interface_language(window, "English")

    assert (app.config.interface_language, i18n.language()) == ("en", "en")
    assert window.reload.text() == "Reload" and window.tabs.tabText(0) == "Items"
    assert window.interface_language_label.text() == "Interface language"
    assert window.table.headerItem().text(LEVEL) == "Level" and window.resources.headerItem().text(1) == "Level"
    assert list(window.table.shown())[0] == "Ranking"  # the groups too
    group = window.table.topLevelItem(0)
    assert group is not None and group.text(NAME) == "Ranking (1 de 4)"  # with the search kept
    assert window.profession.currentText() == "Smith"
    assert window.sort.itemText(window.sort.findData(6)) == "Craft cost/XP"
    assert window.edit_prices.text() == "Editar preços…"  # a text not translated yet: as written
    assert window.statusBar().currentMessage() == "Interface language: English."
    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Yes"  # Qt's own buttons too
    assert window.item_search.text() == "a"  # what the player chose stays
    assert window.game_language.currentText() == "Português" and app.config.game_language == "pt"
    assert saved_interface_language() == "en" and load_config().interface_language == "en"

    _choose_interface_language(window, "Português")  # and back

    assert window.reload.text() == "Recarregar" and _window_rows(window) == before
    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Sim"
    assert saved_interface_language() == "pt"


def test_a_window_opened_in_another_language_shows_it(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    translate_to(monkeypatch, tmp_path / "locale", "en", ENGLISH)
    app.config.interface_language = "en"
    i18n.set_language("en")  # as the window's start does, from state.yaml

    window = _window(app)

    assert window.interface_language.currentText() == "English" and window.reload.text() == "Reload"
    assert window.resources.levels()[0] == "unknown"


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
    translate_to(monkeypatch, tmp_path / "locale", "fr", {"ferreiro": "forgeron au nom bien plus long"})
    monkeypatch.setattr(window_module, "save_state", lambda config: None)
    window = _window(app)
    window.show()  # sized to the Portuguese names first
    qt.processEvents()

    _choose_interface_language(window, "Français")
    qt.processEvents()

    box = window.profession
    assert box.currentText() == "Forgeron au nom bien plus long"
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

    monkeypatch.setattr(window, "ask_server_name", answer)

    window.add_server_button.click()

    # Each refused name asked again, saying why, in the terminal's words (tests/test_flows.py)
    assert asked[0] is None
    assert asked[1] is not None and asked[1].startswith("Nome de servidor inválido")
    assert asked[2] == "Draco já está na lista de servidores."
    assert _servers_shown(window) == ["Draco", "Hell Mina"] and window.server.currentData() == "hell mina"
    assert window.statusBar().currentMessage() == "Servidor Hell Mina adicionado."
    assert load_config().servers == [SERVER, "hell mina"]


def test_adding_a_server_can_be_cancelled(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(app)
    monkeypatch.setattr(window, "ask_server_name", lambda problem: None)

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

    monkeypatch.setattr(window, "confirm_server_removal", confirm)

    window.remove_server_button.click()  # the server chosen: Draco

    assert (
        "Os preços dele não são apagados" in questions[0]
        and str(server_controller.server_prices_dir(SERVER)) in questions[0]
    )
    assert _servers_shown(window) == ["Orukam"] and window.server.currentData() == "orukam"
    assert window.statusBar().currentMessage() == "Servidor Draco removido da lista."
    assert load_config().servers == ["orukam"]
    assert get_resource_prices_path(SERVER).read_bytes() == before


def test_removing_a_server_in_the_window_asks_first_and_keeps_the_last_one(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.config.servers = [SERVER, "orukam"]
    window = _window(app)
    monkeypatch.setattr(window, "confirm_server_removal", lambda text: False)

    window.remove_server_button.click()

    assert _servers_shown(window) == ["Draco", "Orukam"] and app.config.servers == [SERVER, "orukam"]

    app.config.servers = [SERVER]
    window = _window(app)
    monkeypatch.setattr(window, "confirm_server_removal", lambda text: pytest.fail("not asked"))

    window.remove_server_button.click()

    assert window.statusBar().currentMessage() == "O único servidor da lista não pode ser removido."
    assert _servers_shown(window) == ["Draco"]


def test_a_server_list_that_cannot_be_saved_is_not_changed_in_the_window(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    app.config.servers = [SERVER, "orukam"]
    window = _window(app)
    monkeypatch.setattr(server_controller, "save_state", full_disk)
    monkeypatch.setattr(window, "ask_server_name", lambda problem: "Hell Mina")
    monkeypatch.setattr(window, "confirm_server_removal", lambda text: True)

    window.add_server_button.click()
    assert window.statusBar().currentMessage().startswith("A lista de servidores não foi salva")
    window.remove_server_button.click()

    assert window.statusBar().currentMessage().startswith("A lista de servidores não foi salva")
    assert _servers_shown(window) == ["Draco", "Orukam"] and app.config.servers == [SERVER, "orukam"]


def test_choosing_the_same_interface_language_changes_nothing(qt: QApplication, app: App) -> None:
    window = _window(app)
    window.statusBar().showMessage("antes")

    _choose_interface_language(window, "Português")

    assert window.statusBar().currentMessage() == "antes"


@pytest.mark.parametrize(
    "language, yes", [("pt", "&Sim"), ("en", "&Yes"), ("fr", "&Oui"), ("es", "&Sí"), ("de", "&Ja")]
)
def test_qts_own_buttons_follow_the_interface_language(qt: QApplication, language: str, yes: str) -> None:
    window_module.translate_qt(language)

    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == yes
    window_module.translate_qt("pt")


def _untranslated_widgets(root: QWidget) -> list[str]:
    """The texts of ``root`` and its widgets (in ``Pseudo``) that were never translated: every
    label, button, tooltip, placeholder, tab, header and list entry. The lists of servers and
    languages hold names, and the price fields hold prices: none is translated."""
    names = (root.server, root.game_language, root.interface_language) if isinstance(root, RankingWindow) else ()
    texts: list[str] = [root.windowTitle()] if root.windowTitle() != "Dofus Profits" else []
    for widget in [root, *root.findChildren(QWidget)]:
        if widget in names or widget.objectName().startswith("qt_"):
            continue
        texts.append(widget.toolTip())
        if isinstance(widget, (QLabel, QAbstractButton)):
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
    window.every_resource.setChecked(True)
    window.show_prices()

    assert _untranslated_widgets(window) == []
    assert window.statusBar().currentMessage().startswith(OPEN)
    assert window.progress.format().startswith(OPEN)
    assert window.log.placeholderText().startswith(OPEN)
    assert window._data is not None
    dialogs: list[QWidget] = [
        PriceDialog(window._data, app.id("E"), game_language="pt"),
        ResourcePriceDialog(window._data, [app.id("Ferro")], game_language="pt"),
        ResourcePriceDialog(window._data, [app.id("Ferro"), app.id("Ferro")], game_language="pt"),
        PriceListDialog("Preço de venda", "equipamentos", [PriceRequest("A", "A", None)], game_language="pt"),
    ]
    for dialog in dialogs:
        assert _untranslated_widgets(dialog) == [], dialog


# ---- the conversion of the prices at start, as in the terminal
OLD_SERVER = "orukam"


def _old_prices(app: App) -> None:
    """A second server whose prices are still saved by name, as before the switch: one name is no item's."""
    app.config.servers = [SERVER, OLD_SERVER]
    app.config.last_api_update = NOW  # recent: nothing to download after the conversion
    save_data({"A": {"sell_price": 3000, "time_updated": ts(1)}}, get_profession_path(OLD_SERVER, "ferreiro"))
    save_data({"Ferro": {"price": 2, "time_updated": ts(1)}, "Fero": {"price": 1}}, get_resources_path(OLD_SERVER))


def _backups() -> list[Path]:
    """The backups made so far (each test has its own backup folder)."""
    root = backup.DEFAULT_BACKUP_ROOT
    return sorted(root.iterdir()) if root.is_dir() else []


class StartAnswers:
    """The player's answer to the start's question, and what the start said."""

    def __init__(self, convert: bool = True) -> None:
        self.convert = convert
        self.asked: list[str] = []
        self.failures: list[str] = []

    def _ask(self, text: str) -> bool:
        self.asked.append(text)
        return self.convert

    def dialogs(self) -> StartDialogs:
        """These answers as the window's start dialogs."""
        return StartDialogs(convert=self._ask, failed=self.failures.append)


def _converting_window(
    app: App,
    answers: StartAnswers,
    download: Callable[[], None] = lambda: pytest.fail("nothing may be downloaded"),
    pending: list[Callable[[], None]] | None = None,
) -> RankingWindow:
    """A shown window on the test server whose conversion runs at once, or waits in ``pending``."""
    start: Callable[[Callable[[], None]], None] = pending.append if pending is not None else lambda work: work()
    window = RankingWindow(app.config, start=start, download=download, start_dialogs=answers.dialogs())
    window.show()
    return window


def test_without_prices_saved_by_name_the_window_starts_as_before(qt: QApplication, app: App) -> None:
    app.config.last_api_update = NOW
    answers = StartAnswers()
    window = _converting_window(app, answers)

    assert window.start_up()

    assert answers.asked == [] and window.log.toPlainText() == ""
    assert window.server.isEnabled() and _cost(window, "A") == 400
    window.close()


def test_the_window_asks_as_the_terminal_and_a_no_changes_nothing(qt: QApplication, app: App) -> None:
    _old_prices(app)
    answers = StartAnswers(convert=False)
    window = _converting_window(app, answers)

    assert not window.start_up()  # the window is not used: main() ends the program

    assert answers.asked == [terminal_conversion.conversion_text(Conversion([OLD_SERVER], download=False))]
    assert _backups() == [] and not (get_prices_dir() / OLD_SERVER).exists()
    window.close()


def test_the_window_converts_locked_and_empty_then_reads_the_prices(qt: QApplication, app: App) -> None:
    _old_prices(app)
    answers = StartAnswers()
    pending: list[Callable[[], None]] = []
    window = _converting_window(app, answers, pending=pending)

    assert window.start_up()
    # Nothing is ranked or typed while the prices are copied, and the copy is not stopped halfway
    locked = not (window.server.isEnabled() or window.update_prices.isEnabled() or window.stop.isEnabled())
    assert (window.updating_recipes, locked, window.table.shown()) == (True, True, {})
    pending.pop()()  # the conversion runs

    (folder,) = _backups()
    converted = Converted(folder, {OLD_SERVER: [LeftOut("recursos.json", "Fero", 0)]})
    assert window.log.toPlainText() == "Convertendo os preços…\n" + terminal_conversion.converted_text(converted)
    assert window.statusBar().currentMessage() == f"Backup feito em {folder}."
    assert not window.updating_recipes and window.server.isEnabled() and _cost(window, "A") == 400
    window.every_item.setChecked(False)  # only the items with a price
    window.server.setCurrentIndex(1)
    assert window.table.shown() == {RANKED: ["A"]}  # orukam's prices, copied
    window.close()


def test_the_window_downloads_the_catalogue_when_it_never_was(qt: QApplication, app: App) -> None:
    _old_prices(app)
    catalogue = get_game_items_path().read_bytes()
    get_game_items_path().unlink()
    answers = StartAnswers()

    def download() -> None:
        get_game_items_path().write_bytes(catalogue)

    window = _converting_window(app, answers, download=download)
    window.start_up()

    assert "baixar o catálogo de itens do jogo pela API" in answers.asked[0]
    assert answers.failures == [] and (get_prices_dir() / OLD_SERVER).exists()
    window.close()


@pytest.mark.parametrize(
    "error",
    [
        BackupError("o destino já existe"),
        NeedsInternet(ApiError("falha ao baixar equipamentos (ConnectionError: sem rede)")),
        CopyError("os preços de orukam já foram copiados"),
    ],
    ids=["backup", "internet", "copy"],
)
def test_a_conversion_that_fails_is_said_as_the_terminal_says_it_and_closes_the_window(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    _old_prices(app)

    def fail(*args: object) -> Converted:
        raise error

    monkeypatch.setattr(terminal_conversion, "convert", fail)
    monkeypatch.setattr(window_module, "convert", fail)
    app.input.push(["s"])
    with pytest.raises(SystemExit):
        terminal_conversion.convert_prices(app.config, lambda: None)
    terminal = capsys.readouterr().err.strip("\n")
    answers = StartAnswers()
    window = _converting_window(app, answers)

    assert window.start_up()

    assert answers.failures == [terminal]
    assert window.log.toPlainText().endswith(terminal)
    assert not window.isVisible()  # closed, as the terminal ends: the next start tries again


def test_the_window_says_what_was_converted_as_the_terminal_does() -> None:
    for conversion in (Conversion(["draco"], download=False), Conversion(["draco", "orukam"], download=True)):
        assert window_module.conversion_text(conversion) == terminal_conversion.conversion_text(conversion)
    left_out = [LeftOut("ferreiro.json", "Gultar", 2), LeftOut("recursos.json", "Fero", 0)]
    for converted in (
        Converted(Path("/backups/20261209-120000"), {"draco": []}),
        Converted(Path("/backups/20261209-120000"), {"draco": left_out, "orukam": []}),
    ):
        assert window_module.converted_text(converted) == terminal_conversion.converted_text(converted)


def test_a_damaged_file_stops_the_conversion_and_is_explained(qt: QApplication, app: App) -> None:
    _old_prices(app)
    damaged = get_resources_path(OLD_SERVER)
    damaged.write_text("{not json", encoding="utf-8")
    answers = StartAnswers()

    _converting_window(app, answers).start_up()

    (failure,) = answers.failures
    assert failure.splitlines()[:2] == [
        "Erro em um arquivo de dados. A conversão dos preços foi interrompida e o arquivo abaixo não foi alterado.",
        f"Arquivo: {damaged}",
    ]
    assert damaged.read_text(encoding="utf-8") == "{not json"


def test_an_unexpected_error_in_the_conversion_is_said_without_its_details(
    qt: QApplication, app: App, caplog: pytest.LogCaptureFixture
) -> None:
    _old_prices(app)
    get_game_items_path().unlink()  # to be downloaded

    def broken() -> None:
        raise RuntimeError("C:\\Users\\jogador\\segredo")

    answers = StartAnswers()
    _converting_window(app, answers, download=broken).start_up()

    assert answers.failures == [
        "Não foi possível converter os preços: erro inesperado. A conversão será tentada de novo na próxima vez."
    ]
    assert "the conversion of the prices failed" in caplog.text  # the details go to the console's log only


def test_closing_during_the_conversion_waits_for_it(qt: QApplication, app: App) -> None:
    _old_prices(app)
    pending: list[Callable[[], None]] = []
    window = _converting_window(app, StartAnswers(), pending=pending)
    window.start_up()

    assert not window.close() and window.isVisible()
    assert window.statusBar().currentMessage() == "A janela fecha quando a conversão dos preços terminar."

    pending.pop()()  # the conversion ends

    assert not window.isVisible()
    assert (get_prices_dir() / OLD_SERVER).exists()
