"""The game's catalogue of names (``game_data/*.csv``): which market sells each name.

Shared by the terminal and the window (Phase 12 b). The catalogue comes from the game's
website with the recipes (``app/services/game_api.py``); before the first download it is empty.
"""

from __future__ import annotations

from collections.abc import Iterable

from .io_utils import load_csv_data
from .path_utils import (
    get_game_data_consumables_path,
    get_game_data_equipment_path,
    get_game_data_resources_path,
)

# The in-game markets, in the order their prices are read
MARKETS = ("equipamentos", "recursos", "consumíveis")


def names_by_market() -> dict[str, set[str]]:
    """Every name of the catalogue, by the market that sells it (a name may be in two)."""
    return {
        "equipamentos": set(load_csv_data(get_game_data_equipment_path())),
        "recursos": set(load_csv_data(get_game_data_resources_path())),
        "consumíveis": set(load_csv_data(get_game_data_consumables_path())),
    }


def classify_by_market(names: Iterable[str]) -> dict[str, set[str]]:
    """Split names by the in-game market that sells them. A name sold in two markets is in both;
    a name the catalogue does not have is in none."""
    wanted = set(names)
    return {market: wanted & sold for market, sold in names_by_market().items()}


def one_market_per_name(names: list[str]) -> dict[str, list[str]]:
    """Like classify_by_market, but each name goes to one market only, keeping the order. A name sold in
    two markets counts as equipment, and so does any name when there is no catalogue."""
    markets = classify_by_market(names)
    grouped: dict[str, list[str]] = {}
    for name in names:
        category = next((c for c, sold in markets.items() if name in sold), "equipamentos")
        grouped.setdefault(category, []).append(name)
    return grouped
