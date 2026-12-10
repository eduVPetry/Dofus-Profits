"""The ranking's sort orders: pure functions over the items' valuations.

Every order puts the *best* item last, so in the terminal it ends up next to the prompt
at the bottom of the screen; the window reverses the list to show the best item on top.

An item whose valuation lacks a value that the chosen sort needs is not ranked: it is
returned separately so the caller can still show it, rather than placed as if the value
were zero. The level sort needs no price, so it ranks every item.

Each sort is a ``Sort`` record: its number in the terminal's menu, its label, its key and
its direction. The terminal menu and the window are both built from ``SORTS``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .dofus_types import ItemId
from .i18n import N_
from .names import name_order
from .pricing import Valuation

# Only items up to this many levels below the user's level are considered by the XP sorts.
XP_LEVEL_WINDOW = 24

# Past this many levels below the crafter's level, a recipe gives no XP at all.
XP_MAX_GAP = 100


@dataclass(frozen=True)
class Entry:
    """One item to rank: its id, its name in the game, its level and its valuation at current prices."""

    item: ItemId
    name: str
    level: int
    valuation: Valuation


def in_xp_window(level: int, user_level: int) -> bool:
    """True when an item of ``level`` still gives XP worth ranking to a crafter of ``user_level``."""
    return max(0, user_level - XP_LEVEL_WINDOW) <= level <= user_level


def craft_xp(recipe_level: int, user_level: int) -> float:
    """The profession XP one craft of a ``recipe_level`` recipe gives a crafter of ``user_level``:
    20 × the recipe's level, divided by (gap^1.1 ÷ 10 + 1), the gap being how many levels the recipe
    is below the crafter. A recipe at the crafter's level gives just enough for the next level
    (which needs 20 × level XP more than the last); past ``XP_MAX_GAP`` levels below, nothing.
    Some items (breads, potions…) give less by a ratio of their own, which is not applied here."""
    gap = user_level - recipe_level
    if gap > XP_MAX_GAP:
        return 0.0
    return 20 * recipe_level / (math.pow(max(gap, 0), 1.1) / 10 + 1)


# The value a sort orders by: a number, or the alphabetical place of the item's name
SortValue = float | tuple[tuple[str, str], int, ItemId]

# A sort key: the value to order by, or None when the item lacks what it needs (then not ranked).
# The second argument is the user's profession level, used only by the XP sorts.
SortKey = Callable[[Entry, int], SortValue | None]


@dataclass(frozen=True)
class Sort:
    """One sort order of the ranking, as the terminal menu and the window offer it."""

    number: int  # the option in the terminal menu
    label: str  # shown in the menu and the window
    key: SortKey
    descending: bool  # the best item last either way (see the module docstring)
    uses_xp: bool = False  # needs the user's profession level, and keeps only items within XP_LEVEL_WINDOW of it


def _min_sell_or_cost(e: Entry, _: int) -> int | None:
    """The lower of the sell price and the craft cost: what the item is worth at least."""
    v = e.valuation
    return None if v.sell_price is None or v.craft_cost is None else min(v.sell_price, v.craft_cost)


def _cost_per_xp(e: Entry, user_level: int) -> float | None:
    """Craft cost divided by the XP the craft gives at ``user_level``: the cheapest XP first. A craft
    that gives no XP (a level-0 item) is not ranked."""
    cost, xp = e.valuation.craft_cost, craft_xp(e.level, user_level)
    return None if cost is None or xp <= 0 else cost / xp


def _profit_per_xp(e: Entry, user_level: int) -> float | None:
    """Profit divided by the XP the craft gives at ``user_level``: the kamas gained (or, below zero,
    spent) for each XP when the item is sold, so the cheapest way to level first. Multiplying by the
    XP instead would rank a loss as worse the more XP it buys."""
    profit, xp = e.valuation.profit, craft_xp(e.level, user_level)
    return None if profit is None or xp <= 0 else profit / xp


SORTS: tuple[Sort, ...] = (
    Sort(1, N_("Profit"), lambda e, _: e.valuation.profit, descending=False),
    Sort(2, N_("Level"), lambda e, _: e.level, descending=False),
    Sort(3, N_("Return on investment (ROI)"), lambda e, _: e.valuation.roi, descending=False),
    Sort(4, N_("Craft cost"), lambda e, _: e.valuation.craft_cost, descending=True),
    Sort(5, N_("min(Sell price, Craft cost)"), _min_sell_or_cost, descending=True),
    Sort(6, N_("Craft cost/XP"), _cost_per_xp, descending=True, uses_xp=True),
    Sort(7, N_("Profit/XP"), _profit_per_xp, descending=False, uses_xp=True),
)


def _alphabetical(e: Entry, _: int) -> tuple[tuple[str, str], int, ItemId]:
    """The name as compared alphabetically (case and accents do not count); items of the same name
    by level, then by id (as ``GameItems.order``)."""
    return name_order(e.name), e.level, e.item


# In the window, the columns Item and Sell price sort too. They are not in the terminal's
# menu; their numbers follow its options so that every sort has one. The best item last as
# well: the window shows the names from A and the highest sell price on top.
COLUMN_ONLY_SORTS: tuple[Sort, ...] = (
    Sort(8, N_("Item"), _alphabetical, descending=True),
    Sort(9, N_("Sell price"), lambda e, _: e.valuation.sell_price, descending=False),
)


def sort_by_number(number: int) -> Sort:
    """The sort with this number (the menu's, or a column's); an unknown number raises ValueError."""
    for sort in SORTS + COLUMN_ONLY_SORTS:
        if sort.number == number:
            return sort
    raise ValueError(f"unknown sort option: {number}")


def rank(entries: Sequence[Entry], sort: Sort, user_level: int | None = None) -> tuple[list[Entry], list[Entry]]:
    """Return ``(ranked, unrankable)``. Both keep the input order among equals.

    For the XP sorts, entries outside the user's level window are dropped first.
    """
    level = 0  # not used by the other sorts
    if sort.uses_xp:
        if user_level is None:
            raise ValueError("XP sorts need the user's profession level")
        level = user_level
        entries = [e for e in entries if in_xp_window(e.level, level)]

    rankable: list[tuple[Entry, SortValue]] = []
    unrankable: list[Entry] = []
    for entry in entries:
        value = sort.key(entry, level)
        if value is None:
            unrankable.append(entry)
        else:
            rankable.append((entry, value))
    # sorted() is stable, also with reverse=True: equal keys keep the input order, as before.
    ranked = [entry for entry, _ in sorted(rankable, key=lambda pair: pair[1], reverse=sort.descending)]
    return ranked, unrankable
