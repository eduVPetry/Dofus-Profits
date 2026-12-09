"""One profession on one server: its item prices, its recipes and the server's resource prices.

Options 1, 2 and 4 each loaded these three files and passed them around in loose
variables (Phase 10). They are loaded once here, and the questions every option
asks of them (an item's level, its valuation, the items in a level range) are
answered in one place. Derived values are always computed from current prices (BL-02).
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
    """Option 2's result, for the terminal and the window alike."""

    ranked: list[Row]  # best item last (app/models/ranking.py)
    incomplete: list[Row]  # lack a value the sort needs: not ranked (D-7)
    unknown_level: list[Row]  # no level filter or level-based sort can place them (D-9)


@dataclass
class Profession:
    name: str
    items: PriceBook[ItemEntry]  # sell prices of this profession's items on the server
    recipes: dict[str, RecipeEntry]
    resources: PriceBook[ResourceEntry]  # the server's resource prices, shared by every profession
    recipes_path: Path

    @classmethod
    def load(cls, server: str, name: str) -> Profession:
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
        return item in self.recipes

    def recipe(self, item: str) -> Recipe:
        """Ingredient -> quantity; empty when the recipe is unknown."""
        entry = self.recipes.get(item)
        return dict(entry["recipe"]) if isinstance(entry, dict) else {}

    def add_recipe(self, item: str, entry: RecipeEntry) -> None:
        """Store a recipe typed by the user, saved at once (BL-04). An API refresh may replace it (D-9)."""
        self.recipes[item] = entry
        save_data(self.recipes, self.recipes_path)

    def ingredients(self, items: Iterable[str]) -> set[str]:
        """The resources the recipes of ``items`` use. Every item must have a recipe."""
        return {resource for item in items for resource in self.recipes[item]["recipe"]}

    # ---- levels
    def level(self, item: str) -> int | None:
        entry = self.recipes.get(item)
        return entry.get("level") if isinstance(entry, dict) else None

    def recipes_in_levels(self, start: int, end: int) -> tuple[list[str], int]:
        """Items with a recipe of level ``start``..``end``, in recipe order, and how many recipes
        have no known level (they cannot be placed in any range, D-9)."""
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
        entry = self.recipes.get(item)
        recipe = entry.get("recipe") if isinstance(entry, dict) else None
        return value_item(recipe, self.resources.price, self.items.price(item))

    def rows(self, items: Iterable[str]) -> list[Row]:
        return [(item, self.level(item), self.valuation(item)) for item in items]

    def ranking_entries(self, *, every_recipe: bool = False) -> tuple[list[Entry], list[Row]]:
        """Every item with a stored price record, split into rankable entries and those of unknown level.
        An unknown level cannot be placed by a level filter, the level sort or the XP sorts (D-9).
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
    return [(e.name, e.level, e.valuation) for e in entries]
