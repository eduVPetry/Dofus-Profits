"""Items that lack a value the sort needs are listed apart, never ranked. The orders themselves are pinned in test_ranking_characterization.py."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.models.pricing import Valuation
from app.models.ranking import COLUMN_ONLY_SORTS, SORTS, Entry, in_xp_window, manufacturing_xp, rank, sort_named

COMPLETE = Entry(1, "complete", 10, Valuation(price=1000, manufacturing_cost=400))
NO_PRICE = Entry(2, "no-price", 12, Valuation(price=None, manufacturing_cost=300))
NO_COST = Entry(3, "no-cost", 11, Valuation(price=900, manufacturing_cost=None, missing_ingredients=("Ferro",)))
ENTRIES = [COMPLETE, NO_PRICE, NO_COST]


def _names(entries: list[Entry]) -> list[str]:
    """The entries' names, in order."""
    return [e.name for e in entries]


@pytest.mark.parametrize(
    "sort_id, ranked, unrankable",
    [
        ("profit", ["complete"], ["no-price", "no-cost"]),  # needs both
        ("level", ["no-price", "no-cost", "complete"], []),  # needs no price: everything ranked
        ("roi", ["complete"], ["no-price", "no-cost"]),  # needs both
        ("manufacturing_cost", ["no-price", "complete"], ["no-cost"]),  # needs only the cost; the cheapest first
        ("min_price_or_cost", ["complete"], ["no-price", "no-cost"]),  # needs both
        ("item", ["complete", "no-cost", "no-price"], []),  # the Item column: needs no price, from A
        ("price", ["complete", "no-cost"], ["no-price"]),  # the Price column: needs the price
        ("price_age", ["complete", "no-cost"], ["no-price"]),  # needs the price
        ("cost_age", ["complete", "no-price"], ["no-cost"]),  # needs the cost
    ],
)
def test_items_missing_the_sort_key_are_not_ranked(sort_id: str, ranked: list[str], unrankable: list[str]) -> None:
    r, u = rank(ENTRIES, sort_named(sort_id))
    assert _names(r) == ranked
    assert _names(u) == unrankable


def test_the_age_sorts_put_the_oldest_first_and_an_unknown_time_before_it() -> None:
    valued = Valuation(price=10, manufacturing_cost=5)
    old, recent = datetime(2026, 3, 1), datetime(2026, 3, 9)
    entries = [Entry(1, "a", 1, valued, recent, old), Entry(2, "b", 1, valued, old, recent), Entry(3, "c", 1, valued)]

    assert _names(rank(entries, sort_named("price_age"))[0]) == ["c", "b", "a"]
    assert _names(rank(entries, sort_named("cost_age"))[0]) == ["c", "a", "b"]


def test_cost_per_xp_ranks_items_with_known_cost() -> None:
    r, u = rank(ENTRIES, sort_named("cost_per_xp"), user_level=20)
    assert set(_names(r)) == {"complete", "no-price"}
    assert _names(u) == ["no-cost"]


def test_profit_per_xp_excludes_incomplete_items() -> None:
    r, u = rank(ENTRIES, sort_named("profit_per_xp"), user_level=20)
    assert _names(r) == ["complete"]
    assert _names(u) == ["no-price", "no-cost"]


def test_xp_sorts_drop_items_outside_the_level_window_entirely() -> None:
    # window for level 40 is 16..40: every entry (levels 10-12) is outside, ranked or not
    assert rank(ENTRIES, sort_named("profit_per_xp"), user_level=40) == ([], [])


@pytest.mark.parametrize("level, inside", [(15, False), (16, True), (40, True), (41, False)])
def test_the_xp_window_reaches_24_levels_below_the_user(level: int, inside: bool) -> None:
    # both ends belong to the window: a level-40 manufacturer ranks items of levels 16 to 40
    assert in_xp_window(level, 40) is inside


def test_the_xp_sorts_reach_as_far_down_as_the_level_window_given() -> None:
    by_cost = sort_named("cost_per_xp")

    assert rank(ENTRIES, by_cost, user_level=40, window=27) == ([], [])  # 13 to 40
    ranked, unrankable = rank(ENTRIES, by_cost, user_level=40, window=30)  # 10 to 40

    assert set(_names(ranked)) == {"complete", "no-price"} and _names(unrankable) == ["no-cost"]
    assert in_xp_window(40, 40, 0) and not in_xp_window(39, 40, 0)


def test_xp_sorts_require_user_level() -> None:
    with pytest.raises(ValueError):
        rank(ENTRIES, sort_named("cost_per_xp"))


@pytest.mark.parametrize(
    "recipe, user, xp",
    [
        (1, 1, 20),  # at the manufacturer's level: 20 × level, what the next level needs
        (100, 100, 2000),
        (200, 200, 4000),
        (95, 100, 20 * 95 / (5**1.1 / 10 + 1)),
        (1, 25, 20 / (24**1.1 / 10 + 1)),  # about 4.7: an old recipe gives little
        (100, 200, 2000 / (100**1.1 / 10 + 1)),  # the last gap that still gives XP
        (99, 200, 0),  # past 100 levels below, nothing
    ],
)
def test_manufacturing_xp_follows_the_game_formula(recipe: int, user: int, xp: float) -> None:
    assert manufacturing_xp(recipe, user) == pytest.approx(xp)


def test_profit_per_xp_prefers_the_smaller_loss_for_each_xp() -> None:
    # Both lose 100 kamas; manufacturing the level-30 item gives far more XP to a level-30 manufacturer, so each XP costs less.
    loss = Valuation(price=0, manufacturing_cost=100)
    low, high = Entry(1, "low", 10, loss), Entry(2, "high", 30, loss)

    ranked, _ = rank([high, low], sort_named("profit_per_xp"), user_level=30)

    assert _names(ranked) == ["high", "low"]  # best first


@pytest.mark.parametrize("sort_id", ["cost_per_xp", "profit_per_xp"])
def test_an_item_whose_manufacturing_gives_no_xp_is_not_ranked_by_the_xp_sorts(sort_id: str) -> None:
    zero = Entry(4, "level-0", 0, Valuation(price=1000, manufacturing_cost=400))
    assert rank([zero], sort_named(sort_id), user_level=10) == ([], [zero])


def test_an_unknown_sort_is_refused() -> None:
    with pytest.raises(ValueError):
        sort_named("cheapest")


def test_every_sort_is_found_by_its_own_id() -> None:
    sorts = SORTS + COLUMN_ONLY_SORTS
    assert len({sort.id for sort in sorts}) == len(sorts)
    assert all(sort_named(sort.id) is sort for sort in sorts)


def test_the_item_sort_ignores_case_and_accents() -> None:
    names = ["bota", "Água", "Zarabatana", "Anel", "Écharpe", "Poção-Ácida", "Poção de Cura"]
    entries = [Entry(i, name, 1, Valuation(price=None, manufacturing_cost=None)) for i, name in enumerate(names)]

    ranked, _ = rank(entries, sort_named("item"))

    assert _names(ranked) == [
        "Água",
        "Anel",
        "bota",
        "Écharpe",
        "Poção-Ácida",
        "Poção de Cura",
        "Zarabatana",
    ]  # "acida" < "de cura"


def test_the_item_sort_puts_items_of_one_name_by_level_then_id() -> None:
    unknown = Valuation(price=None, manufacturing_cost=None)
    entries = [Entry(47, "Astuto", 100, unknown), Entry(46, "Astuto", 59, unknown), Entry(45, "Astuto", 100, unknown)]

    ranked, _ = rank(entries, sort_named("item"))

    assert [e.item for e in ranked] == [46, 45, 47]  # 59 before 100


def test_the_sort_box_offers_the_sorts_in_this_order() -> None:
    assert [sort.id for sort in SORTS] == [
        "profit",
        "level",
        "roi",
        "manufacturing_cost",
        "min_price_or_cost",
        "cost_per_xp",
        "profit_per_xp",
    ]
    assert [sort.id for sort in SORTS if sort.uses_xp] == ["cost_per_xp", "profit_per_xp"]
