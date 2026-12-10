"""The ranking's seven sort orders, pinned: a change to any of them must be deliberate.

The data is chosen so that every sort produces a different order. It is also
chosen so that the 2% sale tax does not change any order.
"""

from __future__ import annotations

import pytest
from flow_harness import SERVER, App, ts

from app.models.game_items import GameItems
from app.models.profession import Profession
from app.models.ranking import sort_by_number

# name: (level, sell price, craft cost). All ingredients are Ferro at 1 kama.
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
    app.write_items("smith", {n: {"sell_price": sell, "time_updated": ts(1)} for n, (_, sell, _) in ITEMS.items()})
    return app


def _names(sort: int, *, levels: tuple[int, int] | None = None, user_level: int | None = None) -> list[str]:
    """The names ranked by sort ``sort``, best last."""
    smith = Profession.load(SERVER, "smith", GameItems.load("pt"))
    return [row.name for row in smith.ranking(sort_by_number(sort), levels=levels, user_level=user_level).ranked]


FULL = (1, 200)


@pytest.mark.parametrize(
    "sort, levels, user_level, expected",
    [
        (1, FULL, None, ["C", "B", "A", "D"]),  # profit, ascending (best last)
        (2, FULL, None, ["A", "B", "D", "C"]),  # level, ascending
        (3, FULL, None, ["C", "B", "D", "A"]),  # ROI, ascending
        (4, FULL, None, ["D", "C", "B", "A"]),  # craft cost, descending
        (5, FULL, None, ["D", "A", "B", "C"]),  # min(sell, cost), descending
        # XP sorts take the user's profession level (30) instead of a level range.
        (6, None, 30, ["A", "D", "B", "C"]),  # cost / XP, descending
        # C loses more than B, but less for each XP it gives: profit / XP ranks it above B.
        (7, None, 30, ["B", "C", "D", "A"]),  # profit / XP, ascending
    ],
)
def test_sort_order(
    app: App, sort: int, levels: tuple[int, int] | None, user_level: int | None, expected: list[str]
) -> None:
    assert _names(sort, levels=levels, user_level=user_level) == expected


def test_level_range_filters_items(app: App) -> None:
    assert _names(2, levels=(15, 25)) == ["B", "D"]


def test_xp_sort_keeps_only_the_last_25_levels(app: App) -> None:
    # user level 45 -> window 21..45: A (10) and B (20) drop out
    assert set(_names(6, user_level=45)) == {"C", "D"}
