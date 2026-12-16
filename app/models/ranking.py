"""The ranking's sort orders: pure functions over the items' valuations.

Every order puts the *best* item first, as the window shows it.

An item whose valuation lacks a value that the chosen sort needs is not ranked: it is
returned separately so the caller can still show it, rather than placed as if the value
were zero. The level sort needs no price, so it ranks every item.

Each sort is a ``Sort`` record: its id, its label, its key and its direction. The window's
Sort by box and its columns are built from ``SORTS`` and ``COLUMN_ONLY_SORTS``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from .dofus_types import ItemId
from .i18n import N_
from .names import name_order
from .pricing import Valuation

# Only items up to this many levels below the user's level are considered by the XP sorts;
# the default, as the player can set another (Settings).
XP_LEVEL_WINDOW = 24

# Past this many levels below the manufacturer's level, a recipe gives no XP at all.
XP_MAX_GAP = 100


@dataclass(frozen=True)
class Entry:
    """One item to rank: its id, its name in the game, its level, its valuation at current prices, and when
    those prices were seen (None: not known)."""

    item: ItemId
    name: str
    level: int
    valuation: Valuation
    price_seen: datetime | None = None
    cost_seen: datetime | None = None  # the oldest price its manufacturing cost is computed from


def in_xp_window(level: int, user_level: int, window: int = XP_LEVEL_WINDOW) -> bool:
    """True when an item of ``level`` still gives XP worth ranking to a manufacturer of ``user_level``,
    who manufactures down to ``window`` levels below their own."""
    return max(0, user_level - window) <= level <= user_level


def manufacturing_xp(recipe_level: int, user_level: int) -> float:
    """The profession XP manufacturing one item of a ``recipe_level`` recipe gives a manufacturer of ``user_level``:
    20 × the recipe's level, divided by (gap^1.1 ÷ 10 + 1), the gap being how many levels the recipe
    is below the manufacturer. A recipe at the manufacturer's level gives just enough for the next level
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
    """One sort order of the ranking, as the window offers it."""

    id: str  # names the sort in the window's Sort by box and columns
    label: str  # shown in the window
    key: SortKey
    highest_first: bool  # the best item has the highest value (profit), or the lowest (manufacturing cost)
    uses_xp: bool = False  # needs the user's profession level, and keeps only items within the level window below it


def _min_price_or_cost(e: Entry, _: int) -> int | None:
    """The lower of the price and the manufacturing cost: what the item is worth at least."""
    v = e.valuation
    return None if v.price is None or v.manufacturing_cost is None else min(v.price, v.manufacturing_cost)


def _cost_per_xp(e: Entry, user_level: int) -> float | None:
    """Manufacturing cost divided by the XP manufacturing the item gives at ``user_level``: the cheapest
    XP first. An item whose manufacturing gives no XP (a level-0 item) is not ranked."""
    cost, xp = e.valuation.manufacturing_cost, manufacturing_xp(e.level, user_level)
    return None if cost is None or xp <= 0 else cost / xp


def _profit_per_xp(e: Entry, user_level: int) -> float | None:
    """Profit divided by the XP manufacturing the item gives at ``user_level``: the kamas gained (or, below zero,
    spent) for each XP when the item is sold, so the cheapest way to level first. Multiplying by the
    XP instead would rank a loss as worse the more XP it buys."""
    profit, xp = e.valuation.profit, manufacturing_xp(e.level, user_level)
    return None if profit is None or xp <= 0 else profit / xp


SORTS: tuple[Sort, ...] = (
    Sort("profit", N_("Profit"), lambda e, _: e.valuation.profit, highest_first=True),
    Sort("level", N_("Level"), lambda e, _: e.level, highest_first=True),
    Sort("roi", N_("Return on investment (ROI)"), lambda e, _: e.valuation.roi, highest_first=True),
    Sort(
        "manufacturing_cost", N_("Manufacturing cost"), lambda e, _: e.valuation.manufacturing_cost, highest_first=False
    ),
    Sort("min_price_or_cost", N_("min(Price, Manufacturing cost)"), _min_price_or_cost, highest_first=False),
    Sort("cost_per_xp", N_("Manufacturing cost/XP"), _cost_per_xp, highest_first=False, uses_xp=True),
    Sort("profit_per_xp", N_("Profit/XP"), _profit_per_xp, highest_first=True, uses_xp=True),
)


def _alphabetical(e: Entry, _: int) -> tuple[tuple[str, str], int, ItemId]:
    """The name as compared alphabetically (case and accents do not count); items of the same name
    by level, then by id (as ``GameItems.order``)."""
    return name_order(e.name), e.level, e.item


def age_order(seen: datetime | None) -> float:
    """What known prices are ordered by for their age: the older, the higher. One whose time is not
    known counts as the oldest."""
    return math.inf if seen is None else -seen.timestamp()


def _price_age(e: Entry, _: int) -> float | None:
    """The age of the price, while there is one."""
    return None if e.valuation.price is None else age_order(e.price_seen)


def _cost_age(e: Entry, _: int) -> float | None:
    """The age of the oldest price in the manufacturing cost, while that cost is known."""
    return None if e.valuation.manufacturing_cost is None else age_order(e.cost_seen)


# The columns Item, Price and the two Ages sort too; they are not in the Sort by box. The names from A,
# the highest price first, and the oldest price first: the one to update.
COLUMN_ONLY_SORTS: tuple[Sort, ...] = (
    Sort("item", N_("Item"), _alphabetical, highest_first=False),
    Sort("price", N_("Price"), lambda e, _: e.valuation.price, highest_first=True),
    Sort("price_age", N_("Age of the price"), _price_age, highest_first=True),
    Sort("cost_age", N_("Age of the manufacturing cost"), _cost_age, highest_first=True),
)


def sort_named(sort_id: str) -> Sort:
    """The sort with this id (``Sort.id``); an unknown one raises ValueError."""
    for sort in SORTS + COLUMN_ONLY_SORTS:
        if sort.id == sort_id:
            return sort
    raise ValueError(f"unknown sort: {sort_id}")


def rank(
    entries: Sequence[Entry], sort: Sort, user_level: int | None = None, *, window: int = XP_LEVEL_WINDOW
) -> tuple[list[Entry], list[Entry]]:
    """Return ``(ranked, unrankable)``, the best first. Both keep the input order among equals.

    For the XP sorts, entries more than ``window`` levels below the user's level, or above it, are
    dropped first.
    """
    level = 0  # not used by the other sorts
    if sort.uses_xp:
        if user_level is None:
            raise ValueError("XP sorts need the user's profession level")
        level = user_level
        entries = [e for e in entries if in_xp_window(e.level, level, window)]

    rankable: list[tuple[Entry, SortValue]] = []
    unrankable: list[Entry] = []
    for entry in entries:
        value = sort.key(entry, level)
        if value is None:
            unrankable.append(entry)
        else:
            rankable.append((entry, value))
    # sorted() is stable, also with reverse=True: equal keys keep the input order, as before.
    ranked = [entry for entry, _ in sorted(rankable, key=lambda pair: pair[1], reverse=sort.highest_first)]
    return ranked, unrankable
