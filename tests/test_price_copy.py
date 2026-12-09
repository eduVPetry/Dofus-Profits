"""The copy of a server's prices from the files keyed by name to new ones keyed by the game's item
id: each name copied to the one item it means, the rest listed, and the old files never changed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.models import price_copy
from app.models.dofus_types import GameItem, IdRecipeEntry, ItemId
from app.models.game_items import GameItems
from app.models.io_utils import (
    CorruptDataFileError,
    DataFileWriteError,
    load_item_prices,
    load_resource_prices,
    save_by_id,
    save_data,
)
from app.models.path_utils import (
    get_game_items_path,
    get_game_recipes_path,
    get_item_prices_path,
    get_prices_dir,
    get_profession_path,
    get_resource_prices_path,
    get_resources_path,
    get_servers_dir,
)
from app.models.price_copy import CopyError, LeftOut, copy_server, match_prices, servers_to_copy

SERVER = "draco"
T1, T2 = "2026-12-01T10:00:00", "2026-12-02T11:00:00"

CATALOGUE: dict[ItemId, GameItem] = {
    10: {"name": "Espada", "market": "equipamentos", "level": 10},
    11: {"name": "Machado", "market": "equipamentos", "level": 20},
    12: {"name": "Machado", "market": "equipamentos", "level": 120},  # the same name, both crafted by ferreiro
    20: {"name": "Astuto", "market": "equipamentos", "level": 59},  # a wand (escultor)
    21: {"name": "Astuto", "market": "equipamentos", "level": 100},  # a trophy (fabricante)
    30: {"name": "Anel", "market": "equipamentos", "level": 5},  # crafted by no profession in the files
    100: {"name": "Ferro", "market": "recursos"},
    101: {"name": "Cobre", "market": "recursos"},
    102: {"name": "Sortudo", "market": "recursos"},  # an ingredient
    103: {"name": "Sortudo", "market": "consumíveis"},  # the same name, used by no recipe
    104: {"name": "Pó", "market": "recursos"},
    105: {"name": "Pó", "market": "consumíveis"},  # the same name, both ingredients
    106: {"name": "Lã", "market": "recursos"},  # in the catalogue, used by no recipe
}

RECIPES: dict[str, dict[ItemId, IdRecipeEntry]] = {
    "ferreiro": {10: {"recipe": {100: 3}}, 11: {"recipe": {100: 1, 102: 1}}, 12: {"recipe": {101: 5}}},
    "escultor": {20: {"recipe": {104: 2}}},
    "fabricante": {21: {"recipe": {105: 1}}},
}


def _write_game() -> None:
    """The catalogue and recipes by id, as a download writes them."""
    save_by_id(CATALOGUE, get_game_items_path())
    for profession, recipes in RECIPES.items():
        save_by_id(recipes, get_game_recipes_path(profession))


def _write_old(items: dict[str, dict[str, Any]], resources: dict[str, Any]) -> dict[Path, bytes]:
    """The server's old files, keyed by name; returns their bytes, to compare after the copy."""
    for profession, prices in items.items():
        save_data(prices, get_profession_path(SERVER, profession))
    save_data(resources, get_resources_path(SERVER))
    return _old_bytes()


def _old_bytes() -> dict[Path, bytes]:
    """Every file under the old prices folder, with its bytes."""
    return {p: p.read_bytes() for p in sorted(get_servers_dir().rglob("*")) if p.is_file()}


def test_every_price_is_copied_with_its_time_and_suspicious_mark() -> None:
    _write_game()
    before = _write_old(
        {
            "ferreiro": {
                "Espada": {"sell_price": 1500, "time_updated": T1, "craft_cost": 30, "profit": 1440, "roi": 48.0},
                "Anel": {},  # kept listed with no price yet
            },
        },
        {
            "Ferro": {"price": 10, "time_updated": T1},
            "Cobre": {"price": 7, "time_updated": T2, "suspicious_reading": T2},
        },
    )

    left_out = copy_server(SERVER, GameItems.load())

    assert left_out == []
    # The fields older versions stored but nothing reads are not copied
    assert load_item_prices(get_item_prices_path(SERVER, "ferreiro")) == {
        10: {"sell_price": 1500, "time_updated": T1},
        30: {},
    }
    assert load_resource_prices(get_resource_prices_path(SERVER)) == {
        100: {"price": 10, "time_updated": T1},
        101: {"price": 7, "time_updated": T2, "suspicious_reading": T2},
    }
    assert _old_bytes() == before  # the old files byte for byte as they were


def test_an_items_name_means_the_item_its_profession_crafts() -> None:
    _write_game()
    _write_old(
        {
            "escultor": {"Astuto": {"sell_price": 900, "time_updated": T1}},
            "fabricante": {"Astuto": {"sell_price": 5000, "time_updated": T1}},
            "ferreiro": {"Machado": {"sell_price": 70, "time_updated": T1}, "Inexistente": {"sell_price": 1}},
        },
        {},
    )

    left_out = copy_server(SERVER, GameItems.load())

    assert load_item_prices(get_item_prices_path(SERVER, "escultor")) == {20: {"sell_price": 900, "time_updated": T1}}
    assert load_item_prices(get_item_prices_path(SERVER, "fabricante")) == {
        21: {"sell_price": 5000, "time_updated": T1}
    }
    # Two Machados crafted by ferreiro: which one was priced cannot be told
    assert load_item_prices(get_item_prices_path(SERVER, "ferreiro")) == {}
    assert left_out == [LeftOut("ferreiro.json", "Machado", 2), LeftOut("ferreiro.json", "Inexistente", 0)]


def test_a_resources_name_means_the_ingredient_of_that_name() -> None:
    _write_game()
    _write_old(
        {},
        {
            "Sortudo": {"price": 300, "time_updated": T1},  # only the resources one is an ingredient
            "Pó": {"price": 5, "time_updated": T1},  # both are ingredients
            "Lã": {"price": 2, "time_updated": T1},  # no recipe uses it, but it is the only Lã
            "Desconhecido": {"price": 1, "time_updated": T1},
        },
    )

    left_out = copy_server(SERVER, GameItems.load())

    assert load_resource_prices(get_resource_prices_path(SERVER)) == {
        102: {"price": 300, "time_updated": T1},
        106: {"price": 2, "time_updated": T1},
    }
    assert left_out == [LeftOut("recursos.json", "Pó", 2), LeftOut("recursos.json", "Desconhecido", 0)]


def test_the_names_are_matched_by_the_recipes_given_not_those_on_disk() -> None:
    # Nothing downloaded: only the recipes passed in say which items are crafted or ingredients
    copy = match_prices(
        {"ferreiro": {"Espada": {"sell_price": 1500}}, "alfaiate": {"Anel": {"sell_price": 40}}},
        {"Sortudo": {"price": 300}},
        GameItems(CATALOGUE),
        RECIPES,
    )

    assert copy.items == {
        "ferreiro": {10: {"sell_price": 1500}},
        "alfaiate": {30: {"sell_price": 40}},  # no recipes for alfaiate: the only Anel in the catalogue
    }
    assert copy.resources == {102: {"price": 300}}  # the Sortudo a recipe given uses
    assert copy.left_out == []


def test_the_servers_still_to_copy() -> None:
    assert servers_to_copy() == []  # no prices at all

    _write_game()
    _write_old({"ferreiro": {"Espada": {"sell_price": 1}}}, {})
    (get_servers_dir() / "vazio").mkdir()  # a folder without prices: nothing to copy
    save_data({}, get_resources_path("tylezia"))
    assert servers_to_copy() == ["draco", "tylezia"]

    copy_server(SERVER, GameItems.load())

    assert servers_to_copy() == ["tylezia"]


def test_nothing_is_copied_before_the_catalogue_by_id_is_downloaded() -> None:
    _write_old({"ferreiro": {"Espada": {"sell_price": 1}}}, {})

    with pytest.raises(CopyError, match="ainda não foi baixado"):
        copy_server(SERVER, GameItems.load())

    assert not get_prices_dir().exists()


def test_a_server_already_copied_is_never_copied_over() -> None:
    _write_game()
    _write_old({"ferreiro": {"Espada": {"sell_price": 1}}}, {})
    copy_server(SERVER, GameItems.load())
    save_by_id({10: {"sell_price": 2}}, get_item_prices_path(SERVER, "ferreiro"))  # a price set since

    with pytest.raises(CopyError, match="já foram copiados"):
        copy_server(SERVER, GameItems.load())

    assert load_item_prices(get_item_prices_path(SERVER, "ferreiro")) == {10: {"sell_price": 2}}


def test_a_damaged_old_file_stops_the_copy_before_anything_is_written() -> None:
    _write_game()
    _write_old({"ferreiro": {"Espada": {"sell_price": 1}}}, {})
    get_profession_path(SERVER, "alfaiate").write_text("{not json", encoding="utf-8")

    with pytest.raises(CorruptDataFileError):
        copy_server(SERVER, GameItems.load())

    assert not get_prices_dir().exists()


def test_a_copy_stopped_halfway_leaves_no_server_half_copied(monkeypatch: pytest.MonkeyPatch) -> None:
    _write_game()
    before = _write_old({"ferreiro": {"Espada": {"sell_price": 1}}}, {"Ferro": {"price": 10}})
    real_save = save_by_id
    saved: list[Path] = []

    def disk_full_on_the_second_file(data: Any, filename: Path) -> None:
        if saved:
            raise DataFileWriteError(filename, "disco cheio")
        saved.append(filename)
        real_save(data, filename)

    monkeypatch.setattr(price_copy, "save_by_id", disk_full_on_the_second_file)
    with pytest.raises(DataFileWriteError):
        copy_server(SERVER, GameItems.load())

    assert not (get_prices_dir() / SERVER).exists() and servers_to_copy() == [SERVER]  # asked again next time
    assert _old_bytes() == before

    monkeypatch.setattr(price_copy, "save_by_id", real_save)
    assert copy_server(SERVER, GameItems.load()) == []  # the half-written work folder is started again

    assert load_resource_prices(get_resource_prices_path(SERVER)) == {100: {"price": 10}}
    assert [p.name for p in get_prices_dir().iterdir()] == [SERVER]
