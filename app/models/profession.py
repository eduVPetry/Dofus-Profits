"""One profession on one server: its item prices, its recipes and the server's resource prices.

The files are loaded once here, with the game's catalogue, and the questions both interfaces ask
of them (an item's level, its valuation, the items in a level range) are answered in one place.
Items are known by their id; the catalogue gives each its name and level. Derived values (craft
cost, profit, ROI) are always computed from current prices, never stored.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from .dofus_types import IdRecipe, IdRecipeEntry, ItemEntry, ItemId, ResourceEntry
from .game_items import GameItems
from .io_utils import load_game_recipes, save_by_id
from .path_utils import get_game_recipes_path, get_item_prices_path, get_resource_prices_path
from .price_book import PriceBook
from .pricing import Valuation, value_item
from .ranking import Entry, Sort, rank


class Row(NamedTuple):
    """What the renderer shows for one item."""

    item: ItemId
    name: str  # as the player sees it (``GameItems.label``)
    level: int | None
    valuation: Valuation
    set_name: str | None = None  # the set the item belongs to, found by the window's search too


@dataclass(frozen=True)
class Ranking:
    """A ranking's result, for the terminal and the window alike."""

    ranked: list[Row]  # best item last (app/models/ranking.py)
    incomplete: list[Row]  # lack a value the sort needs: listed apart, not ranked
    unknown_level: list[Row]  # no level filter or level-based sort can place them: listed apart


@dataclass
class Profession:
    """A profession's item prices, its recipes and the server's resource prices, loaded together
    with the catalogue that names them."""

    name: str
    items: PriceBook[ItemEntry]  # sell prices of this profession's items on the server
    recipes: dict[ItemId, IdRecipeEntry]
    resources: PriceBook[ResourceEntry]  # the server's resource prices, shared by every profession
    catalogue: GameItems
    recipes_path: Path

    @classmethod
    def load(cls, server: str, name: str, catalogue: GameItems) -> Profession:
        """Load the files of ``name`` on ``server``, with the game's ``catalogue``; a damaged file
        raises naming it."""
        recipes_path = get_game_recipes_path(name)
        return cls(
            name=name,
            items=PriceBook.items(get_item_prices_path(server, name)),
            recipes=load_game_recipes(recipes_path),
            resources=PriceBook.resources(get_resource_prices_path(server)),
            catalogue=catalogue,
            recipes_path=recipes_path,
        )

    def label(self, item: ItemId) -> str:
        """The item's name as the player sees it."""
        return self.catalogue.label(item)

    # ---- recipes
    def has_recipe(self, item: ItemId) -> bool:
        """True when the profession has a recipe for ``item``."""
        return item in self.recipes

    def recipe(self, item: ItemId) -> IdRecipe:
        """Ingredient -> quantity; empty when the recipe is unknown."""
        entry = self.recipes.get(item)
        return dict(entry["recipe"]) if entry is not None else {}

    def add_recipe(self, item: ItemId, entry: IdRecipeEntry) -> None:
        """Store a recipe typed by the user, saved at once so it is never lost. A later download from
        the API may replace it."""
        self.recipes[item] = entry
        save_by_id(self.recipes, self.recipes_path)

    def ingredients(self, items: Iterable[ItemId]) -> set[ItemId]:
        """The resources the recipes of ``items`` use. Every item must have a recipe."""
        return {resource for item in items for resource in self.recipes[item]["recipe"]}

    # ---- levels
    def level(self, item: ItemId) -> int | None:
        """The item's level in the catalogue, or None when unknown."""
        return self.catalogue.level(item)

    def recipes_in_levels(self, start: int, end: int) -> tuple[list[ItemId], int]:
        """Items with a recipe of level ``start``..``end``, the highest level first (by name within a
        level, ``GameItems.order``), and how many recipes have no known level (they cannot be placed
        in any range)."""
        found: list[ItemId] = []
        unknown = 0
        for item in self.recipes:
            level = self.level(item)
            if level is None:
                unknown += 1
            elif start <= level <= end:
                found.append(item)
        found.sort(key=lambda item: (-(self.level(item) or 0), self.catalogue.order(item)))
        return found, unknown

    # ---- values
    def valuation(self, item: ItemId) -> Valuation:
        """The item's craft cost, profit and ROI at current prices, or what is missing for them."""
        entry = self.recipes.get(item)
        recipe = entry["recipe"] if entry is not None else None
        return value_item(recipe, self.resources.price, self.items.price(item), name=self.label)

    def row(self, item: ItemId) -> Row:
        """The item, its name, level and valuation."""
        return Row(item, self.label(item), self.level(item), self.valuation(item), self.catalogue.set_name(item))

    def rows(self, items: Iterable[ItemId]) -> list[Row]:
        """A row for each item, in the order given."""
        return [self.row(item) for item in items]

    def ranking_entries(self, *, every_recipe: bool = False) -> tuple[list[Entry], list[Row]]:
        """Every item with a stored price record, split into rankable entries and those of unknown
        level, each alphabetically (``GameItems.order``). An unknown level cannot be placed by a level
        filter, the level sort or the XP sorts. ``every_recipe`` adds the items with a recipe and no
        record yet (the window's "every item"): without a sell price they are incomplete. An entry
        holds the item's name in the game, by which the ranking sorts; the rows show its label."""
        listed = set(self.items.ids())
        if every_recipe:
            listed |= set(self.recipes)
        entries: list[Entry] = []
        unknown_level: list[Row] = []
        for item in sorted(listed, key=self.catalogue.order):
            row = self.row(item)
            if row.level is None:
                unknown_level.append(row)
            else:
                entries.append(Entry(item, self.catalogue.name(item), row.level, row.valuation))
        return entries, unknown_level

    def ranking(
        self,
        sort: Sort,
        *,
        levels: tuple[int, int] | None = None,
        user_level: int | None = None,
        every_recipe: bool = False,
    ) -> Ranking:
        """Rank the stored items (``every_recipe``: and those with a recipe and no record yet).
        ``levels`` (first, last) filters the other sorts; the XP sorts take ``user_level`` instead
        and keep only the items within reach of it.

        Items of equal value keep the order they are given in. They are given from Z to A, so that,
        read from the best item (the last), they go from A to Z; the items left out of the ranking
        are listed from A to Z."""
        entries, unknown_level = self.ranking_entries(every_recipe=every_recipe)
        if levels is not None and not sort.uses_xp:
            first, last = levels
            entries = [e for e in entries if first <= e.level <= last]
        ranked, unrankable = rank(entries[::-1], sort, user_level)
        return Ranking(self._rows(ranked), self._rows(unrankable[::-1]), unknown_level)

    def _rows(self, entries: Iterable[Entry]) -> list[Row]:
        """A row for each ranked entry, the item shown by its label."""
        return [Row(e.item, self.label(e.item), e.level, e.valuation, self.catalogue.set_name(e.item)) for e in entries]
