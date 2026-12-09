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

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .dofus_types import ItemId
from .i18n import N_
from .names import name_order
from .pricing import Valuation

# Only items up to this many levels below the user's level are considered by the XP sorts.
XP_LEVEL_WINDOW = 24

# XP tables (index by ~50, ~100, ~150) -> each has 25 entries
XP_TABLES: tuple[tuple[float, ...], ...] = (
    (  # ~lvl 50
        1.0, 0.89, 0.79, 0.704, 0.63, 0.566, 0.512, 0.464, 0.423, 0.386, 0.354, 0.325, 0.299,
        0.276, 0.255, 0.235, 0.218, 0.202, 0.188, 0.174, 0.162, 0.15, 0.14, 0.13, 0.12,
    ),
    (  # ~lvl 100
        1.0, 0.901, 0.809, 0.73, 0.661, 0.607, 0.552, 0.51, 0.469, 0.434, 0.404, 0.377, 0.353,
        0.331, 0.311, 0.293, 0.277, 0.261, 0.248, 0.235, 0.223, 0.212, 0.202, 0.193, 0.185,
    ),
    (  # ~lvl 150
        1.0, 0.903, 0.819, 0.734, 0.666, 0.612, 0.558, 0.515, 0.476, 0.443, 0.412, 0.386, 0.362,
        0.34, 0.32, 0.302, 0.286, 0.271, 0.258, 0.245, 0.233, 0.222, 0.213, 0.203, 0.195,
    ),
)  # fmt: skip
XP_TABLE_LEVELS = (50, 100, 150)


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


def xp_factor(item_level: int, user_level: int) -> float:
    """XP weight of crafting an item of ``item_level`` at ``user_level`` (nearest XP curve)."""
    diffs = [abs(user_level - table_level) for table_level in XP_TABLE_LEVELS]
    table = XP_TABLES[diffs.index(min(diffs))]
    return table[user_level - item_level] * (user_level * 20)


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
    """Craft cost divided by the XP the craft gives at ``user_level``: the cheapest XP first."""
    cost = e.valuation.craft_cost
    return None if cost is None else cost / xp_factor(e.level, user_level)


def _profit_times_xp(e: Entry, user_level: int) -> float | None:
    """Profit weighted by the XP the craft gives at ``user_level``."""
    profit = e.valuation.profit
    return None if profit is None else profit * xp_factor(e.level, user_level)


SORTS: tuple[Sort, ...] = (
    Sort(1, N_("Lucro"), lambda e, _: e.valuation.profit, descending=False),
    Sort(2, N_("Nível"), lambda e, _: e.level, descending=False),
    Sort(3, N_("Retorno sobre investimento (ROI)"), lambda e, _: e.valuation.roi, descending=False),
    Sort(4, N_("Custo de Craft"), lambda e, _: e.valuation.craft_cost, descending=True),
    Sort(5, N_("min(Preço de Venda, Custo de Craft)"), _min_sell_or_cost, descending=True),
    Sort(6, N_("Custo de Craft/XP"), _cost_per_xp, descending=True, uses_xp=True),
    Sort(7, N_("Lucro*XP"), _profit_times_xp, descending=False, uses_xp=True),
)


def _alphabetical(e: Entry, _: int) -> tuple[tuple[str, str], int, ItemId]:
    """The name as compared alphabetically (case and accents do not count); items of the same name
    by level, then by id (as ``GameItems.order``)."""
    return name_order(e.name), e.level, e.item


# In the window, the columns Item and Preço de venda sort too. They are not in the terminal's
# menu; their numbers follow its options so that every sort has one. The best item last as
# well: the window shows the names from A and the highest sell price on top.
COLUMN_ONLY_SORTS: tuple[Sort, ...] = (
    Sort(8, N_("Item"), _alphabetical, descending=True),
    Sort(9, N_("Preço de venda"), lambda e, _: e.valuation.sell_price, descending=False),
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
