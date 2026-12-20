"""The game's catalogue by item id: names, markets and levels, and the names a market's search
cannot tell apart."""

from __future__ import annotations

import os

import pytest

from app.models.dofus_types import GameItem, ItemId
from app.models.game_items import GameItems
from app.models.io_utils import DataFileError, save_by_id
from app.models.path_utils import get_game_items_path

CATALOGUE: dict[ItemId, GameItem] = {
    44: {"name": "Espada", "market": "equipment", "level": 7, "type": "Espada"},
    45: {"name": "Astuto", "market": "equipment", "level": 59, "type": "Varinha", "set": "Conjunto do Papatudo"},
    46: {"name": "Astuto", "market": "equipment", "level": 100, "type": "Troféu"},
    303: {"name": "Ferro", "market": "resources"},
    # The same name in two markets: each market's search finds only its own
    500: {"name": "Sortudo", "market": "equipment", "level": 20},
    501: {"name": "Sortudo", "market": "consumables", "level": 20},
}


def test_what_the_catalogue_says_about_an_item() -> None:
    items = GameItems(CATALOGUE)

    assert (items.name(44), items.market(44), items.level(44)) == ("Espada", "equipment", 7)
    assert items.level(303) is None  # the API gave none
    assert items.set_name(45) == "Conjunto do Papatudo" and items.set_name(44) is None and items.set_name(999) is None
    assert 44 in items and 999 not in items and len(items) == 6 and set(items) == set(CATALOGUE)


def test_items_found_by_their_exact_name() -> None:
    items = GameItems(CATALOGUE)

    assert items.ids_named("Astuto") == [45, 46]
    assert items.ids_named("Sortudo") == [500, 501]
    assert items.ids_named("Sortudo", "consumables") == [501]
    assert items.ids_named("astuto") == [] and items.ids_named("Ferro", "equipment") == []


def test_names_shared_in_one_market_are_found() -> None:
    assert GameItems(CATALOGUE).shared_in_market() == {45, 46}


def test_an_item_is_shown_with_its_level_when_its_market_has_another_of_its_name() -> None:
    items = GameItems(
        {
            **CATALOGUE,
            47: {"name": "Astuto", "market": "equipment", "level": 100, "type": "Troféu"},  # 46's twin
            48: {"name": "Astuto", "market": "equipment"},  # no level from the API
        }
    )

    assert [items.label(item) for item in (44, 45, 46, 47, 48)] == [
        "Espada",
        "Astuto (level 59)",
        "Astuto (level 100, id 46)",  # the same name and level: only the id tells them apart
        "Astuto (level 100, id 47)",
        "Astuto (unknown level)",
    ]
    assert items.label(500) == "Sortudo"  # the other Sortudo is in another market: its search is its own


def test_items_are_ordered_by_level_from_the_highest_and_the_unknown_last() -> None:
    items = GameItems(CATALOGUE)
    given = [303, 44, 500, 46, 999, 501, 45]  # 303 and 999 (not in the catalogue): no level

    # One level's items (500 and 501) keep the order given, either way
    assert items.by_level(given) == [46, 45, 500, 501, 44, 303, 999]
    assert items.by_level(given, reverse=True) == [44, 500, 501, 45, 46, 303, 999]  # unknown still last
    assert items.by_level([501, 500]) == [501, 500] and items.by_level([]) == []


def test_an_item_missing_from_the_catalogue_is_named_by_its_id() -> None:
    items = GameItems(CATALOGUE)

    assert items.name(999) == items.label(999) == "Item 999 (not in the catalogue)"
    assert (items.market(999), items.level(999), items.type(999)) == (None, None, None)
    assert items.type(45) == "Varinha"


def test_a_typed_name_means_its_exact_items_or_else_those_spelled_alike() -> None:
    items = GameItems(
        {**CATALOGUE, 600: {"name": "Pá", "market": "resources"}, 601: {"name": "Pa", "market": "resources"}}
    )

    assert items.matching("Pá") == [600]  # spelled as in the catalogue: that one only
    assert items.matching("pa") == [600, 601]  # case and accents aside, either
    assert items.matching("ASTUTO") == [45, 46]
    assert items.matching("Fero") == []


def test_items_are_grouped_by_market_in_the_order_the_markets_are_read() -> None:
    items = GameItems(CATALOGUE)

    assert items.by_market([501, 303, 46, 44, 999, 44]) == {
        "equipment": [44, 46],
        "resources": [303],
        "consumables": [501],
    }  # 999 is in no market: it cannot be searched for
    assert items.by_market([303]) == {"resources": [303]}


def test_the_catalogue_is_loaded_from_the_downloaded_file() -> None:
    assert len(GameItems.load("pt")) == 0  # before the first download

    save_by_id(CATALOGUE, get_game_items_path("pt"))

    assert GameItems.load("pt").ids_named("Astuto") == [45, 46]


def test_the_catalogue_is_checked_again_only_when_its_file_changed() -> None:
    path = get_game_items_path("pt")
    save_by_id(CATALOGUE, path)
    first = GameItems.load("pt")

    assert GameItems.load("pt") is first

    # The same size and the same time: only the bytes tell that it changed
    before = path.stat()
    path.write_text(path.read_text(encoding="utf-8").replace("Espada", "Escudo"), encoding="utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert path.stat().st_size == before.st_size

    assert GameItems.load("pt").name(44) == "Escudo"


def test_a_catalogue_damaged_after_it_was_read_is_refused() -> None:
    path = get_game_items_path("pt")
    save_by_id(CATALOGUE, path)
    GameItems.load("pt")

    path.write_text("{", encoding="utf-8")

    with pytest.raises(DataFileError):
        GameItems.load("pt")


def test_a_catalogue_removed_after_it_was_read_is_empty() -> None:
    path = get_game_items_path("pt")
    save_by_id(CATALOGUE, path)
    GameItems.load("pt")

    path.unlink()

    assert len(GameItems.load("pt")) == 0


def test_each_game_language_has_its_own_catalogue() -> None:
    save_by_id(CATALOGUE, get_game_items_path("pt"))
    save_by_id({44: {"name": "Sword", "market": "equipment", "level": 7}}, get_game_items_path("en"))

    assert (GameItems.load("pt").name(44), GameItems.load("en").name(44)) == ("Espada", "Sword")
