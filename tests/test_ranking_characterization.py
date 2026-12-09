"""The ranking's seven sort orders, pinned: a change to any of them must be deliberate.

The data is chosen so that every sort produces a different order. It is also
chosen so that the 2% sale tax does not change any order.
"""

from __future__ import annotations

import pytest
from flow_harness import App, parse_items, ts

from app.views import terminal_options

# name: (level, sell price, craft cost). All ingredients are Ferro at 1 kama.
ITEMS = {
    "A": (10, 1000, 400),  # profit  600, ROI 150 %
    "B": (20, 500, 450),  # profit   50, ROI  11 %
    "C": (30, 300, 600),  # profit -300, ROI -50 %
    "D": (25, 2000, 1000),  # profit 1000, ROI 100 %
}


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> App:
    """The test server with items chosen so that every sort gives a different order."""
    app = App(monkeypatch)
    app.write_recipes("ferreiro", {n: {"level": lvl, "recipe": {"Ferro": cost}} for n, (lvl, _, cost) in ITEMS.items()})
    app.write_resources({"Ferro": {"price": 1, "time_updated": ts(1)}})
    # Stored records as the current code writes them (derived fields included)
    app.write_items(
        "ferreiro",
        {
            n: {
                "sell_price": sell,
                "craft_cost": cost,
                "profit": sell - cost,
                "roi": 100 * (sell - cost) / cost,
                "time_updated": ts(1),
            }
            for n, (_, sell, cost) in ITEMS.items()
        },
    )
    return app


@pytest.mark.parametrize(
    "sort_option, extra, expected",
    [
        ("1", "1-200", ["C", "B", "A", "D"]),  # profit, ascending (best last)
        ("2", "1-200", ["A", "B", "D", "C"]),  # level, ascending
        ("3", "1-200", ["C", "B", "D", "A"]),  # ROI, ascending
        ("4", "1-200", ["D", "C", "B", "A"]),  # craft cost, descending
        ("5", "1-200", ["D", "B", "A", "C"]),  # min(sell, cost), descending
        # XP sorts take the user's profession level (30) instead of a level range.
        ("6", "30", ["A", "D", "B", "C"]),  # cost / XP, descending
        ("7", "30", ["C", "B", "A", "D"]),  # profit * XP, ascending
    ],
)
def test_option2_sort_order(app: App, sort_option: str, extra: str, expected: list[str]) -> None:
    app.run(terminal_options.option2, ["1", sort_option, extra])

    assert list(parse_items(app.displayed[-1])) == expected


def test_option2_level_range_filters_items(app: App) -> None:
    app.run(terminal_options.option2, ["1", "2", "15-25"])
    assert list(parse_items(app.displayed[-1])) == ["B", "D"]


def test_option2_xp_sort_keeps_only_the_last_25_levels(app: App) -> None:
    # user level 45 -> window 21..45: A (10) and B (20) drop out
    app.run(terminal_options.option2, ["1", "6", "45"])
    assert set(parse_items(app.displayed[-1])) == {"C", "D"}
