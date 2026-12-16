"""One profession on one server: its item prices, its recipes and the server's resource prices.

The files are loaded once here, with the game's catalogue, and the questions the window asks
of them (an item's level, its valuation, the items in a level range) are answered in one place.
Items are known by their id; the catalogue gives each its name and level. Derived values
(manufacturing cost, profit, ROI) are always computed from current prices, never stored.

With ``recursive`` on (the player's switch in the window), an ingredient some profession can manufacture
(a trophy's lesser trophy, a potion's lesser potion, a smith's plank) costs the cheaper of buying it and
manufacturing it from its own recipe, whichever profession's, and so on down: its own ingredients are
valued the same way, and an update reads their prices too. With it off, every ingredient costs its price, and an update reads only the recipes' own ingredients.

``AllProfessions`` asks the same questions of every profession at once ("All
professions"): each item is still read from and saved to its own profession's file.

The window lists each kind of item in a tab of its own (``KIND_MARKETS``): a ranking given a
``kind`` keeps only the items of that kind. The resources' tab also lists the ingredients nobody
manufactures, with their prices (``Bought``): they are bought, so they have no profit to rank.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import NamedTuple

from .dofus_types import IdRecipe, IdRecipeEntry, ItemEntry, ItemId, ResourceEntry
from .game_items import GameItems
from .io_utils import load_game_recipes
from .path_utils import get_game_recipes_path, get_item_prices_path, get_resource_prices_path
from .price_book import PriceBook
from .pricing import SALE_TAX_PERCENT, Valuation, value_item
from .professions import ALL_PROFESSIONS
from .ranking import XP_LEVEL_WINDOW, Entry, Sort, age_order, rank, sort_named


class OldestPrice(NamedTuple):
    """The oldest of the prices a manufacturing cost is computed from: the cost is as old as it."""

    name: str  # the ingredient it is the price of, as the player sees it (``GameItems.label``)
    seen: datetime | None  # None: its record does not say when


class Row(NamedTuple):
    """What the renderer shows for one item."""

    item: ItemId
    name: str  # as the player sees it (``GameItems.label``)
    level: int | None
    valuation: Valuation
    set_name: str | None = None  # the set the item belongs to, found by the window's search too
    icon: int | None = None  # the id of the item's picture in the API (``GameItems.icon``)
    price_seen: datetime | None = None  # when its price was read or typed; None: no price, or not known
    cost_oldest: OldestPrice | None = None  # None while the manufacturing cost is not known


class Bought(NamedTuple):
    """An ingredient nobody manufactures, as the window's resources tab shows it: bought, never ranked."""

    item: ItemId
    name: str  # as the player sees it (``GameItems.label``)
    level: int | None
    price: int | None  # its price on the server
    icon: int | None = None  # the id of the item's picture in the API (``GameItems.icon``)
    price_seen: datetime | None = None  # when its price was read or typed; None: no price, or not known


# The sorts the ingredients bought follow too; under the others, they are listed from A to Z
LEVEL_SORT, NAME_SORT, PRICE_SORT = sort_named("level"), sort_named("item"), sort_named("price")
PRICE_AGE_SORT = sort_named("price_age")


@dataclass(frozen=True)
class Ranking:
    """A ranking's result."""

    ranked: list[Row]  # best item first (app/models/ranking.py)
    incomplete: list[Row]  # lack a value the sort needs: listed apart, not ranked
    unknown_level: list[Row]  # no level filter or level-based sort can place them: listed apart
    bought: list[Bought] = field(default_factory=list)  # ingredients nobody manufactures, top to bottom as shown


@dataclass
class Profession:
    """A profession's item prices, its recipes and the server's resource prices, loaded together
    with the catalogue that names them."""

    name: str
    items: PriceBook[ItemEntry]  # prices of this profession's items on the server
    recipes: dict[ItemId, IdRecipeEntry]
    resources: PriceBook[ResourceEntry]  # the server's resource prices, shared by every profession
    catalogue: GameItems
    # Every profession loaded with this one, as one (``AllProfessions``); None: this one alone is known
    everyone: Profession | None = field(default=None, repr=False, compare=False)
    tax_percent: int = SALE_TAX_PERCENT  # the player's sale tax, which the profits are computed with
    xp_level_window: int = XP_LEVEL_WINDOW  # how far below the player's level the XP sorts reach
    recursive: bool = True  # the ingredients' own recipes count, whichever profession's; False: bought

    @classmethod
    def load(cls, server: str, name: str, catalogue: GameItems) -> Profession:
        """Load the files of ``name`` on ``server``, with the game's ``catalogue``; a damaged file
        raises naming it."""
        return cls(
            name=name,
            items=PriceBook.items(get_item_prices_path(server, name)),
            recipes=load_game_recipes(get_game_recipes_path(name)),
            resources=PriceBook.resources(get_resource_prices_path(server)),
            catalogue=catalogue,
        )

    def manufacturers(self) -> Profession:
        """Every profession known, as one: what any of them manufactures, and where its price is saved."""
        return self.everyone if self.everyone is not None else self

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

    def ingredients(self, items: Iterable[ItemId]) -> set[ItemId]:
        """The resources the recipes of ``items`` use, and, ``recursive``, for an ingredient any profession
        manufactures, those of its own recipe, and so on down: buying it is compared with manufacturing it.
        Every item must have a recipe."""
        found: set[ItemId] = set()
        pending = [resource for item in items for resource in self.recipes[item]["recipe"]]
        if not self.recursive:
            return set(pending)
        recipes = self.manufacturers().recipes
        while pending:
            resource = pending.pop()
            if resource in found:
                continue
            found.add(resource)
            entry = recipes.get(resource)
            if entry is not None:
                pending.extend(entry["recipe"])
        return found

    def used_as_ingredients(self) -> set[ItemId]:
        """Every item some recipe of the profession uses."""
        return {resource for entry in self.recipes.values() for resource in entry["recipe"]}

    # ---- levels
    def level(self, item: ItemId) -> int | None:
        """The item's level in the catalogue, or None when unknown."""
        return self.catalogue.level(item)

    def recipes_in_levels(self, start: int, end: int, *, kind: str | None = None) -> tuple[list[ItemId], int]:
        """Items with a recipe of level ``start``..``end``, the highest level first (by name within a
        level, ``GameItems.order``), and how many recipes have no known level (they cannot be placed
        in any range). With ``kind``, only the items of that kind (``GameItems.kind``)."""
        found: list[ItemId] = []
        unknown = 0
        for item in self.recipes:
            if kind is not None and self.catalogue.kind(item) != kind:
                continue
            level = self.level(item)
            if level is None:
                unknown += 1
            elif start <= level <= end:
                found.append(item)
        found.sort(key=lambda item: (-(self.level(item) or 0), self.catalogue.order(item)))
        return found, unknown

    # ---- values
    def valuation(self, item: ItemId) -> Valuation:
        """The item's manufacturing cost, profit and ROI at current prices, or what is missing for them.
        ``recursive``, a manufacturable ingredient costs the cheaper of buying and manufacturing it; the
        valuation names those counted as manufactured."""
        entry = self.recipes.get(item)
        recipe = entry["recipe"] if entry is not None else None
        costs = {ingredient: self._unit_cost(ingredient) for ingredient in recipe or ()}
        return value_item(
            recipe,
            lambda ingredient: costs[ingredient][0],
            self.items.price(item),
            name=self.label,
            manufactured={ingredient for ingredient, (_cost, manufactured) in costs.items() if manufactured},
            tax_percent=self.tax_percent,
        )

    def _unit_cost(self, item: ItemId) -> tuple[int | None, bool]:
        """What one ``item`` costs as an ingredient, and whether that is its manufacturing cost: the cheaper
        of its price and its manufacturing cost (buying it on a tie); either alone when the other is unknown.
        Not ``recursive``: its price."""
        bought = self.resources.price(item)
        if not self.recursive:
            return bought, False
        manufactured = self._manufacturing_cost(item)
        if manufactured is not None and (bought is None or manufactured < bought):
            return manufactured, True
        return bought, False

    def _manufacturing_cost(self, item: ItemId) -> int | None:
        """What manufacturing one ``item`` costs, each ingredient at its own cheapest; None when it has no
        recipe in any profession, or an ingredient's cost is unknown."""
        entry = self.manufacturers().recipes.get(item)
        if entry is None or not entry["recipe"]:
            return None
        total = 0
        for ingredient, quantity in entry["recipe"].items():
            cost, _manufactured = self._unit_cost(ingredient)
            if cost is None:
                return None
            total += quantity * cost
        return total

    def oldest_price(self, item: ItemId) -> OldestPrice | None:
        """The oldest price the item's manufacturing cost is computed from, or None while that cost is not
        known. An ingredient counted as manufactured gives way to those of its own recipe: its own price is
        not used. A price whose time is not known counts as the oldest; of equals, the first by name."""
        recipes = self.manufacturers().recipes
        pending, used, followed = list(self.recipe(item)), set[ItemId](), set[ItemId]()
        while pending:
            ingredient = pending.pop()
            if ingredient in used or ingredient in followed:
                continue
            cost, manufactured = self._unit_cost(ingredient)
            if cost is None:
                return None
            if manufactured:
                followed.add(ingredient)
                pending.extend(recipes[ingredient]["recipe"])
            else:
                used.add(ingredient)
        prices = [OldestPrice(self.label(ingredient), self.resources.updated(ingredient)) for ingredient in used]
        # By ``timestamp``: a time with a zone and one without cannot be compared as they are
        return min(
            prices, key=lambda p: (p.seen is not None, p.seen.timestamp() if p.seen else 0.0, p.name), default=None
        )

    def row(self, item: ItemId) -> Row:
        """The item, its name, level and valuation, and how old its prices are."""
        return self._row(item, self.level(item), self.valuation(item))

    def _row(self, item: ItemId, level: int | None, valuation: Valuation) -> Row:
        """The row of an item already valued."""
        catalogue = self.catalogue
        return Row(
            item,
            self.label(item),
            level,
            valuation,
            catalogue.set_name(item),
            catalogue.icon(item),
            self.items.updated(item),
            None if valuation.manufacturing_cost is None else self.oldest_price(item),
        )

    def rows(self, items: Iterable[ItemId]) -> list[Row]:
        """A row for each item, in the order given."""
        return [self.row(item) for item in items]

    def kinds(self) -> set[str]:
        """The kinds of item the profession lists: those of its recipes and of its priced items."""
        return {self.catalogue.kind(item) for item in {*self.recipes, *self.items.ids()}}

    def ranking_entries(self, *, every_recipe: bool = False, kind: str | None = None) -> tuple[list[Entry], list[Row]]:
        """Every item with a stored price record, split into rankable entries and those of unknown
        level, each alphabetically (``GameItems.order``). An unknown level cannot be placed by a level
        filter, the level sort or the XP sorts. ``every_recipe`` adds the items with a recipe and no
        record yet (the window's "every item"): without a price they are incomplete. With
        ``kind``, only the items of that kind. An entry holds the item's name in the game, by which
        the ranking sorts; the rows show its label."""
        listed = set(self.items.ids())
        if every_recipe:
            listed |= set(self.recipes)
        if kind is not None:
            listed = {item for item in listed if self.catalogue.kind(item) == kind}
        entries: list[Entry] = []
        unknown_level: list[Row] = []
        for item in sorted(listed, key=self.catalogue.order):
            row = self.row(item)
            if row.level is None:
                unknown_level.append(row)
            else:
                cost_seen = None if row.cost_oldest is None else row.cost_oldest.seen
                name = self.catalogue.name(item)
                entries.append(Entry(item, name, row.level, row.valuation, row.price_seen, cost_seen))
        return entries, unknown_level

    def ranking(
        self,
        sort: Sort,
        *,
        levels: tuple[int, int] | None = None,
        user_level: int | None = None,
        every_recipe: bool = False,
        kind: str | None = None,
        bought: Iterable[ItemId] = (),
        turned: bool = False,
    ) -> Ranking:
        """Rank the stored items (``every_recipe``: and those with a recipe and no record yet), of
        ``kind`` only when given. ``levels`` (first, last) filters the other sorts; the XP sorts take
        ``user_level`` instead and keep only the items within reach of it.

        The best item comes first; items of equal value, and the items left out of the ranking, are
        listed from A to Z.

        The ingredients ``bought`` are listed apart, top to bottom as the window shows them
        (``bought_rows``), filtered by ``levels`` as the items, but kept when of unknown level; one
        the ranking lists as an item is not listed again."""
        entries, unknown_level = self.ranking_entries(every_recipe=every_recipe, kind=kind)
        ranked_too = {e.item for e in entries} | {row.item for row in unknown_level}  # listed once, as an item
        bought = set(bought) - ranked_too
        if levels is not None and not sort.uses_xp:
            first, last = levels
            entries = [e for e in entries if first <= e.level <= last]
        ranked, unrankable = rank(entries, sort, user_level, window=self.xp_level_window)
        shown = levels if not sort.uses_xp else None
        rows = self.bought_rows(bought, sort, levels=shown, turned=turned)
        return Ranking(self._rows(ranked), self._rows(unrankable), unknown_level, rows)

    def bought_rows(
        self, items: Iterable[ItemId], sort: Sort, *, levels: tuple[int, int] | None = None, turned: bool = False
    ) -> list[Bought]:
        """The ingredients ``items`` with their prices, top to bottom as the window shows them: by
        level from the highest, by price from the highest, by the price's age from the oldest, or by
        name from A, when the ranking is sorted so, ``turned`` (the sort chosen again) the other way
        round; under any other sort, from A. An unknown level or price comes last either way.
        ``levels`` leaves out those of a known level outside the range."""
        catalogue, book = self.catalogue, self.resources
        listed = sorted(set(items), key=catalogue.order, reverse=turned and sort == NAME_SORT)
        if levels is not None:
            first, last = levels
            listed = [item for item in listed if (level := self.level(item)) is None or first <= level <= last]
        if sort == LEVEL_SORT:
            listed = catalogue.by_level(listed, reverse=turned)
        elif sort in (PRICE_SORT, PRICE_AGE_SORT):
            known = [item for item in listed if book.price(item) is not None]
            # sorted() is stable, also with reverse=True: items of one price stay from A
            if sort == PRICE_SORT:
                known = sorted(known, key=lambda item: book.price(item) or 0, reverse=not turned)
            else:
                known = sorted(known, key=lambda item: age_order(book.updated(item)), reverse=not turned)
            listed = known + [item for item in listed if book.price(item) is None]
        return [
            Bought(item, self.label(item), self.level(item), book.price(item), catalogue.icon(item), book.updated(item))
            for item in listed
        ]

    def _rows(self, entries: Iterable[Entry]) -> list[Row]:
        """A row for each ranked entry, the item shown by its label."""
        return [self._row(e.item, e.level, e.valuation) for e in entries]


class ItemBooks(PriceBook[ItemEntry]):
    """Several professions' item books seen as one: each item read from and saved to the book of the
    profession that manufactures it (its recipe), or, without a recipe, the one holding its record. Every
    item a ranking lists has one or the other; another item has no price and cannot be saved."""

    def __init__(self, professions: Sequence[Profession]) -> None:  # pylint: disable=super-init-not-called
        # No file of its own: every question goes to a profession's book
        self._books = [profession.items for profession in professions]
        self._owner: dict[ItemId, PriceBook[ItemEntry]] = {}
        for profession in professions:
            for item in profession.recipes:
                self._owner.setdefault(item, profession.items)
        for profession in professions:
            for item in profession.items.ids():
                self._owner.setdefault(item, profession.items)

    def _book(self, item_id: ItemId) -> PriceBook[ItemEntry]:
        """The book ``item_id`` is saved in; ValueError when no profession manufactures or prices it."""
        book = self._owner.get(item_id)
        if book is None:
            raise ValueError(f"no profession manufactures or prices item {item_id}")
        return book

    @property
    def holds_resource_prices(self) -> bool:
        """False: these are item prices, as in each profession's book."""
        return False

    def ids(self) -> list[ItemId]:
        """Every item with a record in any of the books, in id order."""
        return sorted({item for book in self._books for item in book.ids()})

    def price(self, item_id: ItemId) -> int | None:
        """The price in the item's own book; None for an item no profession has."""
        book = self._owner.get(item_id)
        return None if book is None else book.price(item_id)

    def saved_price(self, item_id: ItemId) -> int | None:
        """The stored price in the item's own book, even when set aside; None for an item no profession has."""
        book = self._owner.get(item_id)
        return None if book is None else book.saved_price(item_id)

    def is_suspicious(self, item_id: ItemId) -> bool:
        """True while the item's last reading, in its own book, was suspicious."""
        book = self._owner.get(item_id)
        return book is not None and book.is_suspicious(item_id)

    def updated(self, item_id: ItemId) -> datetime | None:
        """When the item's own book observed its price; None when it has none."""
        book = self._owner.get(item_id)
        return None if book is None else book.updated(item_id)

    def is_fresh(self, item_id: ItemId, threshold_hours: int) -> bool:
        """True when the item's own book has a recent price for it."""
        book = self._owner.get(item_id)
        return book is not None and book.is_fresh(item_id, threshold_hours)

    def set_price(self, item_id: ItemId, price: int, *, observed: datetime | None = None) -> None:
        """Save the price in the item's own profession's file."""
        self._book(item_id).set_price(item_id, price, observed=observed)

    def mark_suspicious(self, item_id: ItemId) -> None:
        """Mark the reading suspicious in the item's own profession's file."""
        self._book(item_id).mark_suspicious(item_id)

    def ensure_records(self, item_ids: Iterable[ItemId]) -> None:
        """Keep the items listed, each in its own profession's file, each file saved once."""
        by_book: dict[PriceBook[ItemEntry], list[ItemId]] = {}
        for item_id in item_ids:
            by_book.setdefault(self._book(item_id), []).append(item_id)
        for book, items in by_book.items():
            book.ensure_records(items)


class AllProfessions(Profession):
    """Every profession given, ranked and updated together: their recipes and item prices as one,
    each price still saved in its own profession's file. The server's resource prices and the
    catalogue are the same for all of them."""

    def __init__(self, professions: Sequence[Profession]) -> None:
        if not professions:
            raise ValueError("no profession to combine")
        first = professions[0]
        recipes: dict[ItemId, IdRecipeEntry] = {}
        for profession in professions:
            for item, entry in profession.recipes.items():
                recipes.setdefault(item, entry)
        super().__init__(
            name=ALL_PROFESSIONS,
            items=ItemBooks(professions),
            recipes=recipes,
            resources=first.resources,
            catalogue=first.catalogue,
        )
        self.tax_percent = first.tax_percent
        self.xp_level_window = first.xp_level_window
        self.recursive = first.recursive
