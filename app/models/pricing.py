"""The money rules. Pure functions: no file I/O, no formatting.

* An unknown price is ``None``, never 0. A valuation that lacks any input is
  *incomplete*: it lists what is missing and has no manufacturing cost, profit or ROI that
  could be mistaken for a real result.
* Only a positive integer is a price. A 0, a negative OCR sentinel or a wrong type are all "unknown".
* A manufacturable ingredient costs the cheaper of its price and its own manufacturing cost (worked out by
  ``Profession``); the valuation names the ingredients counted at their manufacturing cost.
* Profit is computed on net revenue: the sale price minus the market's sale tax (2 %
  unless the player sets another), rounded *up* to a whole kama, so profit is never overstated. The tax does not apply
  to the ingredients' purchase cost.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

SALE_TAX_PERCENT = 2  # the game's; the player can set another (Settings)


def sale_tax(price: int, percent: int = SALE_TAX_PERCENT) -> int:
    """``percent`` % of ``price``, rounded up to a whole kama, so profit is never overstated."""
    if price < 0:
        raise ValueError(f"sale price cannot be negative: {price}")
    return -(-price * percent // 100)


def net_revenue(price: int, percent: int = SALE_TAX_PERCENT) -> int:
    """What the seller receives: the price minus the sale tax."""
    return price - sale_tax(price, percent)


def known_price(value: object) -> int | None:
    """Return ``value`` if it is a valid price (a positive integer), else ``None``."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def parse_timestamp(value: object) -> datetime | None:
    """The time stored in a record, or None when it is absent or not an ISO date-time."""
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
    """Manufacturing cost and profit of one item. Unknown inputs are explicit, never zero."""

    price: int | None
    manufacturing_cost: int | None
    missing_ingredients: tuple[str, ...] = ()
    recipe_unknown: bool = False
    manufactured_ingredients: tuple[str, ...] = ()  # counted at their own manufacturing cost, cheaper than buying them
    tax_percent: int = SALE_TAX_PERCENT  # the sale tax the profit is computed with

    @property
    def complete(self) -> bool:
        """True when both the price and the manufacturing cost are known."""
        return self.price is not None and self.manufacturing_cost is not None

    @property
    def sale_tax(self) -> int | None:
        """The market's tax on the price, or None while the price is unknown."""
        return None if self.price is None else sale_tax(self.price, self.tax_percent)

    @property
    def profit(self) -> int | None:
        """Net revenue minus manufacturing cost, or None while either is unknown."""
        if self.price is None or self.manufacturing_cost is None:
            return None
        return net_revenue(self.price, self.tax_percent) - self.manufacturing_cost

    @property
    def roi(self) -> float | None:
        """Profit as a percentage of manufacturing cost. 0.0 for a zero manufacturing cost (previous behaviour)."""
        profit = self.profit
        if profit is None or self.manufacturing_cost is None:
            return None
        return 100 * profit / self.manufacturing_cost if self.manufacturing_cost > 0 else 0.0


def value_item[K](
    recipe: Mapping[K, int] | None,
    ingredient_price: Callable[[K], int | None],
    price: int | None,
    *,
    name: Callable[[K], str] = str,
    manufactured: Collection[K] = (),
    tax_percent: int = SALE_TAX_PERCENT,
) -> Valuation:
    """Value one item from its recipe (ingredient -> quantity), ingredient prices and sale price.
    ``name`` is how an ingredient is shown (an item id, by its name). ``manufactured`` are the
    ingredients whose price is their own manufacturing cost rather than what they are bought for.

    An absent or empty recipe means the manufacturing cost is unknown.
    """
    if not recipe:
        return Valuation(price=price, manufacturing_cost=None, recipe_unknown=True, tax_percent=tax_percent)

    prices = {ingredient: ingredient_price(ingredient) for ingredient in recipe}
    missing = tuple(sorted(name(ingredient) for ingredient, unit_price in prices.items() if unit_price is None))
    if missing:
        return Valuation(price=price, manufacturing_cost=None, missing_ingredients=missing, tax_percent=tax_percent)

    manufacturing_cost = sum(
        qty * unit_price for ingredient, qty in recipe.items() if (unit_price := prices[ingredient]) is not None
    )
    made = tuple(sorted(name(ingredient) for ingredient in recipe if ingredient in manufactured))
    return Valuation(
        price=price, manufacturing_cost=manufacturing_cost, manufactured_ingredients=made, tax_percent=tax_percent
    )
