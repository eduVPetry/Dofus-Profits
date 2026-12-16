"""How the window words prices, names and what a calculation lacks."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.models import clock, i18n
from app.models.numbers import format_kamas
from app.models.pricing import Valuation, value_item
from app.views.texts import (
    bracketed,
    format_age,
    format_moment,
    format_price,
    item_line,
    manufactured_inputs,
    missing_inputs,
    price_example,
)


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


@pytest.mark.parametrize(
    ("ago", "shown"),
    [(-3, "0 min"), (0.99, "59 min"), (1, "1 h"), (47.9, "47 h"), (48, "2 d"), (24 * 12.5, "12 d")],
)
def test_an_age_is_said_in_whole_units(monkeypatch: pytest.MonkeyPatch, ago: float, shown: str) -> None:
    now = datetime(2026, 3, 10, 12)
    monkeypatch.setattr(clock, "now", lambda: now)
    assert format_age(now - timedelta(hours=ago)) == shown


def test_a_date_is_written_as_the_interface_language_does() -> None:
    seen = datetime(2026, 3, 25, 15, 4)
    texts = set()
    for language in ("en", "de"):
        i18n.set_language(language)
        texts.add(format_moment(seen))
    i18n.set_language("en")
    assert len(texts) == 2 and all("25" in text and "04" in text for text in texts)
