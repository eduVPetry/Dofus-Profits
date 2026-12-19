"""The game's catalogue by item id (``data/game/items.<language>.json``): each item's name, market, level, type, set and picture.

An item is known by its id; its name is only what the player sees, types and searches in the
game's market. Names are not unique: two items of one market may share a name, and the market's
search cannot tell them apart. Their prices are typed rather than read, and they are shown with
their level (with their id too, when the level is shared as well), so the player can tell them apart.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from functools import cached_property
from pathlib import Path

from .dofus_types import DEFAULT_KIND, MARKET_KINDS, MARKETS, GameItem, ItemId
from .i18n import _
from .io_utils import load_game_items
from .names import name_order, normalize_name
from .path_utils import get_game_items_path

# Where an item comes in a list the player reads (``GameItems.order``)
type ItemOrder = tuple[tuple[str, str], int, ItemId]

# The last catalogue read from each file, with the file's bytes it was read from. The window reads
# the catalogue again each time the server or the profession changes, and checking its 11,000 items
# took about 15 ms; comparing the bytes takes well under one. The bytes, not the file's time, say
# whether it changed: a file written twice within the same few milliseconds keeps its time.
_loaded: dict[Path, tuple[bytes, GameItems]] = {}


def _read_bytes(path: Path) -> bytes | None:
    """The file's bytes; None when it cannot be read (the loader says why, or finds no file)."""
    try:
        return path.read_bytes()
    except OSError:
        return None


class GameItems:
    """The catalogue: what the game says about each item id."""

    def __init__(self, items: Mapping[ItemId, GameItem]) -> None:
        self._items = dict(items)

    @classmethod
    def load(cls, language: str) -> GameItems:
        """The downloaded catalogue in the game's ``language``; empty before the first download. The
        file is read every time, but checked again only when it changed (``_loaded``)."""
        path = get_game_items_path(language)
        raw = _read_bytes(path)
        known = _loaded.get(path)
        if raw is not None and known is not None and known[0] == raw:
            return known[1]
        catalogue = cls(load_game_items(path))  # raises on a damaged file, saying why: nothing is kept
        if raw is not None and _read_bytes(path) == raw:  # not replaced meanwhile: these bytes were checked
            _loaded[path] = raw, catalogue
        return catalogue

    def __contains__(self, item_id: object) -> bool:
        return item_id in self._items

    def __iter__(self) -> Iterator[ItemId]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def name(self, item_id: ItemId) -> str:
        """The item's name in the game. A price may outlive its item in the catalogue (removed from
        the game): such an id is named by its number, so its price can still be seen."""
        item = self._items.get(item_id)
        return item["name"] if item is not None else _("Item {id} (not in the catalogue)").format(id=item_id)

    def market(self, item_id: ItemId) -> str | None:
        """The market that sells the item; None for an id the catalogue does not have."""
        item = self._items.get(item_id)
        return None if item is None else item["market"]

    def kind(self, item_id: ItemId) -> str:
        """The kind of item it is, as the window's tabs list them (``KIND_MARKETS``): by its market;
        equipment for an id the catalogue does not have."""
        market = self.market(item_id)
        return DEFAULT_KIND if market is None else MARKET_KINDS.get(market, DEFAULT_KIND)

    def level(self, item_id: ItemId) -> int | None:
        """The item's level; None when the API gives none, or the catalogue does not have the id."""
        item = self._items.get(item_id)
        return None if item is None else item.get("level")

    def type(self, item_id: ItemId) -> str | None:
        """The item's type in the game ("Sword", "Potion"…); None when unknown."""
        item = self._items.get(item_id)
        return None if item is None else item.get("type")

    def set_name(self, item_id: ItemId) -> str | None:
        """The name of the set the item belongs to ("Gobball Set"); None when it is in none, or unknown."""
        item = self._items.get(item_id)
        return None if item is None else item.get("set")

    def single(self, item_id: ItemId) -> bool:
        """Whether the item is sold one by one in a market of lots, as pets and mounts are."""
        item = self._items.get(item_id)
        return item is not None and item.get("single", False)

    def icon(self, item_id: ItemId) -> int | None:
        """The id of the item's picture in the API; None when unknown (a catalogue downloaded before
        the pictures were kept has none, until the recipes are updated)."""
        item = self._items.get(item_id)
        return None if item is None else item.get("icon")

    def label(self, item_id: ItemId) -> str:
        """The item as the player sees it: its name, followed by its level when another item of the
        same market has that name too, and by its id as well when their levels are the same."""
        group = self._groups.get((self.market(item_id) or "", self.name(item_id)), [])
        if len(group) < 2:
            return self.name(item_id)
        level = self.level(item_id)
        detail = _("unknown level") if level is None else _("level {level}").format(level=level)
        if any(other != item_id and self.level(other) == level for other in group):
            detail += f", id {item_id}"
        return f"{self.name(item_id)} ({detail})"

    def order(self, item_id: ItemId) -> ItemOrder:
        """Where the item comes in a list the player reads: by name, case and accents aside
        (``name_order``); items of the same name by level, an unknown level first; then by id."""
        return name_order(self.name(item_id)), self.level(item_id) or 0, item_id

    def by_level(self, ids: Iterable[ItemId], *, reverse: bool = False) -> list[ItemId]:
        """``ids`` from the highest level, as the window's Level header sorts first; ``reverse``
        (the header clicked again): from the lowest. Items of one level keep the order given, and
        those of unknown level come last either way, as unknown prices do."""
        listed = list(ids)
        known = [item_id for item_id in listed if self.level(item_id) is not None]
        unknown = [item_id for item_id in listed if self.level(item_id) is None]
        # sorted() is stable, also with reverse=True: items of one level keep the order given
        return sorted(known, key=lambda item_id: self.level(item_id) or 0, reverse=not reverse) + unknown

    def ids_named(self, name: str, market: str | None = None) -> list[ItemId]:
        """Every item with exactly this name, in ``market`` when given, in id order."""
        return sorted(
            item_id
            for item_id, item in self._items.items()
            if item["name"] == name and (market is None or item["market"] == market)
        )

    def matching(self, typed: str) -> list[ItemId]:
        """The items a name typed by the player may mean, in id order: those with exactly that name,
        or else those whose name differs from it only in case, accents and punctuation."""
        return self.ids_named(typed) or sorted(self._by_plain_name.get(normalize_name(typed), ()))

    def shared_in_market(self) -> set[ItemId]:
        """The items whose name another item of the same market also has: the market's search
        cannot tell them apart."""
        return {item_id for ids in self._groups.values() if len(ids) > 1 for item_id in ids}

    def by_market(self, ids: Iterable[ItemId]) -> dict[str, list[ItemId]]:
        """``ids`` by the market that sells each, in the order the markets are read, each market's
        ids in id order. An id the catalogue does not have is in none: it cannot be searched for."""
        grouped: dict[str, list[ItemId]] = {market: [] for market in MARKETS}
        for item_id in sorted(set(ids)):
            market = self.market(item_id)
            if market is not None:
                grouped[market].append(item_id)
        return {market: in_market for market, in_market in grouped.items() if in_market}

    @cached_property
    def _groups(self) -> dict[tuple[str, str], list[ItemId]]:
        """The ids of each (market, name), to find the names a market's search cannot tell apart."""
        groups: defaultdict[tuple[str, str], list[ItemId]] = defaultdict(list)
        for item_id, item in self._items.items():
            groups[item["market"], item["name"]].append(item_id)
        return dict(groups)

    @cached_property
    def _by_plain_name(self) -> dict[str, list[ItemId]]:
        """The ids of each name with case, accents and punctuation removed."""
        plain: defaultdict[str, list[ItemId]] = defaultdict(list)
        for item_id, item in self._items.items():
            plain[normalize_name(item["name"])].append(item_id)
        return dict(plain)
