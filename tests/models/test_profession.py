"""One profession's prices and recipes, loaded together with the game's catalogue and valued at current prices."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import app.models.price_book
from app.models.dofus_types import GameItem
from app.models.game_items import GameItems
from app.models.io_utils import save_by_id
from app.models.path_utils import (
    get_game_items_path,
    get_game_recipes_path,
    get_item_prices_path,
    get_resource_prices_path,
)
from app.models.profession import AllProfessions, OldestPrice, Profession, Row
from app.models.professions import ALL_PROFESSIONS
from app.models.ranking import Entry, sort_named

SERVER = "dakal"

# The items' ids in the game
ESPADA, MACHADO, FACA, ARCO, MARTELO, ADAGA, LOW_GULTAR, HIGH_GULTAR = 44, 45, 46, 47, 48, 49, 50, 51
HIGH_ASTUTO, LOW_ASTUTO = 52, 53
FERRO, MADEIRA, COURO = 311, 312, 313

CATALOGUE: dict[int, GameItem] = {
    ESPADA: {"name": "Espada", "market": "equipment", "level": 10},
    MACHADO: {"name": "Machado", "market": "equipment", "level": 20},
    FACA: {"name": "Faca", "market": "equipment"},  # the game gives it no level
    ARCO: {"name": "Arco", "market": "equipment"},
    MARTELO: {"name": "Martelo", "market": "equipment", "level": 50},
    ADAGA: {"name": "Adaga", "market": "equipment", "level": 20},
    LOW_GULTAR: {"name": "Gultar", "market": "equipment", "level": 30},
    HIGH_GULTAR: {"name": "Gultar", "market": "equipment", "level": 60},
    HIGH_ASTUTO: {"name": "Astuto", "market": "equipment", "level": 100},
    LOW_ASTUTO: {"name": "Astuto", "market": "equipment", "level": 59},
    FERRO: {"name": "Ferro", "market": "resources", "level": 1},
    MADEIRA: {"name": "Madeira", "market": "resources", "level": 1},
    COURO: {"name": "Couro", "market": "resources", "level": 1},
}


def _write(path: Path, data: dict[int, Any]) -> None:
    """Write a data file by item id, as the program does."""
    save_by_id(data, path)


def _setup(
    recipes: dict[int, Any],
    items: dict[int, Any] | None = None,
    resources: dict[int, Any] | None = None,
    catalogue: dict[int, GameItem] | None = None,
) -> Profession:
    """Write the catalogue (``CATALOGUE`` with ``catalogue``'s items) and ferreiro's three files on
    the test server, and load them."""
    _write(get_game_items_path("pt"), CATALOGUE | (catalogue or {}))
    _write(get_game_recipes_path("smith"), recipes)
    _write(get_item_prices_path(SERVER, "smith"), items or {})
    _write(get_resource_prices_path(SERVER), resources or {})
    return Profession.load(SERVER, "smith", GameItems.load("pt"))


def test_load_reads_the_three_files_of_the_profession_and_server() -> None:
    data = _setup(
        {ESPADA: {"recipe": {FERRO: 2}}},
        {ESPADA: {"price": 1000}},
        {FERRO: {"price": 100}},
    )

    assert data.name == "smith"
    assert data.items.price(ESPADA) == 1000
    assert data.resources.price(FERRO) == 100
    assert data.has_recipe(ESPADA)
    assert not data.has_recipe(MACHADO)
    assert data.recipe(ESPADA) == {FERRO: 2}
    assert data.recipe(MACHADO) == {}


def test_valuation_uses_current_prices() -> None:
    data = _setup({ESPADA: {"recipe": {FERRO: 2}}}, {ESPADA: {"price": 1000}})
    assert data.valuation(ESPADA).manufacturing_cost is None  # Ferro has no price yet
    assert data.valuation(ESPADA).missing_ingredients == ("Ferro",)  # named as the player sees it

    data.resources.set_price(FERRO, 100)

    assert data.valuation(ESPADA).manufacturing_cost == 200


def test_an_item_without_recipe_is_valued_as_incomplete_and_keeps_its_level() -> None:
    data = _setup({}, {ESPADA: {"price": 1000}})

    valuation = data.valuation(ESPADA)

    assert valuation.recipe_unknown
    assert valuation.profit is None
    assert data.level(ESPADA) == 10  # the level is the item's, in the catalogue
    assert data.level(FACA) is None


def test_recipes_in_levels_go_from_the_highest_level_and_count_unknown_levels() -> None:
    data = _setup(
        {
            ESPADA: {"recipe": {FERRO: 1}},
            MACHADO: {"recipe": {FERRO: 1}},
            FACA: {"recipe": {FERRO: 1}},  # no level in the catalogue
            ARCO: {"recipe": {FERRO: 1}},
            MARTELO: {"recipe": {FERRO: 1}},
            ADAGA: {"recipe": {FERRO: 1}},
        }
    )

    assert data.recipes_in_levels(10, 20) == ([ADAGA, MACHADO, ESPADA], 2)  # by name within a level
    assert data.recipes_in_levels(60, 70) == ([], 2)


def test_ingredients_of_several_items_are_merged() -> None:
    data = _setup(
        {
            ESPADA: {"recipe": {FERRO: 2, MADEIRA: 1}},
            MACHADO: {"recipe": {MADEIRA: 3, COURO: 1}},
        }
    )

    # Whichever recipe is read first, the ingredient they share does not hide the ones after it
    assert data.ingredients([ESPADA, MACHADO]) == {FERRO, MADEIRA, COURO}
    assert data.ingredients([MACHADO, ESPADA]) == {FERRO, MADEIRA, COURO}


def test_rows_give_item_name_level_and_valuation_in_order() -> None:
    data = _setup(
        {ESPADA: {"recipe": {FERRO: 2}}, FACA: {"recipe": {FERRO: 1}}},
        {ESPADA: {"price": 1000}},
        {FERRO: {"price": 100}},
    )

    rows = data.rows([FACA, ESPADA])

    assert [(row.item, row.name, row.level) for row in rows] == [(FACA, "Faca", None), (ESPADA, "Espada", 10)]
    assert rows[1].valuation == data.valuation(ESPADA)


def test_items_of_one_name_are_shown_with_their_level() -> None:
    data = _setup({LOW_GULTAR: {"recipe": {FERRO: 1}}, HIGH_GULTAR: {"recipe": {FERRO: 2}}})

    assert [row.name for row in data.rows([LOW_GULTAR, HIGH_GULTAR, ESPADA])] == [
        "Gultar (level 30)",
        "Gultar (level 60)",
        "Espada",
    ]


def test_the_item_sort_puts_items_of_one_name_by_level_as_numbers() -> None:
    same = {"recipe": {FERRO: 1}}
    data = _setup({HIGH_ASTUTO: same, LOW_ASTUTO: same, ESPADA: same}, {}, {FERRO: {"price": 1}})

    ranking = data.ranking(sort_named("item"), every_recipe=True)  # the window's Item column

    # 59 before 100, though "100" comes first as text; and Astuto before Espada
    assert [row.name for row in ranking.ranked] == ["Astuto (level 59)", "Astuto (level 100)", "Espada"]


def test_an_item_missing_from_the_catalogue_is_named_by_its_id() -> None:
    data = _setup({}, {999: {"price": 10}})

    assert data.row(999) == Row(999, "Item 999 (not in the catalogue)", None, data.valuation(999))


def test_ranking_entries_list_stored_items_and_set_apart_unknown_levels() -> None:
    data = _setup(
        {
            ESPADA: {"recipe": {FERRO: 2}},
            FACA: {"recipe": {FERRO: 1}},
            MACHADO: {"recipe": {FERRO: 3}},  # no price record: not listed
        },
        {ESPADA: {"price": 1000}, FACA: {"price": 300}},
        {FERRO: {"price": 100}},
    )

    entries, unknown_level = data.ranking_entries()

    assert entries == [Entry(ESPADA, "Espada", 10, data.valuation(ESPADA))]
    assert unknown_level == [data.row(FACA)]


def test_the_ranking_lists_only_the_items_with_a_price_record_unless_asked_for_every_recipe() -> None:
    data = _setup(
        {ESPADA: {"recipe": {FERRO: 2}}, MACHADO: {"recipe": {FERRO: 3}}},  # Machado: no price record
        {ESPADA: {"price": 1000}},
        {FERRO: {"price": 100}},
    )

    ranking = data.ranking(sort_named("profit"))

    assert [row.name for row in ranking.ranked] == ["Espada"]
    assert ranking.incomplete == [] and ranking.unknown_level == []


def test_items_of_equal_value_are_ranked_from_a_to_z() -> None:
    same = {"recipe": {FERRO: 1}}
    price = {"price": 1000}
    data = _setup(
        {item: same for item in (MARTELO, ADAGA, MACHADO, LOW_GULTAR, ESPADA, FACA, ARCO)},
        {MARTELO: price, ADAGA: price, MACHADO: price, FACA: price, ARCO: price},
        {FERRO: {"price": 100}},
    )

    ranking = data.ranking(sort_named("profit"), every_recipe=True)

    assert [row.name for row in ranking.ranked] == ["Adaga", "Machado", "Martelo"]
    assert [row.name for row in ranking.incomplete] == ["Espada", "Gultar (level 30)"]  # no price yet
    assert [row.name for row in ranking.unknown_level] == ["Arco", "Faca"]


# ---------------------------------------------------------------- every profession at once
def _all() -> AllProfessions:
    """The smith (Espada, Machado; a price for Faca, without a recipe) and the tailor (Arco), together."""
    smith = _setup(
        {ESPADA: {"recipe": {FERRO: 2}}, MACHADO: {"recipe": {FERRO: 3}}},
        items={FACA: {"price": 90, "time_updated": "2026-01-01T00:00:00"}},
        resources={FERRO: {"price": 10, "time_updated": "2026-01-01T00:00:00"}},
    )
    _write(get_game_recipes_path("tailor"), {ARCO: {"recipe": {MADEIRA: 1}}})
    _write(get_item_prices_path(SERVER, "tailor"), {ARCO: {"price": 500, "time_updated": "2026-01-01T00:00:00"}})
    return AllProfessions([smith, Profession.load(SERVER, "tailor", smith.catalogue)])


def test_all_professions_hold_every_recipe_and_price() -> None:
    data = _all()

    assert data.name == ALL_PROFESSIONS
    assert set(data.recipes) == {ESPADA, MACHADO, ARCO}
    assert data.items.ids() == [FACA, ARCO]
    assert data.items.price(ARCO) == 500 and data.items.price(FACA) == 90
    assert data.items.price(MARTELO) is None  # no profession has it
    assert not data.items.is_fresh(MARTELO, 24) and not data.items.is_suspicious(MARTELO)
    assert data.ingredients([ESPADA, ARCO]) == {FERRO, MADEIRA}


def test_all_professions_save_each_price_in_its_own_professions_file() -> None:
    data = _all()

    data.items.set_price(ESPADA, 1200)  # a smith's recipe
    data.items.set_price(ARCO, 600)  # a tailor's
    data.items.mark_suspicious(FACA)  # priced by the smith, without a recipe
    data.items.ensure_records([MACHADO])

    smith = json.loads(get_item_prices_path(SERVER, "smith").read_text(encoding="utf-8"))
    tailor = json.loads(get_item_prices_path(SERVER, "tailor").read_text(encoding="utf-8"))
    assert set(smith) == {str(ESPADA), str(MACHADO), str(FACA)} and set(tailor) == {str(ARCO)}
    assert smith[str(ESPADA)]["price"] == 1200 and tailor[str(ARCO)]["price"] == 600
    assert data.items.is_suspicious(FACA) and data.items.is_fresh(ARCO, 24)
    assert data.items.price(FACA) is None and data.items.saved_price(FACA) == 90  # set aside, still known
    assert data.items.saved_price(MARTELO) is None
    assert data.items.updated(ARCO) is not None and data.items.updated(MARTELO) is None
    with pytest.raises(ValueError, match="no profession"):
        data.items.set_price(MARTELO, 10)


def test_all_professions_keep_items_listed_saving_each_file_once(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _all()
    get_item_prices_path(SERVER, "tailor").unlink()  # so the tailor's file has a record to add too
    saved: list[Path] = []

    def count(entries: Mapping[int, object], path: Path) -> None:
        saved.append(path)
        save_by_id(entries, path)

    monkeypatch.setattr(app.models.price_book, "save_by_id", count)
    data.items.ensure_records([ESPADA, ARCO, MACHADO])

    assert sorted(saved) == sorted(get_item_prices_path(SERVER, name) for name in ("smith", "tailor"))
    assert data.items.ids() == sorted([ESPADA, MACHADO, FACA, ARCO])
    with pytest.raises(ValueError, match="no profession"):
        data.items.ensure_records([MARTELO])


def test_no_profession_cannot_be_combined() -> None:
    with pytest.raises(ValueError, match="no profession"):
        AllProfessions([])


# ---------------------------------------------------------------- ingredients the profession manufactures too
# A trophy's recipe holds the lesser trophy, manufactured by the same profession: Machado (a "Locker") needs
# an Espada (a "Minor Locker"), and Martelo (a "Major Locker") needs a Machado
CHAIN = {
    ESPADA: {"recipe": {FERRO: 2}},
    MACHADO: {"recipe": {ESPADA: 1, MADEIRA: 1}},
    MARTELO: {"recipe": {MACHADO: 1, COURO: 1}},
}


def test_an_ingredient_cheaper_to_manufacture_is_counted_at_its_manufacturing_cost() -> None:
    data = _setup(
        CHAIN, {MACHADO: {"price": 1000}}, {ESPADA: {"price": 500}, FERRO: {"price": 100}, MADEIRA: {"price": 10}}
    )

    valuation = data.valuation(MACHADO)

    assert valuation.manufacturing_cost == 210  # Espada manufactured for 200 rather than bought for 500, plus Madeira
    assert valuation.manufactured_ingredients == ("Espada",)


def test_an_ingredient_cheaper_to_buy_is_counted_at_its_price() -> None:
    data = _setup(CHAIN, {}, {ESPADA: {"price": 150}, FERRO: {"price": 100}, MADEIRA: {"price": 10}})

    valuation = data.valuation(MACHADO)

    assert valuation.manufacturing_cost == 160 and valuation.manufactured_ingredients == ()


def test_a_tie_between_buying_and_manufacturing_buys() -> None:
    data = _setup(CHAIN, {}, {ESPADA: {"price": 200}, FERRO: {"price": 100}, MADEIRA: {"price": 10}})
    assert data.valuation(MACHADO).manufactured_ingredients == ()


def test_an_ingredient_without_a_price_is_manufactured_and_one_without_a_complete_recipe_bought() -> None:
    manufactured = _setup(CHAIN, {}, {FERRO: {"price": 100}, MADEIRA: {"price": 10}})
    bought = _setup(CHAIN, {}, {ESPADA: {"price": 500}, MADEIRA: {"price": 10}})  # Ferro unknown
    neither = _setup(CHAIN, {}, {MADEIRA: {"price": 10}})

    assert manufactured.valuation(MACHADO).manufacturing_cost == 210
    assert bought.valuation(MACHADO).manufacturing_cost == 510
    assert neither.valuation(MACHADO).missing_ingredients == ("Espada",)  # the ingredient, not Ferro


def test_manufacturing_goes_down_every_level_of_the_recipes() -> None:
    data = _setup(
        CHAIN,
        {},
        {
            MACHADO: {"price": 900},
            ESPADA: {"price": 500},
            FERRO: {"price": 100},
            MADEIRA: {"price": 10},
            COURO: {"price": 5},
        },
    )

    valuation = data.valuation(MARTELO)

    assert (
        valuation.manufacturing_cost == 215
    )  # Machado manufactured for 210, itself with a manufactured Espada, plus Couro
    assert valuation.manufactured_ingredients == ("Machado",)


def test_the_ingredients_of_an_ingredient_the_profession_manufactures_are_needed_too() -> None:
    data = _setup(CHAIN)

    assert data.ingredients([MARTELO]) == {MACHADO, COURO, ESPADA, MADEIRA, FERRO}
    assert data.ingredients([ESPADA]) == {FERRO}
    assert data.used_as_ingredients() == {FERRO, ESPADA, MADEIRA, MACHADO, COURO}


def test_without_recursion_only_the_recipes_own_ingredients_count_each_at_its_price() -> None:
    data = _setup(CHAIN, {}, {ESPADA: {"price": 500}, FERRO: {"price": 100}, MADEIRA: {"price": 10}})
    data.recursive = False

    assert data.ingredients([MARTELO]) == {MACHADO, COURO}
    valuation = data.valuation(MACHADO)
    assert valuation.manufacturing_cost == 510  # the Espada bought, though cheaper to manufacture
    assert valuation.manufactured_ingredients == ()
    unpriced = _setup(CHAIN, {}, {FERRO: {"price": 100}, MADEIRA: {"price": 10}})
    unpriced.recursive = False
    assert unpriced.valuation(MACHADO).missing_ingredients == ("Espada",)  # not manufactured instead


def test_an_ingredient_another_profession_manufactures_is_manufactured_and_its_ingredients_needed() -> None:
    # The smith's Espada needs Madeira, which the tailor manufactures from Couro
    smith = _setup({ESPADA: {"recipe": {MADEIRA: 1, FERRO: 1}}}, {}, {MADEIRA: {"price": 50}, FERRO: {"price": 1}})
    _write(get_game_recipes_path("tailor"), {MADEIRA: {"recipe": {COURO: 2}}})
    smith.resources.set_price(COURO, 3)
    tailor = Profession.load(SERVER, "tailor", smith.catalogue)
    tailor.resources = smith.resources
    both = AllProfessions([smith, tailor])
    smith.everyone = tailor.everyone = both

    assert smith.ingredients([ESPADA]) == {MADEIRA, FERRO, COURO}
    valuation = smith.valuation(ESPADA)
    assert valuation.manufacturing_cost == 7 and valuation.manufactured_ingredients == ("Madeira",)

    smith.recursive = False
    assert smith.ingredients([ESPADA]) == {MADEIRA, FERRO}
    assert smith.valuation(ESPADA).manufacturing_cost == 51


def test_a_resource_price_serves_every_recipe_of_every_profession_on_the_server() -> None:
    smith = _setup({ESPADA: {"recipe": {FERRO: 2}}, MACHADO: {"recipe": {FERRO: 3}}})
    _write(get_game_recipes_path("tailor"), {ARCO: {"recipe": {FERRO: 1, MADEIRA: 1}}})
    smith.resources.set_price(FERRO, 10)  # once, from the smith
    smith.resources.set_price(MADEIRA, 1)

    tailor = Profession.load(SERVER, "tailor", smith.catalogue)
    both = AllProfessions([smith, tailor])

    assert (smith.valuation(ESPADA).manufacturing_cost, smith.valuation(MACHADO).manufacturing_cost) == (20, 30)
    assert tailor.valuation(ARCO).manufacturing_cost == 11
    assert [both.valuation(item).manufacturing_cost for item in (ESPADA, MACHADO, ARCO)] == [20, 30, 11]


def test_a_ranking_of_one_kind_lists_only_its_items_and_the_ingredients_bought_apart() -> None:
    data = _setup(
        {ESPADA: {"recipe": {FERRO: 1}}, MADEIRA: {"recipe": {COURO: 2}}},
        resources={FERRO: {"price": 3}, COURO: {"price": 1}},
        catalogue={MADEIRA: {"name": "Tábua", "market": "resources", "level": 5}},
    )
    profit = sort_named("profit")

    equipment = data.ranking(profit, every_recipe=True, kind="equipment", bought=[FERRO, COURO])
    resources = data.ranking(profit, every_recipe=True, kind="resources", bought=[FERRO, COURO, MADEIRA])

    assert [row.name for row in equipment.incomplete] == ["Espada"]
    assert [row.name for row in resources.incomplete] == ["Tábua"]
    # Tábua is ranked: not listed again as bought
    assert [(row.name, row.price) for row in resources.bought] == [("Couro", 1), ("Ferro", 3)]
    assert data.kinds() == {"equipment", "resources"}
    assert data.recipes_in_levels(1, 200, kind="resources") == ([MADEIRA], 0)


def test_the_ingredients_bought_follow_the_level_and_price_sorts() -> None:
    data = _setup(
        {},
        resources={FERRO: {"price": 3}, MADEIRA: {"price": 8}},
        catalogue={COURO: {"name": "Couro", "market": "resources", "level": 9}},
    )
    bought = [FERRO, MADEIRA, COURO]

    def names(sort: str, turned: bool = False, levels: tuple[int, int] | None = None) -> list[str]:
        return [row.name for row in data.bought_rows(bought, sort_named(sort), levels=levels, turned=turned)]

    assert names("profit") == ["Couro", "Ferro", "Madeira"]  # a sort they have no value for: from A
    assert names("profit", turned=True) == ["Couro", "Ferro", "Madeira"]
    assert names("item", turned=True) == ["Madeira", "Ferro", "Couro"]  # by name, turned: from Z
    assert names("level") == ["Couro", "Ferro", "Madeira"]  # the highest level first, one level from A
    assert names("price") == ["Madeira", "Ferro", "Couro"]  # the dearest first, unknown last
    assert names("price", turned=True) == ["Ferro", "Madeira", "Couro"]
    assert names("profit", levels=(5, 10)) == ["Couro"]
    assert names("profit", levels=(9, 10)) == ["Couro"]  # both limits are in the range
    assert names("profit", levels=(5, 9)) == ["Couro"]


def test_a_cost_is_as_old_as_the_oldest_price_it_uses() -> None:
    old, recent = "2026-03-01T10:00:00", "2026-03-09T10:00:00"
    data = _setup(
        {ESPADA: {"recipe": {MACHADO: 1}}, MACHADO: {"recipe": {FERRO: 2}}},
        {},
        {MACHADO: {"price": 500, "time_updated": old}, FERRO: {"price": 100, "time_updated": recent}},
    )

    # Manufacturing the axe is cheaper than buying it: its own, older price is not used
    assert data.oldest_price(ESPADA) == OldestPrice("Ferro", datetime.fromisoformat(recent))
    data.recursive = False  # bought
    assert data.oldest_price(ESPADA) == OldestPrice("Machado", datetime.fromisoformat(old))


def test_a_price_of_unknown_time_counts_as_the_oldest() -> None:
    recipe = {"recipe": {FERRO: 1, MACHADO: 1}}
    time = "2026-03-01T10:00:00+02:00"
    data = _setup({ESPADA: recipe}, {}, {FERRO: {"price": 1, "time_updated": time}, MACHADO: {"price": 1}})
    assert data.oldest_price(ESPADA) == OldestPrice("Machado", None)


def test_an_unknown_cost_has_no_oldest_price() -> None:
    assert _setup({ESPADA: {"recipe": {FERRO: 1}}}, {}, {}).row(ESPADA).cost_oldest is None


def test_the_ingredients_bought_follow_the_age_of_their_price() -> None:
    prices = {
        FERRO: {"price": 1, "time_updated": "2026-03-09T10:00:00"},
        MADEIRA: {"price": 1, "time_updated": "2026-03-01T10:00:00"},
    }
    data = _setup({}, {}, prices)
    sort, items = sort_named("price_age"), [FERRO, MADEIRA, COURO]

    assert [row.item for row in data.bought_rows(items, sort)] == [MADEIRA, FERRO, COURO]  # the oldest first
    assert [row.item for row in data.bought_rows(items, sort, turned=True)] == [FERRO, MADEIRA, COURO]
