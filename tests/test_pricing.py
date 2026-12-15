"""The money rules: the sale tax, unknown prices, freshness, valuations."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.models.pricing import (
    SALE_TAX_PERCENT,
    Valuation,
    is_fresh,
    known_price,
    net_revenue,
    parse_timestamp,
    sale_tax,
    value_item,
)

NOW = datetime(2025, 1, 1, 12, 0, 0)


# ---------------------------------------------------------------- sale tax
def test_tax_rate_is_two_percent() -> None:
    assert SALE_TAX_PERCENT == 2


@pytest.mark.parametrize(
    "price, tax",
    [
        (0, 0),
        (1, 1),  # 0.02 rounds up
        (49, 1),  # 0.98
        (50, 1),  # exactly 1
        (51, 2),  # 1.02
        (99, 2),  # 1.98
        (100, 2),
        (101, 3),  # 2.02
        (1000, 20),
        (1_234_567, 24_692),  # 24691.34
    ],
)
def test_sale_tax_rounds_up_to_whole_kamas(price: int, tax: int) -> None:
    assert sale_tax(price) == tax
    assert net_revenue(price) == price - tax


def test_sale_tax_rejects_negative_price() -> None:
    with pytest.raises(ValueError):
        sale_tax(-1)


# ---------------------------------------------------------------- unknown prices
@pytest.mark.parametrize("value", [1, 9, 10, 1_000_000])
def test_positive_integers_are_prices(value: int) -> None:
    assert known_price(value) == value


@pytest.mark.parametrize(
    "value",
    [None, 0, -1, True, False, 1.5, "100", {}],
    ids=["absent", "zero", "ocr-sentinel", "true", "false", "float", "str", "dict"],
)
def test_everything_else_is_unknown(value: object) -> None:
    # The market does not accept a 0-kama listing
    assert known_price(value) is None


# ---------------------------------------------------------------- freshness
def test_is_fresh_with_no_timestamp() -> None:
    assert is_fresh(None, 5, NOW) is False


def test_is_fresh_within_threshold() -> None:
    assert is_fresh(NOW - timedelta(hours=2), 3, NOW) is True


def test_is_stale_past_threshold() -> None:
    assert is_fresh(NOW - timedelta(hours=5), 3, NOW) is False


def test_threshold_boundary_is_stale() -> None:
    assert is_fresh(NOW - timedelta(hours=24), 24, NOW) is False


@pytest.mark.parametrize("value", [None, "", "ontem", 5])
def test_unparseable_timestamps_are_none(value: object) -> None:
    assert parse_timestamp(value) is None


def test_iso_timestamps_parse() -> None:
    assert parse_timestamp("2026-03-29T13:06:46.355855") == datetime(2026, 3, 29, 13, 6, 46, 355855)


# ---------------------------------------------------------------- valuations
PRICES = {"Ferro": 200, "Madeira": 100}


def test_complete_valuation() -> None:
    v = value_item({"Madeira": 2, "Ferro": 1}, PRICES.get, price=700)

    assert v.complete
    assert v.manufacturing_cost == 400
    assert v.sale_tax == 14
    assert v.profit == 700 - 14 - 400
    assert v.roi == pytest.approx(100 * 286 / 400)


def test_loss_making_item_is_complete_with_negative_profit() -> None:
    v = value_item({"Ferro": 3}, PRICES.get, price=500)
    assert v.complete
    assert v.profit == 500 - 10 - 600


def test_missing_ingredient_price_makes_valuation_incomplete() -> None:
    v = value_item({"Ferro": 5, "Madeira": 2, "Couro": 1, "Ágata": 1}, PRICES.get, price=1000)

    assert not v.complete
    assert v.missing_ingredients == ("Couro", "Ágata")  # sorted, deterministic
    assert v.price == 1000  # still shown
    assert v.manufacturing_cost is None  # never a partial sum such as 5*100 + 2*0, which would look like a real cost
    assert v.profit is None
    assert v.roi is None


def test_missing_price_makes_valuation_incomplete() -> None:
    v = value_item({"Ferro": 1}, PRICES.get, price=None)

    assert not v.complete
    assert v.manufacturing_cost == 200  # the manufacturing cost itself is complete
    assert v.sale_tax is None
    assert v.profit is None
    assert v.roi is None


@pytest.mark.parametrize("recipe", [None, {}])
def test_unknown_recipe_makes_valuation_incomplete(recipe: dict[str, int] | None) -> None:
    v = value_item(recipe, PRICES.get, price=1000)
    assert v.recipe_unknown
    assert v.manufacturing_cost is None
    assert v.profit is None


def test_zero_manufacturing_cost_keeps_previous_roi_guard() -> None:
    v = Valuation(price=100, manufacturing_cost=0)
    assert v.roi == 0.0


def test_ingredients_counted_at_their_manufacturing_cost_are_named() -> None:
    v = value_item({"Ferro": 1, "Madeira": 2}, PRICES.get, price=1000, manufactured={"Ferro", "Prata"})

    assert v.manufacturing_cost == 400
    assert v.manufactured_ingredients == ("Ferro",)  # only those of the recipe


def test_an_incomplete_valuation_names_no_manufactured_ingredient() -> None:
    v = value_item({"Ferro": 1, "Prata": 1}, PRICES.get, price=1000, manufactured={"Ferro"})
    assert v.manufacturing_cost is None and v.manufactured_ingredients == ()


def test_the_profit_uses_the_tax_given() -> None:
    v = value_item({"Ferro": 1}, PRICES.get, price=1000, tax_percent=5)
    assert v.sale_tax == 50 and v.profit == 950 - PRICES["Ferro"]
