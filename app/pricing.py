"""Pricing rules (domain). Pure functions: no file I/O, no terminal formatting.

Business rules implemented here:

* Q-01 — an unknown price is ``None``, never 0. A valuation that lacks any
  input is *incomplete*: it lists what is missing and has no craft cost,
  profit or ROI that could be mistaken for a real result.
* D-2 / D-8 — only a positive integer is a price. A stored 0 (legacy OCR
  failure), a negative OCR sentinel or a wrong type are all "unknown".
* Q-03 / D-1 — profit is computed on net revenue: the sale price minus a
  2 % sale tax, rounded *up* to a whole kama. The tax does not apply to the
  ingredients' purchase cost.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

SALE_TAX_PERCENT = 2


def sale_tax(sell_price: int) -> int:
    """2 % of ``sell_price``, rounded up to a whole kama (D-1)."""
    if sell_price < 0:
        raise ValueError(f"sale price cannot be negative: {sell_price}")
    return -(-sell_price * SALE_TAX_PERCENT // 100)


def net_revenue(sell_price: int) -> int:
    return sell_price - sale_tax(sell_price)


def known_price(value: object) -> int | None:
    """Return ``value`` if it is a valid price (a positive integer), else ``None``."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def is_fresh(timestamp: datetime | None, threshold_hours: int, now: datetime) -> bool:
    """True if ``timestamp`` is less than ``threshold_hours`` before ``now`` (the boundary is stale)."""
    if timestamp is None:
        return False
    return (now - timestamp) < timedelta(hours=threshold_hours)


@dataclass(frozen=True)
class Valuation:
    """Craft cost and profit of one item. Unknown inputs are explicit, never zero."""

    sell_price: int | None
    craft_cost: int | None
    missing_ingredients: tuple[str, ...] = ()
    recipe_unknown: bool = False

    @property
    def complete(self) -> bool:
        return self.sell_price is not None and self.craft_cost is not None

    @property
    def sale_tax(self) -> int | None:
        return None if self.sell_price is None else sale_tax(self.sell_price)

    @property
    def profit(self) -> int | None:
        if self.sell_price is None or self.craft_cost is None:
            return None
        return net_revenue(self.sell_price) - self.craft_cost

    @property
    def roi(self) -> float | None:
        """Profit as a percentage of craft cost. 0.0 for a zero craft cost (previous behaviour)."""
        profit = self.profit
        if profit is None or self.craft_cost is None:
            return None
        return 100 * profit / self.craft_cost if self.craft_cost > 0 else 0.0


def value_item(
    recipe: Mapping[str, int] | None,
    ingredient_price: Callable[[str], int | None],
    sell_price: int | None,
) -> Valuation:
    """Value one item from its recipe, ingredient prices and sale price.

    An absent or empty recipe means the craft cost is unknown.
    """
    if not recipe:
        return Valuation(sell_price=sell_price, craft_cost=None, recipe_unknown=True)

    prices = {name: ingredient_price(name) for name in recipe}
    missing = tuple(sorted(name for name, price in prices.items() if price is None))
    if missing:
        return Valuation(sell_price=sell_price, craft_cost=None, missing_ingredients=missing)

    craft_cost = sum(qty * price for name, qty in recipe.items() if (price := prices[name]) is not None)
    return Valuation(sell_price=sell_price, craft_cost=craft_cost)
