"""One profession on one server: its item prices, its recipes and the server's resource prices.

The three files are loaded once here, and the questions both interfaces ask of them
(an item's level, its valuation, the items in a level range) are answered in one place.
Derived values (craft cost, profit, ROI) are always computed from current prices, never stored.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .dofus_types import ItemEntry, Recipe, RecipeEntry, ResourceEntry
from .io_utils import load_recipes, save_data
from .path_utils import get_profession_path, get_recipes_path, get_resources_path
from .price_book import PriceBook
from .pricing import Valuation, value_item
from .ranking import Entry, Sort, rank

# (name, level, valuation): what the renderer shows for one item
Row = tuple[str, int | None, Valuation]


@dataclass(frozen=True)
class Ranking:
    """A ranking's result, for the terminal and the window alike."""

    ranked: list[Row]  # best item last (app/models/ranking.py)
    incomplete: list[Row]  # lack a value the sort needs: listed apart, not ranked
    unknown_level: list[Row]  # no level filter or level-based sort can place them: listed apart


@dataclass
class Profession:
    """A profession's item prices, its recipes and the server's resource prices, loaded together."""

    name: str
    items: PriceBook[ItemEntry]  # sell prices of this profession's items on the server
    recipes: dict[str, RecipeEntry]
    resources: PriceBook[ResourceEntry]  # the server's resource prices, shared by every profession
    recipes_path: Path

    @classmethod
    def load(cls, server: str, name: str) -> Profession:
        """Load the three files of ``name`` on ``server``; a damaged file raises naming it."""
        recipes_path = get_recipes_path(name)
        return cls(
            name=name,
            items=PriceBook.items(get_profession_path(server, name)),
            recipes=load_recipes(recipes_path),
            resources=PriceBook.resources(get_resources_path(server)),
            recipes_path=recipes_path,
        )

    # ---- recipes
    def has_recipe(self, item: str) -> bool:
        """True when the profession has a recipe for ``item``."""
        return item in self.recipes

    def recipe(self, item: str) -> Recipe:
        """Ingredient -> quantity; empty when the recipe is unknown."""
        entry = self.recipes.get(item)
        return dict(entry["recipe"]) if isinstance(entry, dict) else {}

    def add_recipe(self, item: str, entry: RecipeEntry) -> None:
        """Store a recipe typed by the user, saved at once so it is never lost. A later download from
        the API may replace it."""
        self.recipes[item] = entry
        save_data(self.recipes, self.recipes_path)

    def ingredients(self, items: Iterable[str]) -> set[str]:
        """The resources the recipes of ``items`` use. Every item must have a recipe."""
        return {resource for item in items for resource in self.recipes[item]["recipe"]}

    # ---- levels
    def level(self, item: str) -> int | None:
        """The recipe's level, or None when unknown (no recipe, or a recipe typed by the user)."""
        entry = self.recipes.get(item)
        return entry.get("level") if isinstance(entry, dict) else None

    def recipes_in_levels(self, start: int, end: int) -> tuple[list[str], int]:
        """Items with a recipe of level ``start``..``end``, in recipe order, and how many recipes
        have no known level (they cannot be placed in any range)."""
        names: list[str] = []
        unknown = 0
        for item in self.recipes:
            level = self.level(item)
            if level is None:
                unknown += 1
            elif start <= level <= end:
                names.append(item)
        return names, unknown

    # ---- values
    def valuation(self, item: str) -> Valuation:
        """The item's craft cost, profit and ROI at current prices, or what is missing for them."""
        entry = self.recipes.get(item)
        recipe = entry.get("recipe") if isinstance(entry, dict) else None
        return value_item(recipe, self.resources.price, self.items.price(item))

    def rows(self, items: Iterable[str]) -> list[Row]:
        """``(name, level, valuation)`` for each item, in the order given."""
        return [(item, self.level(item), self.valuation(item)) for item in items]

    def ranking_entries(self, *, every_recipe: bool = False) -> tuple[list[Entry], list[Row]]:
        """Every item with a stored price record, split into rankable entries and those of unknown level.
        An unknown level cannot be placed by a level filter, the level sort or the XP sorts.
        ``every_recipe`` adds the items with a recipe and no record yet (the window's "every item"):
        without a sell price they are incomplete."""
        names = self.items.names()
        if every_recipe:
            listed = set(names)
            names += [item for item in self.recipes if item not in listed]
        entries: list[Entry] = []
        unknown_level: list[Row] = []
        for item in names:
            level = self.level(item)
            valuation = self.valuation(item)
            if level is None:
                unknown_level.append((item, None, valuation))
            else:
                entries.append(Entry(item, level, valuation))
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
        and keep only the items within reach of it."""
        entries, unknown_level = self.ranking_entries(every_recipe=every_recipe)
        if levels is not None and not sort.uses_xp:
            first, last = levels
            entries = [e for e in entries if first <= e.level <= last]
        ranked, unrankable = rank(entries, sort, user_level)
        return Ranking(_rows(ranked), _rows(unrankable), unknown_level)


def _rows(entries: Iterable[Entry]) -> list[Row]:
    """``(name, level, valuation)`` for each ranked entry."""
    return [(e.name, e.level, e.valuation) for e in entries]
