"""The ranking window (Phase 11): the same results as option 2, best item first."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

from collections.abc import Iterator

import pytest
from flow_harness import SERVER, App, split_ranking, ts, unknown_level_names
from PySide6.QtWidgets import QApplication

import main
from app.path_utils import get_profession_path
from app.ranking import SORTS
from app.window import RankingWindow

RANKED, INCOMPLETE, UNKNOWN = (
    "Classificação",
    "Cálculo incompleto (fora da classificação)",
    "Nível desconhecido (fora da classificação e do filtro de nível)",
)

# name: (level, sell price, craft cost), as in test_ranking_characterization.py: every sort differs
ITEMS = {"A": (10, 1000, 400), "B": (20, 500, 450), "C": (30, 300, 600), "D": (25, 2000, 1000)}


@pytest.fixture(scope="module")
def qt() -> Iterator[QApplication]:
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    app = App(monkeypatch)
    recipes = {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()}
    recipes["E"] = {"level": 15, "recipe": {"Ferro": 100}}  # no sell price: incomplete (D-7)
    recipes["F"] = {"recipe": {"Ferro": 100}}  # typed by the user, no level (D-9)
    app.write_recipes("ferreiro", recipes)
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(1)}})
    items = {n: {"sell_price": sell, "time_updated": ts(1)} for n, (_, sell, _) in ITEMS.items()}
    items["E"] = {}
    items["F"] = {"sell_price": 500, "time_updated": ts(1)}
    app.write_items("ferreiro", items)
    app.write_items("alfaiate", {"Chapéu": {"sell_price": 700, "time_updated": ts(1)}})
    app.write_recipes("alfaiate", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10}}})
    return app


def _window(app: App) -> RankingWindow:
    return RankingWindow(app.config)


def _choose_sort(window: RankingWindow, number: int) -> None:
    window.sort.setCurrentIndex([sort.number for sort in SORTS].index(number))


@pytest.mark.parametrize(
    "number, terminal_answer",
    [(1, "1-200"), (2, "1-200"), (3, "1-200"), (4, "1-200"), (5, "1-200"), (6, "30"), (7, "30")],
)
def test_every_sort_shows_what_option_2_shows_best_first(
    qt: QApplication, app: App, number: int, terminal_answer: str
) -> None:
    app.run(main.option2, ["1", str(number), terminal_answer])
    ranked, incomplete = split_ranking(app.displayed[-1])
    unknown = unknown_level_names(app.displayed[-1])

    window = _window(app)
    window.user_level.setValue(30)
    _choose_sort(window, number)

    shown = window.shown()
    assert shown.get(RANKED, []) == list(reversed(ranked))
    assert shown.get(INCOMPLETE, []) == incomplete
    assert shown.get(UNKNOWN, []) == unknown


def test_the_level_range_filters_and_may_be_typed_backwards(qt: QApplication, app: App) -> None:
    window = _window(app)
    _choose_sort(window, 2)

    window.first_level.setValue(25)
    window.last_level.setValue(15)

    assert window.shown()[RANKED] == ["D", "B", "E"]  # highest level first; E has a level but no price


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
    assert (row.text(0), row.text(4), row.text(6)) == ("E", "incompleto", "preço de venda")


def test_changing_profession_or_server_loads_its_files(qt: QApplication, app: App) -> None:
    app.config.servers = [SERVER, "outro"]
    window = _window(app)

    window.profession.setCurrentIndex(1)
    assert window.shown() == {RANKED: ["Chapéu"]}

    window.server.setCurrentIndex(1)  # nothing stored for that server yet
    assert window.shown() == {}


def test_reload_reads_prices_changed_elsewhere(qt: QApplication, app: App) -> None:
    window = _window(app)
    assert INCOMPLETE in window.shown()

    app.write_items("ferreiro", {"E": {"sell_price": 5000, "time_updated": ts(0)}})
    window.reload.click()

    assert window.shown() == {RANKED: ["E"]}


def test_a_broken_data_file_is_reported_and_left_alone(qt: QApplication, app: App) -> None:
    path = get_profession_path(SERVER, "ferreiro")
    path.write_text("{not json", encoding="utf-8")

    window = _window(app)

    assert window.shown() == {}
    assert "Erro em um arquivo de dados" in window.statusBar().currentMessage()
    assert path.read_text(encoding="utf-8") == "{not json"


def test_without_professions_the_window_says_so(qt: QApplication, app: App) -> None:
    app.config.professions = []

    window = _window(app)

    assert window.shown() == {}
    assert "Nenhum servidor ou profissão" in window.statusBar().currentMessage()
