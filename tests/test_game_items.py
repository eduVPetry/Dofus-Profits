"""The game's catalogue by item id: names, markets and levels, and the names a market's search
cannot tell apart."""

from __future__ import annotations

from app.models.dofus_types import GameItem, ItemId
from app.models.game_items import GameItems
from app.models.io_utils import save_by_id
from app.models.path_utils import get_game_items_path

CATALOGUE: dict[ItemId, GameItem] = {
    44: {"name": "Espada", "market": "equipamentos", "level": 7, "type": "Espada"},
    45: {"name": "Astuto", "market": "equipamentos", "level": 59, "type": "Varinha"},
    46: {"name": "Astuto", "market": "equipamentos", "level": 100, "type": "Troféu"},
    303: {"name": "Ferro", "market": "recursos"},
    # The same name in two markets: each market's search finds only its own
    500: {"name": "Sortudo", "market": "equipamentos", "level": 20},
    501: {"name": "Sortudo", "market": "consumíveis", "level": 20},
}


def test_what_the_catalogue_says_about_an_item() -> None:
    items = GameItems(CATALOGUE)

    assert (items.name(44), items.market(44), items.level(44)) == ("Espada", "equipamentos", 7)
    assert items.level(303) is None  # the API gave none
    assert 44 in items and 999 not in items and len(items) == 6 and set(items) == set(CATALOGUE)


def test_items_found_by_their_exact_name() -> None:
    items = GameItems(CATALOGUE)

    assert items.ids_named("Astuto") == [45, 46]
    assert items.ids_named("Sortudo") == [500, 501]
    assert items.ids_named("Sortudo", "consumíveis") == [501]
    assert items.ids_named("astuto") == [] and items.ids_named("Ferro", "equipamentos") == []


def test_names_shared_in_one_market_are_found() -> None:
    assert GameItems(CATALOGUE).shared_in_market() == {45, 46}


def test_the_catalogue_is_loaded_from_the_downloaded_file() -> None:
    assert len(GameItems.load()) == 0  # before the first download

    save_by_id(CATALOGUE, get_game_items_path())

    assert GameItems.load().ids_named("Astuto") == [45, 46]
