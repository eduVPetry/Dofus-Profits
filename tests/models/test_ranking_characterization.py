"""The ranking's seven sort orders, pinned: a change to any of them must be deliberate.

The data is chosen so that every sort produces a different order. It is also
chosen so that the 2% sale tax does not change any order.
"""

from __future__ import annotations

import pytest
from fakes import SERVER, App, ts

from app.models.game_items import GameItems
from app.models.profession import Profession
from app.models.ranking import sort_named

# name: (level, price, manufacturing cost). All ingredients are Ferro at 1 kama.
ITEMS = {
    "A": (10, 1000, 400),  # profit  600, ROI 150 %
    "B": (20, 350, 450),  # profit -107, ROI -24 %
    "C": (30, 300, 600),  # profit -300, ROI -50 %
    "D": (25, 2000, 1000),  # profit 1000, ROI 100 %
}


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with items chosen so that every sort gives a different order."""
    app = App(monkeypatch)
    app.write_recipes("smith", {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()})
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(1)}})
    app.write_items("smith", {n: {"price": price, "time_updated": ts(1)} for n, (_, price, _) in ITEMS.items()})
    return app


def _names(sort: str, *, levels: tuple[int, int] | None = None, user_level: int | None = None) -> list[str]:
    """The names ranked by the sort with id ``sort``, best first."""
    smith = Profession.load(SERVER, "smith", GameItems.load("pt"))
    return [row.name for row in smith.ranking(sort_named(sort), levels=levels, user_level=user_level).ranked]


FULL = (1, 200)


@pytest.mark.parametrize(
    "sort, levels, user_level, expected",
    [
        ("profit", FULL, None, ["D", "A", "B", "C"]),  # the highest first
        ("level", FULL, None, ["C", "D", "B", "A"]),  # the highest first
        ("roi", FULL, None, ["A", "D", "B", "C"]),  # the highest first
        ("manufacturing_cost", FULL, None, ["A", "B", "C", "D"]),  # the cheapest first
        ("min_price_or_cost", FULL, None, ["C", "B", "A", "D"]),  # the lowest first
        # XP sorts take the user's profession level (30) instead of a level range.
        ("cost_per_xp", None, 30, ["C", "B", "D", "A"]),  # the cheapest XP first
        # C loses more than B, but less for each XP it gives: profit / XP ranks it above B.
        ("profit_per_xp", None, 30, ["A", "D", "C", "B"]),  # the highest first
    ],
)
def test_sort_order(
    app: App, sort: str, levels: tuple[int, int] | None, user_level: int | None, expected: list[str]
) -> None:
    assert _names(sort, levels=levels, user_level=user_level) == expected


def test_level_range_filters_items(app: App) -> None:
    assert _names("level", levels=(15, 25)) == ["D", "B"]


def test_xp_sort_keeps_only_the_last_25_levels(app: App) -> None:
    # user level 45 -> window 21..45: A (10) and B (20) drop out
    assert set(_names("cost_per_xp", user_level=45)) == {"C", "D"}
