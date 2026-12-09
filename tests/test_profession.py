"""One profession's prices and recipes, loaded together and valued at current prices."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.models.path_utils import get_profession_path, get_recipes_path, get_resources_path
from app.models.profession import Profession
from app.models.ranking import Entry

SERVER = "dakal"


def _write(path: Path, data: dict[str, Any]) -> None:
    """Write a JSON data file, creating its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _setup(
    recipes: dict[str, Any], items: dict[str, Any] | None = None, resources: dict[str, Any] | None = None
) -> Profession:
    """Write ferreiro's three files on the test server, and load them."""
    _write(get_recipes_path("ferreiro"), recipes)
    _write(get_profession_path(SERVER, "ferreiro"), items or {})
    _write(get_resources_path(SERVER), resources or {})
    return Profession.load(SERVER, "ferreiro")


def test_load_reads_the_three_files_of_the_profession_and_server() -> None:
    data = _setup(
        {"Espada": {"recipe": {"Ferro": 2}, "level": 10}},
        {"Espada": {"sell_price": 1000}},
        {"Ferro": {"price": 100}},
    )

    assert data.name == "ferreiro"
    assert data.items.price("Espada") == 1000
    assert data.resources.price("Ferro") == 100
    assert data.has_recipe("Espada")
    assert not data.has_recipe("Machado")


def test_valuation_uses_current_prices() -> None:
    data = _setup({"Espada": {"recipe": {"Ferro": 2}, "level": 10}}, {"Espada": {"sell_price": 1000}})
    assert data.valuation("Espada").craft_cost is None  # Ferro has no price yet

    data.resources.set_price("Ferro", 100)

    assert data.valuation("Espada").craft_cost == 200


def test_an_item_without_recipe_is_valued_as_incomplete() -> None:
    data = _setup({}, {"Espada": {"sell_price": 1000}})

    valuation = data.valuation("Espada")

    assert valuation.recipe_unknown
    assert valuation.profit is None
    assert data.level("Espada") is None


def test_recipes_in_levels_keeps_recipe_order_and_counts_unknown_levels() -> None:
    data = _setup(
        {
            "Machado": {"recipe": {"Ferro": 1}, "level": 20},
            "Espada": {"recipe": {"Ferro": 1}, "level": 10},
            "Faca": {"recipe": {"Ferro": 1}},  # typed by the user: no level
            "Arco": {"recipe": {"Ferro": 1}, "level": None},  # older files store null
            "Martelo": {"recipe": {"Ferro": 1}, "level": 50},
        }
    )

    assert data.recipes_in_levels(10, 20) == (["Machado", "Espada"], 2)
    assert data.recipes_in_levels(60, 70) == ([], 2)


def test_add_recipe_is_saved_at_once() -> None:
    data = _setup({})

    data.add_recipe("Espada", {"recipe": {"Ferro": 2}})

    assert data.has_recipe("Espada")
    saved = json.loads(get_recipes_path("ferreiro").read_text(encoding="utf-8"))
    assert saved == {"Espada": {"recipe": {"Ferro": 2}}}


def test_ingredients_of_several_items_are_merged() -> None:
    data = _setup(
        {
            "Espada": {"recipe": {"Ferro": 2, "Madeira": 1}, "level": 10},
            "Machado": {"recipe": {"Ferro": 3, "Couro": 1}, "level": 20},
        }
    )

    assert data.ingredients(["Espada", "Machado"]) == {"Ferro", "Madeira", "Couro"}


def test_rows_give_name_level_and_valuation_in_order() -> None:
    data = _setup(
        {"Espada": {"recipe": {"Ferro": 2}, "level": 10}, "Faca": {"recipe": {"Ferro": 1}}},
        {"Espada": {"sell_price": 1000}},
        {"Ferro": {"price": 100}},
    )

    rows = data.rows(["Faca", "Espada"])

    assert [(name, level) for name, level, _ in rows] == [("Faca", None), ("Espada", 10)]
    assert rows[1][2] == data.valuation("Espada")


def test_ranking_entries_list_stored_items_and_set_apart_unknown_levels() -> None:
    data = _setup(
        {
            "Espada": {"recipe": {"Ferro": 2}, "level": 10},
            "Faca": {"recipe": {"Ferro": 1}},
            "Machado": {"recipe": {"Ferro": 3}, "level": 20},  # no price record: not listed
        },
        {"Espada": {"sell_price": 1000}, "Faca": {"sell_price": 300}},
        {"Ferro": {"price": 100}},
    )

    entries, unknown_level = data.ranking_entries()

    assert entries == [Entry("Espada", 10, data.valuation("Espada"))]
    assert unknown_level == [("Faca", None, data.valuation("Faca"))]
