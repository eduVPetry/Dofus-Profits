"""How the window words prices, names and what a calculation lacks, wherever it shows them."""

from __future__ import annotations

from ..models.i18n import N_, _
from ..models.numbers import format_kamas, group_thousands
from ..models.pricing import Valuation

UNKNOWN = N_("unknown")  # a price or level not known; shown as _(UNKNOWN)
SUSPICIOUS_TEXT = N_("suspicious reading (the price is too low or inconsistent to trust)")


def bracketed(name: str) -> str:
    """An item's or resource's name as the window shows it: "[Espada]"."""
    return f"[{name}]"


def item_line(label: str, name: str) -> str:
    """What a price is and whose: "Price of [Sword]"."""
    return _("{label} of [{name}]").format(label=label, name=name)


def format_price(value: int | None) -> str:
    """A price in kamas with thousands separators, or the unknown marker."""
    return _(UNKNOWN) if value is None else format_kamas(value)


def price_example() -> str:
    """The examples of a valid price an invalid one's message gives: "1500 ou 1.500" in Portuguese."""
    return _("{plain} or {grouped}").format(plain=1500, grouped=group_thousands(1500))


def missing_inputs(valuation: Valuation) -> list[str]:
    """Human-readable list of what is missing for a complete calculation. An ingredient whose
    price is missing is listed by its name alone, in brackets: "missing: [Oats], [Wild Mint]"."""
    missing: list[str] = []
    if valuation.price is None:
        missing.append(_("price"))
    if valuation.recipe_unknown:
        missing.append(_("recipe"))
    missing.extend(bracketed(name) for name in valuation.missing_ingredients)
    return missing


def manufactured_inputs(valuation: Valuation) -> str:
    """The ingredients the manufacturing cost counts as manufactured, cheaper than buying them:
    "Manufacturing, not buying: [Minor Locker]"; empty when every ingredient is bought."""
    if not valuation.manufactured_ingredients:
        return ""
    names = ", ".join(bracketed(name) for name in valuation.manufactured_ingredients)
    return _("Manufacturing, not buying: {ingredients}").format(ingredients=names)


def theme_label(choice: str) -> str:
    """A theme's name, as the View menu and Preferences show it (``config.THEMES``)."""
    labels = {"system": _("Same as the system"), "light": _("Light"), "dark": _("Dark")}
    return labels[choice]
