"""How the window words prices, names and what a calculation lacks."""

from __future__ import annotations

from app.models.numbers import format_kamas
from app.models.pricing import Valuation, value_item
from app.views.texts import bracketed, crafted_inputs, format_price, item_line, missing_inputs, price_example


def test_format_kamas_uses_dot_thousands() -> None:
    assert format_kamas(1_234_567) == "1,234,567\u00a0₭"
    assert format_kamas(-1500) == "-1,500\u00a0₭"
    assert format_price(None) == "unknown"


def test_missing_ingredients_are_listed_by_name_alone() -> None:
    # "missing: [Aveia], [Menta selvagem]", not "price of Aveia, price of Menta selvagem"
    v = value_item({"Aveia": 1, "Menta selvagem": 2, "Ferro": 1}, {"Ferro": 10}.get, sell_price=None)
    assert missing_inputs(v) == ["sell price", "[Aveia]", "[Menta selvagem]"]


def test_unknown_recipe_is_reported() -> None:
    assert missing_inputs(value_item(None, lambda name: None, sell_price=900)) == ["recipe"]


def test_ingredients_counted_as_crafted_are_named() -> None:
    v = Valuation(sell_price=2000, craft_cost=500, crafted_ingredients=("Minor Locker",))

    assert crafted_inputs(v) == "Crafting, not buying: [Minor Locker]"
    assert crafted_inputs(Valuation(sell_price=2000, craft_cost=500)) == ""


def test_names_are_bracketed() -> None:
    assert bracketed("Espada") == "[Espada]"
    assert item_line("Sell price", "Espada") == "Sell price of [Espada]"


def test_a_valid_price_is_shown_plain_and_grouped() -> None:
    assert price_example() == "1500 or 1,500"
