"""Option 2 sort orders (domain). Semantics moved unchanged from ``main.option2`` (Q-04).

Convention kept from the original: every order puts the *best* item last, so
it ends up next to the prompt at the bottom of the terminal.

D-7: an item whose valuation lacks a value that the chosen sort needs is not
ranked; it is returned separately so the caller can still show it. Sort 2
(level) needs no price, so it ranks every item.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .pricing import Valuation

SORT_PROFIT = 1
SORT_LEVEL = 2
SORT_ROI = 3
SORT_CRAFT_COST = 4
SORT_MIN_SELL_OR_COST = 5
SORT_COST_PER_XP = 6
SORT_PROFIT_TIMES_XP = 7
XP_SORTS = (SORT_COST_PER_XP, SORT_PROFIT_TIMES_XP)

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
    name: str
    level: int
    valuation: Valuation


def in_xp_window(level: int, user_level: int) -> bool:
    return max(0, user_level - XP_LEVEL_WINDOW) <= level <= user_level


def xp_factor(item_level: int, user_level: int) -> float:
    """XP weight of crafting an item of ``item_level`` at ``user_level`` (nearest XP curve)."""
    diffs = [abs(user_level - table_level) for table_level in XP_TABLE_LEVELS]
    table = XP_TABLES[diffs.index(min(diffs))]
    return table[user_level - item_level] * (user_level * 20)


def _key(option: int, user_level: int | None) -> tuple[Callable[[Entry], float | int | None], bool]:
    """(key function returning None when the needed value is unknown, reverse)."""
    if option == SORT_PROFIT:
        return (lambda e: e.valuation.profit), False
    if option == SORT_LEVEL:
        return (lambda e: e.level), False
    if option == SORT_ROI:
        return (lambda e: e.valuation.roi), False
    if option == SORT_CRAFT_COST:
        return (lambda e: e.valuation.craft_cost), True
    if option == SORT_MIN_SELL_OR_COST:

        def min_sell_or_cost(e: Entry) -> int | None:
            v = e.valuation
            return None if v.sell_price is None or v.craft_cost is None else min(v.sell_price, v.craft_cost)

        return min_sell_or_cost, True
    if option in XP_SORTS:
        if user_level is None:
            raise ValueError("XP sorts need the user's profession level")
        level = user_level

        def cost_per_xp(e: Entry) -> float | None:
            cost = e.valuation.craft_cost
            return None if cost is None else cost / xp_factor(e.level, level)

        def profit_times_xp(e: Entry) -> float | None:
            profit = e.valuation.profit
            return None if profit is None else profit * xp_factor(e.level, level)

        # 6 = descending, 7 = ascending
        return (cost_per_xp, True) if option == SORT_COST_PER_XP else (profit_times_xp, False)
    raise ValueError(f"unknown sort option: {option}")


def rank(entries: Sequence[Entry], option: int, user_level: int | None = None) -> tuple[list[Entry], list[Entry]]:
    """Return ``(ranked, unrankable)``. Both keep the input order among equals.

    For the XP sorts, entries outside the user's level window are dropped first.
    """
    if option in XP_SORTS:
        if user_level is None:
            raise ValueError("XP sorts need the user's profession level")
        entries = [e for e in entries if in_xp_window(e.level, user_level)]

    key, reverse = _key(option, user_level)
    rankable: list[tuple[Entry, float]] = []
    unrankable: list[Entry] = []
    for entry in entries:
        value = key(entry)
        if value is None:
            unrankable.append(entry)
        else:
            rankable.append((entry, value))
    # sorted() is stable, also with reverse=True: equal keys keep the input order, as before.
    ranked = [entry for entry, _ in sorted(rankable, key=lambda pair: pair[1], reverse=reverse)]
    return ranked, unrankable
