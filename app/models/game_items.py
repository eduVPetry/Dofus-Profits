"""The game's catalogue by item id (``data/game/items.json``): each item's name, market and level.

An item is known by its id; its name is only what the player sees, types and searches in the
game's market. Names are not unique: two items of one market may share a name, and the market's
search cannot tell them apart, so their prices are typed rather than read.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping

from .dofus_types import GameItem, ItemId
from .io_utils import load_game_items
from .path_utils import get_game_items_path


class GameItems:
    """The catalogue: what the game says about each item id."""

    def __init__(self, items: Mapping[ItemId, GameItem]) -> None:
        self._items = dict(items)

    @classmethod
    def load(cls) -> GameItems:
        """The downloaded catalogue; empty before the first download."""
        return cls(load_game_items(get_game_items_path()))

    def __contains__(self, item_id: object) -> bool:
        return item_id in self._items

    def __iter__(self) -> Iterator[ItemId]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def name(self, item_id: ItemId) -> str:
        """The item's name in the game."""
        return self._items[item_id]["name"]

    def market(self, item_id: ItemId) -> str:
        """The market that sells the item."""
        return self._items[item_id]["market"]

    def level(self, item_id: ItemId) -> int | None:
        """The item's level; None when the API gives none."""
        return self._items[item_id].get("level")

    def ids_named(self, name: str, market: str | None = None) -> list[ItemId]:
        """Every item with exactly this name, in ``market`` when given, in id order."""
        return sorted(
            item_id
            for item_id, item in self._items.items()
            if item["name"] == name and (market is None or item["market"] == market)
        )

    def shared_in_market(self) -> set[ItemId]:
        """The items whose name another item of the same market also has: the market's search
        cannot tell them apart."""
        by_name: defaultdict[tuple[str, str], list[ItemId]] = defaultdict(list)
        for item_id, item in self._items.items():
            by_name[item["market"], item["name"]].append(item_id)
        return {item_id for ids in by_name.values() if len(ids) > 1 for item_id in ids}
