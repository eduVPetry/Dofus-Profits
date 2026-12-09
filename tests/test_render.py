"""How the terminal shows an item: prices, profit, and what is missing."""

from __future__ import annotations

from rich.console import Console

from app.models.numbers import format_kamas
from app.models.pricing import Valuation, value_item
from app.models.profession import Row
from app.views.render import format_price, missing_inputs, render_item, render_items, render_ranking


def _row(name: str, level: int | None, valuation: Valuation) -> Row:
    """An item's row, by the name it is shown with: the terminal shows no id."""
    return Row(1, name, level, valuation)


def _plain(markup: str) -> str:
    """The text Rich prints for ``markup``, without colours."""
    console = Console(width=200, color_system=None, highlight=False)
    with console.capture() as capture:
        console.print(markup)
    return capture.get()


def test_format_kamas_uses_dot_thousands() -> None:
    assert format_kamas(1_234_567) == "1.234.567"
    assert format_kamas(-1500) == "-1.500"
    assert format_price(None) == "desconhecido"


def test_complete_item_block() -> None:
    v = Valuation(sell_price=2000, craft_cost=500)  # profit 2000 - 40 - 500 = 1460

    s = render_item("pocao", 10, v)

    assert "pocao" in s
    assert "Nível 10" in s
    assert "Preço de Venda: 2.000" in s
    assert "Custo de Craft: 500" in s
    assert "Lucro: [#00FF00]1.460[/#00FF00] Kamas (ROI: 292,00%)" in s


def test_loss_is_red() -> None:
    assert "Lucro: [#FF0000]-110[/#FF0000]" in render_item("x", 1, Valuation(sell_price=500, craft_cost=600))


def test_breaking_even_is_not_shown_as_a_profit() -> None:
    # 100 - 2 (tax) - 98 = 0 is red; one kama more is green
    assert "Lucro: [#FF0000]0[/#FF0000]" in render_item("x", 1, Valuation(sell_price=100, craft_cost=98))
    assert "Lucro: [#00FF00]1[/#00FF00]" in render_item("x", 1, Valuation(sell_price=100, craft_cost=97))


def test_incomplete_item_lists_every_missing_input() -> None:
    v = value_item({"Ferro": 1, "Couro": 2}, {"Ferro": 10}.get, sell_price=None)

    s = _plain(render_item("Espada", 10, v))

    assert "Preço de Venda: desconhecido" in s
    assert "Custo de Craft: desconhecido" in s
    assert "Lucro: cálculo incompleto (faltando: preço de venda, [Couro])" in s
    assert "Kamas" not in s  # no number presented as a profit


def test_missing_ingredients_are_listed_by_name_alone() -> None:
    # "faltando: [Aveia], [Menta selvagem]", not "preço de Aveia, preço de Menta selvagem".
    # The window's "Faltando" column shows the same list.
    v = value_item({"Aveia": 1, "Menta selvagem": 2, "Ferro": 1}, {"Ferro": 10}.get, sell_price=None)
    assert missing_inputs(v) == ["preço de venda", "[Aveia]", "[Menta selvagem]"]


def test_unknown_recipe_is_reported() -> None:
    s = _plain(render_item("Lança", None, value_item(None, lambda name: None, sell_price=900)))
    assert "faltando: receita" in s
    assert "(Nível desconhecido)" in s


def test_names_that_look_like_markup_stay_visible() -> None:
    # "bold" must not be swallowed as a Rich style tag
    assert _plain(render_item("bold", 1, Valuation(sell_price=10, craft_cost=1))).startswith("[bold] (Nível 1)")


def test_multiple_items_are_separated_by_a_blank_line() -> None:
    v = Valuation(sell_price=10, craft_cost=1)
    assert render_items([_row("a", 1, v), _row("b", 2, v)]) == render_item("a", 1, v) + "\n\n" + render_item("b", 2, v)


def test_with_nothing_ranked_the_listing_starts_with_the_incomplete_block() -> None:
    incomplete = [_row("b", 1, Valuation(None, 1))]
    assert render_ranking([], incomplete) == "========== Cálculo incompleto (fora da classificação) ==========\n\n" + (
        render_items(incomplete)
    )


def test_ranking_puts_unrankable_items_in_a_separate_block() -> None:
    complete = Valuation(sell_price=10, craft_cost=1)
    incomplete = Valuation(sell_price=None, craft_cost=1)

    s = render_ranking([_row("a", 1, complete)], [_row("b", 1, incomplete)])

    head, _, tail = s.partition("Cálculo incompleto")
    assert "a" in head and "[b]" not in head
    assert "[b]" in tail


def test_ranking_without_unrankable_items_has_no_header() -> None:
    s = render_ranking([_row("a", 1, Valuation(10, 1))], [])
    assert "Cálculo incompleto" not in s
    assert "Nível desconhecido" not in s


def test_unknown_level_items_come_last_in_their_own_block() -> None:
    v = Valuation(10, 1)
    s = render_ranking([_row("a", 1, v)], [_row("b", 1, Valuation(None, 1))], [_row("c", None, v)])
    assert (
        s.index("[a]") < s.index("Cálculo incompleto") < s.index("[b]") < s.index("Nível desconhecido") < s.index("[c]")
    )
