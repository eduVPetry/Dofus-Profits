"""Terminal rendering (CLI layer): Rich markup strings for items and prices."""

from __future__ import annotations

from collections.abc import Sequence

from rich.markup import escape

from ..models.pricing import Valuation

ITEM_COLOR = "#00AAFF"
PROFIT_COLOR = "#00FF00"
LOSS_COLOR = "#FF0000"
INCOMPLETE_COLOR = "#FF8C00"
UNKNOWN = "desconhecido"
INCOMPLETE_HEADER = "========== Cálculo incompleto (fora da classificação) =========="
UNKNOWN_LEVEL_HEADER = "========== Nível desconhecido (fora da classificação e do filtro de nível) =========="


def format_kamas(value: int) -> str:
    """1234567 -> '1.234.567' (Brazilian thousands separator)."""
    return f"{value:,}".replace(",", ".")


def format_price(value: int | None) -> str:
    """A price in kamas with thousands separators, or the unknown marker."""
    return UNKNOWN if value is None else format_kamas(value)


def missing_inputs(valuation: Valuation) -> list[str]:
    """Human-readable list of what is missing for a complete calculation. An ingredient whose
    price is missing is listed by its name alone: "faltando: Aveia, Menta selvagem"."""
    missing: list[str] = []
    if valuation.sell_price is None:
        missing.append("preço de venda")
    if valuation.recipe_unknown:
        missing.append("receita")
    missing.extend(valuation.missing_ingredients)
    return missing


def render_item(name: str, level: int | None, valuation: Valuation) -> str:
    """One item as the terminal shows it: level, prices, profit and ROI, or what is missing."""
    # escape() keeps names that look like Rich tags (e.g. "bold") visible instead of styling the text
    title = f"[{ITEM_COLOR}]{escape(f'[{name}]')}[/{ITEM_COLOR}] (Nível {UNKNOWN if level is None else level})"
    lines = [
        title,
        f"Preço de Venda: {format_price(valuation.sell_price)}",
        f"Custo de Craft: {format_price(valuation.craft_cost)}",
    ]
    profit = valuation.profit
    if profit is None:
        lines.append(
            f"Lucro: [{INCOMPLETE_COLOR}]cálculo incompleto[/{INCOMPLETE_COLOR}] "
            f"(faltando: {escape(', '.join(missing_inputs(valuation)))})"
        )
    else:
        color = PROFIT_COLOR if profit > 0 else LOSS_COLOR
        roi = valuation.roi
        roi_str = f" (ROI: {roi:.2f}%)" if roi is not None else ""
        lines.append(f"Lucro: [{color}]{format_kamas(profit)}[/{color}] Kamas{roi_str}")
    return "\n".join(lines)


def render_items(rows: Sequence[tuple[str, int | None, Valuation]]) -> str:
    """Several items, one block each."""
    return "\n\n".join(render_item(name, level, valuation) for name, level, valuation in rows)


def render_ranking(
    ranked: Sequence[tuple[str, int | None, Valuation]],
    unrankable: Sequence[tuple[str, int | None, Valuation]],
    unknown_level: Sequence[tuple[str, int | None, Valuation]] = (),
) -> str:
    """Ranked items, then the items that cannot be ranked by the chosen sort (they lack a value it needs),
    then the items whose level is unknown (no level filter or level-based sort can place them)."""
    parts = [render_items(ranked)] if ranked else []
    if unrankable:
        parts.append(f"{INCOMPLETE_HEADER}\n\n{render_items(unrankable)}")
    if unknown_level:
        parts.append(f"{UNKNOWN_LEVEL_HEADER}\n\n{render_items(unknown_level)}")
    return "\n\n".join(parts)
