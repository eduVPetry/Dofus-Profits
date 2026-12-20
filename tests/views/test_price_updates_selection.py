"""Updating prices from the Resources tab, of what is selected, and of every item of a profession, those
without a price too."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import App, ts
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication, QTreeWidget
from update_harness import DONE, RECIPES, FakePrompts, log_lines, noting_questions, open_update_window, unpriced_app
from window_harness import INCOMPLETE, UNKNOWN, resource_tab

from app.controllers import window_update
from app.models.io_utils import DataFileWriteError
from app.models.price_book import AnyPriceBook, PriceBook
from app.models.professions import ALL_PROFESSIONS
from app.views.price_dialogs import ResourcePriceDialog
from app.views.ranking_table import PRICE
from app.views.window import RankingWindow


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with the smith's recipes, and no price yet."""
    return unpriced_app(monkeypatch)


# ---------------------------------------------------------------- the Resources tab, and what is selected
def _select(tree: QTreeWidget, names: set[str]) -> None:
    """Select the rows of ``names`` in a table."""
    rows = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    for row in rows:  # the ranking's rows are under group headers; the resources' at the top
        assert row is not None
        children = [row.child(j) for j in range(row.childCount())] or [row]
        for child in children:
            assert child is not None
            child.setSelected(child.text(0)[1:-1] in names)  # shown in brackets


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
    prompts = FakePrompts(confirm=noting_questions(questions))
    window = open_update_window(app, prompts)
    tip = window.panel.update_prices.toolTip()
    window.tabs.setCurrentIndex(2)
    assert window.panel.update_prices.toolTip() != tip  # says what it does in this tab
    page = resource_tab(window)
    page.profession.setCurrentIndex(page.profession.findData(ALL_PROFESSIONS))
    page.item_search.setText("Mad")  # the search does not change what is updated

    window.panel.update_prices.click()

    assert questions[0].startswith(
        "Update the prices of 1 items of every profession of level 1-200 and of their ingredients?\n\n"
        "The prices of 3 listed ingredient(s) nobody manufactures are updated too.\n\nRecent prices are kept."
    )
    # One visit to the market: the manufactured resource, then the ingredients; Ferro is recent
    assert app.market.calls == [("resources", "Tábua"), ("resources", "Couro"), ("resources", "Madeira")]
    assert prompts.asked == [("market", "resources")]
    assert (app.resources()["Couro"]["price"], app.resources()["Ferro"]["price"]) == (30, 10)
    assert app.items("lumberjack")["Tábua"]["price"] == 700
    assert log_lines(window)[-1] == DONE
    window.tabs.setCurrentIndex(0)
    assert window.panel.update_prices.toolTip() == tip


def test_on_the_resources_tab_with_nothing_manufactured_the_update_reads_the_ingredients_listed(
    app: App, qt: QApplication
) -> None:
    app.write_resources(
        {"Ferro": {"price": 10, "time_updated": ts(1)}, "Madeira": {"price": 10}, "Couro": {"price": 10}}
    )
    app.market.prices = {"Madeira": 50, "Couro": 30}
    questions: list[str] = []
    prompts = FakePrompts(confirm=noting_questions(questions))
    window = open_update_window(app, prompts)
    window.tabs.setCurrentIndex(2)

    window.panel.update_prices.click()

    assert questions[0].startswith("Update the prices of 3 listed resource(s)?\n\nRecent prices are kept.")
    assert app.market.calls == [("resources", "Couro"), ("resources", "Madeira")]  # Ferro is recent
    assert (app.resources()["Couro"]["price"], app.resources()["Ferro"]["price"]) == (30, 10)
    assert log_lines(window)[-1] == DONE


def test_show_only_manufacturable_leaves_the_ingredients_out_of_the_update(app: App, qt: QApplication) -> None:
    app.write_resources({"Madeira": {"price": 10}})
    prompts = FakePrompts()
    window = open_update_window(app, prompts)
    window.tabs.setCurrentIndex(2)
    resource_tab(window).only_manufacturable.setChecked(True)

    window.panel.update_prices.click()

    assert prompts.asked == [] and window.running is None
    assert window.statusBar().currentMessage() == "There are no items of level 1-200 in any profession."


def test_declining_the_resources_update_reads_nothing(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    questions: list[str] = []

    def decline(text: str) -> bool:
        questions.append(text)
        return False

    prompts = FakePrompts(confirm=decline)
    window = open_update_window(app, prompts)
    window.tabs.setCurrentIndex(2)

    window.panel.update_prices.click()
    assert len(questions) == 1
    window.updates.running = window_update.PriceUpdate.__new__(window_update.PriceUpdate)  # another update runs
    window.updates.update_listed(window.tab)  # not even asked

    assert len(questions) == 1 and prompts.asked == [] and app.market.calls == []


def test_updating_the_selected_ingredients_reads_their_prices_keeping_recent_ones(app: App, qt: QApplication) -> None:
    app.write_resources({"Ferro": {"price": 10, "time_updated": ts(1)}, "Couro": {"price": 10}})
    app.market.prices = {"Couro": 30}
    questions: list[str] = []
    window = open_update_window(app, FakePrompts(confirm=noting_questions(questions)))
    page = resource_tab(window)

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
    window = open_update_window(app, FakePrompts(confirm=noting_questions(questions)))
    page = resource_tab(window)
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
    window = open_update_window(app, FakePrompts())
    page = resource_tab(window)

    _select(page.table, {"Couro"})
    page.table.setCurrentItem(page.table.selectedItems()[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    page.edit_prices.click()

    assert opened == ["Price of [Couro]"]


def test_resources_of_a_shared_name_are_typed_even_when_recent(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.add_item("Madeira", "resources", level=150)
    prompts = FakePrompts(typed={"Madeira": 12})
    window = open_update_window(app, prompts)
    page = resource_tab(window)

    _select(page.table, {"Madeira (unknown level)", "Ferro"})
    page.update_selected.click()

    assert app.market.calls == []  # Ferro is recent: kept
    assert ("list", "Price", "resources", [("Madeira (unknown level)", 10)]) in prompts.asked
    assert app.resources()["Madeira"]["price"] == 12


def test_with_reading_off_the_selected_items_come_as_one_list_even_recent_ones(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    app.config.automation = False
    questions: list[str] = []
    prompts = FakePrompts(typed={"Espada": 1100}, confirm=noting_questions(questions))
    window = open_update_window(app, prompts, levels=(1, 200))

    _select(window.tab.table, {"Espada", "Machado"})
    window.tab.update_selected.click()

    assert "Recent prices are kept." not in questions[0]  # only prices read are kept
    assert "Automatic reading is off: you type the prices." in questions[0]
    assert prompts.asked[1] == ("list", "Price", "equipment", [("Espada", 900), ("Machado", 900)])
    assert ("list", "Price", "resources", [("Ferro", 10), ("Madeira", 10)]) in prompts.asked
    assert app.items("smith")["Espada"]["price"] == 1100


def test_the_selection_stays_when_the_tables_are_shown_again(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    window = open_update_window(app, FakePrompts(), levels=(1, 200))
    _select(window.tab.table, {"Espada", "Arco"})
    window.tab.table.setCurrentItem(window.tab.table.selectedItems()[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
    current = window.tab.table.selected_item()
    _select(resource_tab(window).table, {"Couro"})

    window.tab.sort.setCurrentIndex(window.tab.sort.findData("min_price_or_cost"))  # ranked in another order
    resource_tab(window).sort_by_column(PRICE)
    window.load_data()

    assert set(window.tab.table.selected_items()) == {app.id("Espada"), app.id("Arco")}
    assert window.tab.table.selected_item() == current and current is not None  # Editar preços still acts on it
    assert resource_tab(window).table.selected_items() == [app.id("Couro")]


def test_declining_an_update_of_the_selection_reads_nothing(app: App, qt: QApplication) -> None:
    _recent_prices(app)
    prompts = FakePrompts(confirm=lambda text: False)
    window = open_update_window(app, prompts)
    window.updates.update_selected(window.tab)  # nothing selected: not even asked

    _select(resource_tab(window).table, {"Ferro"})
    resource_tab(window).update_selected.click()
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
        page = resource_tab(window)
        states.append(
            (window.tab.update_selected.isEnabled(), page.update_selected.isEnabled(), page.edit_prices.isEnabled())
        )
        page.open_price_dialog()  # a double-click: does nothing while the update writes the prices

    window = open_update_window(app, FakePrompts(on_question=note))
    page = resource_tab(window)
    _select(window.tab.table, {"Espada"})
    _select(page.table, {"Ferro"})
    assert window.tab.update_selected.isEnabled() and page.update_selected.isEnabled() and page.edit_prices.isEnabled()

    window.tab.update_selected.click()

    assert states and all(state == (False, False, False) for state in states)
    assert opened == []  # the update's error handling would hide a failure raised in the dialog
    assert window.tab.update_selected.isEnabled() and page.update_selected.isEnabled() and page.edit_prices.isEnabled()


# ---------------------------------------------------------------- every item of the profession
def test_every_item_lists_the_recipes_without_a_price_too(app: App, qt: QApplication) -> None:
    app.write_recipes("smith", {**RECIPES, "Escudo": {"recipe": {"Ferro": 1}}})  # no level
    app.write_items("smith", {"Machado": {"price": 900, "time_updated": ts(1)}})
    window = open_update_window(app, FakePrompts(), levels=(1, 30))
    assert window.tab.every_item.isChecked()  # by default
    assert window.tab.table.shown() == {INCOMPLETE: ["Espada", "Machado"], UNKNOWN: ["Escudo"]}  # Arco: level 50
    window.tab.last_level.setValue(200)
    assert window.tab.table.shown()[INCOMPLETE] == ["Arco", "Espada", "Machado"]  # each listed once, from A

    window.tab.every_item.setChecked(False)
    assert window.tab.table.shown() == {INCOMPLETE: ["Machado"]}  # no ingredient prices: incomplete


def test_updating_selected_items_reads_them_and_their_ingredients(app: App, qt: QApplication) -> None:
    app.write_resources({"Madeira": {"price": 40, "time_updated": ts(1)}})  # recent: kept
    app.market.prices = {"Arco": 3000}
    questions: list[str] = []
    prompts = FakePrompts(confirm=noting_questions(questions))
    window = open_update_window(app, prompts, levels=(1, 200))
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
    window = open_update_window(app, FakePrompts(confirm=noting_questions(questions)), levels=(1, 200))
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

    window = open_update_window(app, FakePrompts(confirm=decline))
    window.tab.profession.setCurrentIndex(window.tab.profession.findData(ALL_PROFESSIONS))

    window.panel.update_prices.click()

    # Espada (10), Machado (20) and Chapéu (5); Arco is level 50
    assert questions[0].startswith(
        "Update the prices of 3 items of every profession of level 1-30 and of their ingredients?"
    )


def test_an_item_updated_without_a_price_stays_listed(app: App, qt: QApplication) -> None:
    window = open_update_window(app, FakePrompts(type_unread=False), levels=(1, 200))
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
    window = open_update_window(app, prompts, levels=(1, 200))
    window.tab.every_item.setChecked(True)
    _select(window.tab.table, {"Arco"})
    monkeypatch.setattr(PriceBook, "ensure_records", full_disk)

    window.tab.update_selected.click()

    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert prompts.asked == [] and window.running is None
