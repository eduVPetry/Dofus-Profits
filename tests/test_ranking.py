"""Items that lack a value the sort needs are listed apart, never ranked. The orders themselves are pinned in test_ranking_characterization.py."""

from __future__ import annotations

import pytest

from app.models.pricing import Valuation
from app.models.ranking import COLUMN_ONLY_SORTS, SORTS, Entry, craft_xp, in_xp_window, rank, sort_by_number

COMPLETE = Entry(1, "complete", 10, Valuation(sell_price=1000, craft_cost=400))
NO_SELL = Entry(2, "no-sell", 12, Valuation(sell_price=None, craft_cost=300))
NO_COST = Entry(3, "no-cost", 11, Valuation(sell_price=900, craft_cost=None, missing_ingredients=("Ferro",)))
ENTRIES = [COMPLETE, NO_SELL, NO_COST]


def _names(entries: list[Entry]) -> list[str]:
    """The entries' names, in order."""
    return [e.name for e in entries]


@pytest.mark.parametrize(
    "option, ranked, unrankable",
    [
        (1, ["complete"], ["no-sell", "no-cost"]),  # profit: needs both
        (2, ["complete", "no-cost", "no-sell"], []),  # level: needs no price, everything stays in place
        (3, ["complete"], ["no-sell", "no-cost"]),  # ROI: needs both
        (4, ["complete", "no-sell"], ["no-cost"]),  # craft cost (desc): needs only the cost
        (5, ["complete"], ["no-sell", "no-cost"]),  # min(sell, cost): needs both
        (8, ["no-sell", "no-cost", "complete"], []),  # the window's Item: needs no price (best last: Z to A)
        (9, ["no-cost", "complete"], ["no-sell"]),  # the window's Preço de venda: needs the sell price
    ],
)
def test_items_missing_the_sort_key_are_not_ranked(option: int, ranked: list[str], unrankable: list[str]) -> None:
    r, u = rank(ENTRIES, sort_by_number(option))
    assert _names(r) == ranked
    assert _names(u) == unrankable


def test_cost_per_xp_ranks_items_with_known_cost() -> None:
    r, u = rank(ENTRIES, sort_by_number(6), user_level=20)
    assert set(_names(r)) == {"complete", "no-sell"}
    assert _names(u) == ["no-cost"]


def test_profit_per_xp_excludes_incomplete_items() -> None:
    r, u = rank(ENTRIES, sort_by_number(7), user_level=20)
    assert _names(r) == ["complete"]
    assert _names(u) == ["no-sell", "no-cost"]


def test_xp_sorts_drop_items_outside_the_level_window_entirely() -> None:
    # window for level 40 is 16..40: every entry (levels 10-12) is outside, ranked or not
    assert rank(ENTRIES, sort_by_number(7), user_level=40) == ([], [])


@pytest.mark.parametrize("level, inside", [(15, False), (16, True), (40, True), (41, False)])
def test_the_xp_window_reaches_24_levels_below_the_user(level: int, inside: bool) -> None:
    # both ends belong to the window: a level-40 crafter ranks items of levels 16 to 40
    assert in_xp_window(level, 40) is inside


def test_xp_sorts_require_user_level() -> None:
    with pytest.raises(ValueError):
        rank(ENTRIES, sort_by_number(6))


@pytest.mark.parametrize(
    "recipe, user, xp",
    [
        (1, 1, 20),  # at the crafter's level: 20 × level, what the next level needs
        (100, 100, 2000),
        (200, 200, 4000),
        (95, 100, 20 * 95 / (5**1.1 / 10 + 1)),
        (1, 25, 20 / (24**1.1 / 10 + 1)),  # about 4.7: an old recipe gives little
        (100, 200, 2000 / (100**1.1 / 10 + 1)),  # the last gap that still gives XP
        (99, 200, 0),  # past 100 levels below, nothing
    ],
)
def test_craft_xp_follows_the_game_formula(recipe: int, user: int, xp: float) -> None:
    assert craft_xp(recipe, user) == pytest.approx(xp)


def test_profit_per_xp_prefers_the_smaller_loss_for_each_xp() -> None:
    # Both lose 100 kamas; the level-30 craft gives far more XP to a level-30 crafter, so each XP costs less.
    loss = Valuation(sell_price=0, craft_cost=100)
    low, high = Entry(1, "low", 10, loss), Entry(2, "high", 30, loss)

    ranked, _ = rank([high, low], sort_by_number(7), user_level=30)

    assert _names(ranked) == ["low", "high"]  # best last


@pytest.mark.parametrize("option", [6, 7])
def test_a_craft_that_gives_no_xp_is_not_ranked_by_the_xp_sorts(option: int) -> None:
    zero = Entry(4, "level-0", 0, Valuation(sell_price=1000, craft_cost=400))
    assert rank([zero], sort_by_number(option), user_level=10) == ([], [zero])


def test_unknown_sort_option_is_rejected() -> None:
    with pytest.raises(ValueError):
        sort_by_number(10)


def test_the_window_only_sorts_are_not_in_the_terminal_menu() -> None:
    assert [sort.number for sort in SORTS] == [1, 2, 3, 4, 5, 6, 7]
    assert [sort.number for sort in COLUMN_ONLY_SORTS] == [8, 9]


def test_the_item_sort_ignores_case_and_accents() -> None:
    names = ["bota", "Água", "Zarabatana", "Anel", "Écharpe", "Poção-Ácida", "Poção de Cura"]
    entries = [Entry(i, name, 1, Valuation(sell_price=None, craft_cost=None)) for i, name in enumerate(names)]

    ranked, _ = rank(entries, sort_by_number(8))

    shown = _names(list(reversed(ranked)))  # as the window shows
    assert shown == [
        "Água",
        "Anel",
        "bota",
        "Écharpe",
        "Poção-Ácida",
        "Poção de Cura",
        "Zarabatana",
    ]  # "acida" < "de cura"


def test_the_item_sort_puts_items_of_one_name_by_level_then_id() -> None:
    unknown = Valuation(sell_price=None, craft_cost=None)
    entries = [Entry(47, "Astuto", 100, unknown), Entry(46, "Astuto", 59, unknown), Entry(45, "Astuto", 100, unknown)]

    ranked, _ = rank(entries, sort_by_number(8))

    assert [e.item for e in reversed(ranked)] == [46, 45, 47]  # as the window shows: 59 before 100


def test_sorts_are_numbered_1_to_7_in_menu_order() -> None:
    assert [sort.number for sort in SORTS] == [1, 2, 3, 4, 5, 6, 7]
    assert [sort.number for sort in SORTS if sort.uses_xp] == [6, 7]
