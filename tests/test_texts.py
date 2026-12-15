"""How the window words prices, names and what a calculation lacks."""

from __future__ import annotations

from app.models.numbers import format_kamas
from app.models.pricing import Valuation, value_item
from app.views.texts import bracketed, format_price, item_line, manufactured_inputs, missing_inputs, price_example


def test_format_kamas_uses_dot_thousands() -> None:
    assert format_kamas(1_234_567) == "1,234,567\u00a0₭"
    assert format_kamas(-1500) == "-1,500\u00a0₭"
    assert format_price(None) == "unknown"


def test_missing_ingredients_are_listed_by_name_alone() -> None:
    # "missing: [Aveia], [Menta selvagem]", not "price of Aveia, price of Menta selvagem"
    v = value_item({"Aveia": 1, "Menta selvagem": 2, "Ferro": 1}, {"Ferro": 10}.get, price=None)
    assert missing_inputs(v) == ["price", "[Aveia]", "[Menta selvagem]"]


def test_unknown_recipe_is_reported() -> None:
    assert missing_inputs(value_item(None, lambda name: None, price=900)) == ["recipe"]


def test_ingredients_counted_as_manufactured_are_named() -> None:
    v = Valuation(price=2000, manufacturing_cost=500, manufactured_ingredients=("Minor Locker",))

    assert manufactured_inputs(v) == "Manufacturing, not buying: [Minor Locker]"
    assert manufactured_inputs(Valuation(price=2000, manufacturing_cost=500)) == ""


def test_names_are_bracketed() -> None:
    assert bracketed("Espada") == "[Espada]"
    assert item_line("Price", "Espada") == "Price of [Espada]"


def test_a_valid_price_is_shown_plain_and_grouped() -> None:
    assert price_example() == "1500 or 1,500"
