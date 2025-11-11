from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, cast

from .dofus_types import ItemEntry, RecipeEntry, ResourceEntry
from .path_utils import get_profession_path, get_recipes_path

# Type alias for JSON data
JSONDict = dict[str, Any]


def ensure_fresh(timestamp: datetime | None, threshold_hours: int) -> bool:
    """
    Check if a given timestamp is within a certain threshold of the current time.
    """
    if timestamp is None:
        return False
    return (datetime.now() - timestamp) < timedelta(hours=threshold_hours)


def update_item(
    resources: dict[str, ResourceEntry],
    recipes: dict[str, RecipeEntry],
    items: dict[str, ItemEntry],
    item_name: str,
) -> None:
    """
    Update the craft cost and profit of a single item based on its recipe and resource prices.
    """
    if item_name not in items:
        items[item_name] = {}
    item = items[item_name]

    craft_cost = sum(resources.get(res, {}).get("price", 0) * qty for res, qty in recipes[item_name]["recipe"].items())

    if "sell_price" not in item:
        item["sell_price"] = 0

    profit = calculate_profit(item["sell_price"], craft_cost)

    item["craft_cost"] = craft_cost
    item["profit"] = profit
    item["roi"] = calculate_roi(profit, craft_cost)


def update_all_items_given_resources(
    resources: dict[str, ResourceEntry],
    updated_resources: set[str],
    server: str,
    PROFESSIONS: list[str],
    load_data_func: Callable[[Path], JSONDict],
    save_data_func: Callable[[JSONDict, Path], None],
) -> None:
    """
    Update items across all professions that depend on the given updated_resources.
    This function uses injected load_data_func and dump_data_func to avoid direct file I/O.
    """
    for profession in PROFESSIONS:
        profession_filename = get_profession_path(server, profession)
        recipes_filename = get_recipes_path(profession)
        items = cast(dict[str, ItemEntry], load_data_func(profession_filename))
        recipes = cast(dict[str, RecipeEntry], load_data_func(recipes_filename))

        updated = False
        for item_name in items:
            recipe_entry = recipes.get(item_name)
            if isinstance(recipe_entry, dict):
                needed_resources = recipe_entry.get("recipe", {})
            else:
                needed_resources = {}

            if any(r in updated_resources for r in needed_resources):
                update_item(resources, recipes, items, item_name)
                updated = True

        if updated:
            save_data_func(items, profession_filename)


def calculate_profit(sell_price: int, craft_cost: int) -> int:
    return sell_price - craft_cost


def calculate_roi(profit: int, craft_cost: int) -> float:
    return 100 * profit / craft_cost if craft_cost > 0 else 0


def get_item_info_str(
    items: dict[str, ItemEntry],
    recipes: dict[str, RecipeEntry],
    item_name: str,
) -> str:
    """
    Retorna uma string formatada com as informações do item, com o nome destacado.

    Parâmetros:
        items (dict): Dicionário contendo os dados dos itens.
        recipes (dict): Dicionário contendo as receitas dos itens.
        item_name (str): Nome do item.

    Retorna:
        str: String formatada com informações do item.
    """
    item = items[item_name]
    level = recipes[item_name]["level"]
    profit = item["profit"]
    profit_color = "#00FF00" if profit > 0 else "#FF0000"
    profit_str = f"{profit:,}".replace(",", ".")
    roi = item.get("roi")
    roi_str = f"(ROI: {roi:.2f}%)" if roi is not None else ""

    item_color = "#00AAFF"
    return (
        f"[{item_color}][{item_name}][/{item_color}] (Nível {level})\nPreço de Venda: {item['sell_price']:,}".replace(
            ",", "."
        )
        + f"\nCusto de Craft: {item['craft_cost']:,}".replace(",", ".")
        + "\n"
        f"Lucro: [{profit_color}]{profit_str}[/{profit_color}] Kamas {roi_str}"
    )


def get_multiple_items_info_str(
    items: dict[str, ItemEntry],
    recipes: dict[str, RecipeEntry],
    item_names: list[str],
) -> str:
    """
    Return a formatted string containing info for multiple items.

    Parameters:
        items (dict): Dictionary of items.
        item_names (list[str]): List of item names to include.

    Returns:
        str: Formatted string containing info for each item.
        Each item is separated by a blank line.
    """
    info_strings = [get_item_info_str(items, recipes, name) for name in item_names]
    return "\n\n".join(info_strings)
