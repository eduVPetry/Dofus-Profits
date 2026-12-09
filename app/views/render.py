"""Terminal rendering (CLI layer): Rich markup strings for items and prices."""

from __future__ import annotations

from collections.abc import Sequence

from rich.markup import escape

from ..models.i18n import N_, _
from ..models.numbers import format_decimal, format_kamas
from ..models.pricing import Valuation
from ..models.profession import Row

ITEM_COLOR = "#00AAFF"
PROFIT_COLOR = "#00FF00"
LOSS_COLOR = "#FF0000"
INCOMPLETE_COLOR = "#FF8C00"
UNKNOWN = N_("desconhecido")  # a price or level not known; shown as _(UNKNOWN)
INCOMPLETE_HEADER = N_("========== Cálculo incompleto (fora da classificação) ==========")
UNKNOWN_LEVEL_HEADER = N_("========== Nível desconhecido (fora da classificação e do filtro de nível) ==========")


def bracketed(name: str) -> str:
    """An item's or resource's name as both interfaces show it: "[Espada]"."""
    return f"[{name}]"


def format_price(value: int | None) -> str:
    """A price in kamas with thousands separators, or the unknown marker."""
    return _(UNKNOWN) if value is None else format_kamas(value)


def missing_inputs(valuation: Valuation) -> list[str]:
    """Human-readable list of what is missing for a complete calculation. An ingredient whose
    price is missing is listed by its name alone, in brackets: "faltando: [Aveia], [Menta selvagem]"."""
    missing: list[str] = []
    if valuation.sell_price is None:
        missing.append(_("preço de venda"))
    if valuation.recipe_unknown:
        missing.append(_("receita"))
    missing.extend(bracketed(name) for name in valuation.missing_ingredients)
    return missing


def render_item(name: str, level: int | None, valuation: Valuation) -> str:
    """One item as the terminal shows it: level, prices, profit and ROI, or what is missing."""
    # escape() keeps names that look like Rich tags (e.g. "bold") visible instead of styling the text
    shown_level = _(UNKNOWN) if level is None else level
    title = f"[{ITEM_COLOR}]{escape(f'[{name}]')}[/{ITEM_COLOR}] " + _("(Nível {level})").format(level=shown_level)
    lines = [
        title,
        _("Preço de Venda: {price}").format(price=format_price(valuation.sell_price)),
        _("Custo de Craft: {price}").format(price=format_price(valuation.craft_cost)),
    ]
    profit = valuation.profit
    if profit is None:
        incomplete = f"[{INCOMPLETE_COLOR}]{escape(_('cálculo incompleto'))}[/{INCOMPLETE_COLOR}]"
        lines.append(
            _("Lucro: {incomplete} (faltando: {missing})").format(
                incomplete=incomplete, missing=escape(", ".join(missing_inputs(valuation)))
            )
        )
    else:
        color = PROFIT_COLOR if profit > 0 else LOSS_COLOR
        roi = valuation.roi
        amount = f"[{color}]{format_kamas(profit)}[/{color}]"
        if roi is None:
            lines.append(_("Lucro: {profit} Kamas").format(profit=amount))
        else:
            lines.append(_("Lucro: {profit} Kamas (ROI: {roi}%)").format(profit=amount, roi=format_decimal(roi, 2)))
    return "\n".join(lines)


def render_items(rows: Sequence[Row]) -> str:
    """Several items, one block each."""
    return "\n\n".join(render_item(row.name, row.level, row.valuation) for row in rows)


def render_ranking(ranked: Sequence[Row], unrankable: Sequence[Row], unknown_level: Sequence[Row] = ()) -> str:
    """Ranked items, then the items that cannot be ranked by the chosen sort (they lack a value it needs),
    then the items whose level is unknown (no level filter or level-based sort can place them)."""
    parts = [render_items(ranked)] if ranked else []
    if unrankable:
        parts.append(f"{_(INCOMPLETE_HEADER)}\n\n{render_items(unrankable)}")
    if unknown_level:
        parts.append(f"{_(UNKNOWN_LEVEL_HEADER)}\n\n{render_items(unknown_level)}")
    return "\n\n".join(parts)
