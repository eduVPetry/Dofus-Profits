"""The Resources tab: the ingredients nobody manufactures, listed with their prices under what is
manufactured."""

from __future__ import annotations

import pytest
from fakes import SERVER, App, ts
from PySide6.QtWidgets import QApplication
from window_harness import BOUGHT, RANKED, RESOURCES, bought, open_window, resource_tab, select_item, table_rows

from app.models.path_utils import get_resource_prices_path
from app.models.professions import ALL_PROFESSIONS
from app.views.price_dialogs import PriceDialog
from app.views.ranking_table import LEVEL, NAME, PRICE, PROFIT


@pytest.mark.parametrize("by_price", [False, True], ids=["by name", "by price"])
def test_the_resources_tab_lists_the_ingredients_bought(qt: QApplication, app: App, by_price: bool) -> None:
    app.write_resources(RESOURCES)
    window = open_window(app)  # from A
    if by_price:
        resource_tab(window).sort_by_column(PRICE)  # the dearest first
        resource_tab(window).sort_by_column(PRICE)  # again: the cheapest first

    shown = bought(window)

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
    window = open_window(app)

    shown = bought(window)

    assert shown == [("Ferro", "1"), ("Pá (level 5)", "7"), ("Pá (level 40)", "7")]  # one name: by level


def test_names_are_sorted_ignoring_case_and_accents(qt: QApplication, app: App) -> None:
    names = ["ferro", "Água", "Couro", "Ébano", "asa", "Zinco"]
    app.write_resources({name: {} for name in names})
    window = open_window(app)
    resource_tab(window).every_item.setChecked(False)  # those with a price record

    shown = bought(window)

    assert [name for name, _ in shown] == ["Água", "asa", "Couro", "Ébano", "ferro", "Zinco"]
    resource_tab(window).sort_by_column(NAME)  # from A
    assert [name for name, _ in bought(window)] == ["Água", "asa", "Couro", "Ébano", "ferro", "Zinco"]
    resource_tab(window).sort_by_column(NAME)  # again: from Z
    assert [name for name, _ in bought(window)] == ["Zinco", "ferro", "Ébano", "Couro", "asa", "Água"]


def test_the_ingredients_bought_follow_the_price_header(qt: QApplication, app: App) -> None:
    app.write_resources(RESOURCES)
    window = open_window(app)
    page = resource_tab(window)

    page.sort_by_column(PRICE)  # the dearest first, ties still by name
    assert bought(window) == [("Ferro", "100"), ("Lã", "50"), ("Madeira", "50"), ("Couro", "unknown")]

    page.sort_by_column(PRICE)  # again: the cheapest first, unknown still last
    assert bought(window) == [("Lã", "50"), ("Madeira", "50"), ("Ferro", "100"), ("Couro", "unknown")]

    page.sort_by_column(PROFIT)  # a sort the ingredients have no value for: from A
    assert [name for name, _ in bought(window)] == ["Couro", "Ferro", "Lã", "Madeira"]


def test_the_tabs_list_each_kind_of_item(qt: QApplication, app: App) -> None:
    window = open_window(app)

    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == ["Equipment", "Consumables", "Resources"]
    assert window.tab is window.pages["equipment"]
    assert bought(window) == [("Ferro", "1")]
    header = resource_tab(window).table.headerItem()
    assert header is not None and header.text(PRICE) == "Price"  # the price of what is manufactured and of the rest


def test_the_resources_tab_is_read_again_with_the_rest(qt: QApplication, app: App) -> None:
    window = open_window(app)
    assert bought(window) == [("Ferro", "1")]

    app.write_resources(RESOURCES)
    window.load_data()

    assert len(bought(window)) == 4


def test_prices_typed_in_the_dialog_show_in_the_resources_tab(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(app)

    def type_and_close(dialog: PriceDialog) -> int:
        dialog.fields[1].edit.setText("7")  # Ferro, the first ingredient
        dialog.reject()  # closing saves it
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_and_close)
    select_item(window, "A")
    window.tab.edit_prices.click()

    assert bought(window) == [("Ferro", "7")]


def test_the_ingredients_bought_follow_the_level_header(qt: QApplication, app: App) -> None:
    for name, level in (("Prata", 20), ("Cobre", 5), ("Ouro", 20)):
        app.add_item(name, "resources", level=level)
    app.write_resources({name: {"price": 1, "time_updated": ts(1)} for name in ("Ferro", "Prata", "Cobre", "Ouro")})
    window = open_window(app)
    page = resource_tab(window)
    assert [level for _, level, _ in page.table.bought_shown()] == ["5", "unknown", "20", "20"]  # from A

    page.sort_by_column(LEVEL)  # the highest on top, as the items
    assert [name for name, _ in bought(window)] == ["Ouro", "Prata", "Cobre", "Ferro"]  # one level: from A
    assert [level for _, level, _ in page.table.bought_shown()] == ["20", "20", "5", "unknown"]  # unknown last

    page.sort_by_column(LEVEL)  # again: the lowest on top
    assert [name for name, _ in bought(window)] == ["Cobre", "Ouro", "Prata", "Ferro"]  # unknown still last

    page.first_level.setValue(10)  # the range leaves out the known levels outside it, not the unknown
    assert [name for name, _ in bought(window)] == ["Ouro", "Prata", "Ferro"]


def test_every_item_lists_the_recipes_ingredients_without_a_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10, "Linho": 3}}})
    app.write_recipes("jeweller", {"Anel": {"level": 1, "recipe": {"Ouro": 1}}})  # a profession not chosen
    before = get_resource_prices_path(SERVER).read_bytes()
    window = open_window(app)
    page = resource_tab(window)
    page.every_item.setChecked(False)
    assert bought(window) == [("Ferro", "1")]

    page.every_item.setChecked(True)

    # Each once: Ferro has a record and is an ingredient too; the jeweller is not one of the professions
    assert bought(window) == [("Ferro", "1"), ("Linho", "unknown")]
    page.sort_by_column(PRICE)  # the dearest first: unknown prices still last
    assert [name for name, _ in bought(window)] == ["Ferro", "Linho"]
    page.item_search.setText("lin")
    assert [row.text(NAME) for row in table_rows(page.table) if not row.isHidden()] == ["[Linho]"]

    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"Ferro": 10, "Linho": 3, "Prata": 1}}})
    window.load_data()  # the recipes are read again with the rest
    page.item_search.clear()
    assert [name for name, _ in bought(window)] == ["Ferro", "Linho", "Prata"]

    page.every_item.setChecked(False)
    assert bought(window) == [("Ferro", "1")]
    assert get_resource_prices_path(SERVER).read_bytes() == before  # listing writes nothing


def test_show_only_manufacturable_hides_the_ingredients_bought(qt: QApplication, app: App) -> None:
    app.write_recipes("lumberjack", {"Tábua": {"level": 10, "recipe": {"Madeira": 10}}})
    app.write_catalogue([], ["Tábua", "Madeira"])
    app.write_items("lumberjack", {"Tábua": {"price": 600, "time_updated": ts(1)}})
    app.write_resources(RESOURCES)
    app.config.professions = ["smith", "lumberjack"]
    window = open_window(app)
    page = resource_tab(window)
    window.tabs.setCurrentIndex(2)
    page.profession.setCurrentIndex(page.profession.findData(ALL_PROFESSIONS))
    assert page.table.shown() == {RANKED: ["Tábua"], BOUGHT: ["Couro", "Ferro", "Lã", "Madeira"]}
    assert window.statusBar().currentMessage().endswith(" · Ingredients bought: 4")

    page.only_manufacturable.setChecked(True)

    assert page.table.shown() == {RANKED: ["Tábua"]}
    assert "Ingredients bought" not in window.statusBar().currentMessage()
